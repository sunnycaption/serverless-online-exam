import json

import pytest

from common import responses
from common.errors import ApiError, Forbidden, NotFound, ValidationError
from common.router import Router
import fakes


def test_router_dispatches_the_matching_route():
    router = Router().add("GET", "/ping", lambda event, context: responses.ok({"pong": True}))
    response = router.dispatch({"httpMethod": "GET", "resource": "/ping"}, fakes.FakeContext())
    assert response["statusCode"] == 200 and json.loads(response["body"])["pong"] is True


def test_router_is_method_sensitive():
    router = Router().add("GET", "/ping", lambda event, context: responses.ok({}))
    response = router.dispatch({"httpMethod": "POST", "resource": "/ping"}, fakes.FakeContext())
    assert response["statusCode"] == 404


def test_router_answers_preflight_without_a_route():
    router = Router()
    response = router.dispatch({"httpMethod": "OPTIONS", "resource": "/anything"}, fakes.FakeContext())
    assert response["statusCode"] == 204


@pytest.mark.parametrize(
    "exception,status,code",
    [
        (ValidationError("bad"), 400, "VALIDATION_ERROR"),
        (NotFound("gone"), 404, "NOT_FOUND"),
        (Forbidden("nope"), 403, "FORBIDDEN"),
        (ApiError("teapot", code="CUSTOM", status=418), 418, "CUSTOM"),
    ],
)
def test_api_errors_become_their_status_and_code(exception, status, code):
    def boom(event, context):
        raise exception

    router = Router().add("GET", "/x", boom)
    response = router.dispatch({"httpMethod": "GET", "resource": "/x"}, fakes.FakeContext())
    assert response["statusCode"] == status
    assert json.loads(response["body"])["error"]["code"] == code


def test_unexpected_exception_becomes_500_without_leaking_internals():
    def boom(event, context):
        raise RuntimeError("connection string postgres://user:hunter2@db/internal")

    router = Router().add("GET", "/x", boom)
    response = router.dispatch({"httpMethod": "GET", "resource": "/x"}, fakes.FakeContext())
    assert response["statusCode"] == 500
    assert "hunter2" not in response["body"]
    assert "postgres" not in response["body"]
    assert json.loads(response["body"])["error"]["message"] == "Internal server error"


def test_error_response_includes_the_request_id_for_support():
    router = Router().add("GET", "/x", lambda e, c: (_ for _ in ()).throw(NotFound("nope")))
    context = fakes.FakeContext("req-12345")
    response = router.dispatch({"httpMethod": "GET", "resource": "/x"}, context)
    assert json.loads(response["body"])["requestId"] == "req-12345"


def test_decimal_values_serialise_as_numbers():
    import decimal

    body = json.loads(responses.ok({"score": decimal.Decimal("87.5"),
                                    "count": decimal.Decimal("3")})["body"])
    assert body["score"] == 87.5 and body["count"] == 3 and isinstance(body["count"], int)


def test_to_plain_converts_nested_decimals():
    import decimal

    plain = responses.to_plain(
        {"a": decimal.Decimal("1"), "b": [decimal.Decimal("2.5")], "c": {"d": decimal.Decimal("3")}}
    )
    assert plain == {"a": 1, "b": [2.5], "c": {"d": 3}}


def test_unicode_is_not_escaped():
    assert "Thúy" in responses.ok({"name": "Lê Thị Thanh Thúy"})["body"]
