import json

import pytest

import conftest
from auth import handler as auth_handler
from common import ids, jwt_auth, passwords


def register(event_factory, context, email="thuy@example.com", password="Str0ng!pass",
             role="student", admin_code=None):
    payload = {"email": email, "password": password,
               "fullName": "Le Thi Thanh Thuy", "role": role}
    if role == "admin":
        payload["adminCode"] = (
            conftest.TEST_ADMIN_CODE if admin_code is None else admin_code
        )
    elif admin_code is not None:
        payload["adminCode"] = admin_code
    return auth_handler.lambda_handler(
        event_factory("POST", "/auth/register", payload), context
    )


def login(event_factory, context, email="thuy@example.com", password="Str0ng!pass"):
    event = event_factory("POST", "/auth/login", {"email": email, "password": password})
    return auth_handler.lambda_handler(event, context)


def test_register_creates_user_and_email_guard(aws_stub, event_factory, context, body):
    response = register(event_factory, context)
    assert response["statusCode"] == 201
    payload = body(response)
    assert payload["email"] == "thuy@example.com"
    assert "password" not in json.dumps(payload).lower() or "passwordHash" not in payload

    stored = aws_stub.users.items[(payload["userId"], None)]
    assert stored["passwordHash"].startswith("pbkdf2_sha256$")
    assert "Str0ng!pass" not in json.dumps(stored)
    assert stored["tokenVersion"] == 0 and stored["status"] == "active"
    # The uniqueness guard item was written in the same transaction.
    assert (ids.email_key("thuy@example.com"), None) in aws_stub.users.items


def test_register_rejects_duplicate_email(aws_stub, event_factory, context, body):
    assert register(event_factory, context)["statusCode"] == 201
    second = register(event_factory, context)
    assert second["statusCode"] == 409
    assert body(second)["error"]["code"] == "EMAIL_TAKEN"


def test_register_duplicate_is_case_insensitive(aws_stub, event_factory, context):
    register(event_factory, context, email="Thuy@Example.com")
    assert register(event_factory, context, email="thuy@example.com")["statusCode"] == 409


def test_register_transaction_is_atomic(aws_stub, event_factory, context):
    """The guard item exists, so neither item should be written on a conflict."""
    register(event_factory, context)
    before = len(aws_stub.users.items)
    register(event_factory, context)
    assert len(aws_stub.users.items) == before


def test_login_returns_a_verifiable_token(aws_stub, event_factory, context, body):
    register(event_factory, context)
    response = login(event_factory, context)
    assert response["statusCode"] == 200
    payload = body(response)
    assert payload["tokenType"] == "Bearer" and payload["expiresIn"] == 3600
    claims = jwt_auth.verify_token(
        payload["accessToken"], b"unit-test-secret-key-at-least-32-bytes-long",
        "serverless-online-exam", "exam-api",
    )
    assert claims["sub"] == payload["user"]["userId"] and claims["role"] == "student"


def test_login_response_never_contains_the_hash(aws_stub, event_factory, context):
    register(event_factory, context)
    assert "passwordHash" not in login(event_factory, context)["body"]


def test_admin_role_is_carried_into_the_token(aws_stub, event_factory, context, body):
    register(event_factory, context, email="admin@example.com", role="admin")
    token = body(login(event_factory, context, email="admin@example.com"))["accessToken"]
    claims = jwt_auth.verify_token(
        token, b"unit-test-secret-key-at-least-32-bytes-long",
        "serverless-online-exam", "exam-api",
    )
    assert claims["role"] == "admin"


def test_login_with_wrong_password_is_rejected(aws_stub, event_factory, context, body):
    register(event_factory, context)
    response = login(event_factory, context, password="WrongPass!1")
    assert response["statusCode"] == 401
    assert body(response)["error"]["code"] == "INVALID_CREDENTIALS"


def test_unknown_and_wrong_password_give_the_same_answer(aws_stub, event_factory, context):
    """No user enumeration: an attacker cannot tell registered addresses apart."""
    register(event_factory, context)
    wrong_password = login(event_factory, context, password="WrongPass!1")
    unknown_user = login(event_factory, context, email="nobody@example.com", password="WrongPass!1")
    assert wrong_password["statusCode"] == unknown_user["statusCode"] == 401
    assert json.loads(wrong_password["body"])["error"] == json.loads(unknown_user["body"])["error"]


def test_account_locks_after_repeated_failures(aws_stub, event_factory, context, body):
    register(event_factory, context)
    for _ in range(auth_handler.MAX_FAILED_ATTEMPTS):
        assert login(event_factory, context, password="WrongPass!1")["statusCode"] == 401
    locked = login(event_factory, context, password="Str0ng!pass")
    assert locked["statusCode"] == 429
    payload = body(locked)
    assert payload["error"]["code"] == "ACCOUNT_LOCKED"
    assert payload["error"]["details"]["retryAfterSeconds"] > 0


def test_successful_login_clears_the_failure_counter(aws_stub, event_factory, context, body):
    register(event_factory, context)
    login(event_factory, context, password="WrongPass!1")
    login(event_factory, context, password="WrongPass!1")
    assert login(event_factory, context)["statusCode"] == 200
    user_id = body(login(event_factory, context))["user"]["userId"]
    assert aws_stub.users.items[(user_id, None)]["failedAttempts"] == 0


def test_disabled_account_cannot_log_in(aws_stub, event_factory, context, body):
    user_id = body(register(event_factory, context))["userId"]
    aws_stub.users.items[(user_id, None)]["status"] = "disabled"
    assert login(event_factory, context)["statusCode"] == 401


def test_token_version_bump_is_reflected_in_new_tokens(aws_stub, event_factory, context, body):
    user_id = body(register(event_factory, context))["userId"]
    aws_stub.users.items[(user_id, None)]["tokenVersion"] = 7
    token = body(login(event_factory, context))["accessToken"]
    claims = jwt_auth.verify_token(
        token, b"unit-test-secret-key-at-least-32-bytes-long",
        "serverless-online-exam", "exam-api",
    )
    assert claims["tv"] == 7


def test_login_rehashes_when_cost_increases(aws_stub, event_factory, context, body, monkeypatch):
    user_id = body(register(event_factory, context))["userId"]
    aws_stub.users.items[(user_id, None)]["passwordHash"] = passwords.hash_password(
        "Str0ng!pass", iterations=100000
    )
    monkeypatch.setenv("PBKDF2_ITERATIONS", "150000")
    assert login(event_factory, context)["statusCode"] == 200
    assert aws_stub.users.items[(user_id, None)]["passwordHash"].startswith("pbkdf2_sha256$150000$")


@pytest.mark.parametrize(
    "payload",
    [{}, {"email": "a@b.com"}, {"password": "x"}, {"email": "bad", "password": "Str0ng!pass"}],
)
def test_register_validation_errors_are_400(aws_stub, event_factory, context, payload):
    event = event_factory("POST", "/auth/register", payload)
    assert auth_handler.lambda_handler(event, context)["statusCode"] == 400


def test_unknown_route_is_404(aws_stub, event_factory, context, body):
    event = event_factory("GET", "/auth/whoami")
    response = auth_handler.lambda_handler(event, context)
    assert response["statusCode"] == 404 and body(response)["error"]["code"] == "ROUTE_NOT_FOUND"


def test_oversized_body_is_413(aws_stub, event_factory, context):
    event = event_factory("POST", "/auth/register", {"email": "a@b.com", "password": "x" * 100000})
    assert auth_handler.lambda_handler(event, context)["statusCode"] == 413


def test_security_headers_are_present(aws_stub, event_factory, context):
    headers = register(event_factory, context)["headers"]
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["Cache-Control"] == "no-store"
    assert "Strict-Transport-Security" in headers


# --- admin registration gate ------------------------------------------------


def test_admin_registration_requires_the_code(aws_stub, event_factory, context, body):
    """Without the gate, this public endpoint would hand out the admin role,
    and admins can read the question bank with its answer keys."""
    response = register(event_factory, context, email="attacker@example.com",
                        role="admin", admin_code="")
    assert response["statusCode"] == 403
    assert body(response)["error"]["code"] == "ADMIN_CODE_INVALID"
    assert not aws_stub.users.items, "no account should have been created"


def test_admin_registration_rejects_a_wrong_code(aws_stub, event_factory, context, body):
    response = register(event_factory, context, email="attacker@example.com",
                        role="admin", admin_code="not-the-code")
    assert response["statusCode"] == 403
    assert body(response)["error"]["code"] == "ADMIN_CODE_INVALID"


def test_admin_registration_is_disabled_when_no_code_is_configured(
    aws_stub, event_factory, context, body, monkeypatch
):
    """Fails closed: a deployment that forgot to configure a code must refuse
    admin creation rather than allow it."""
    monkeypatch.delenv("ADMIN_REGISTRATION_CODE", raising=False)
    from common import config

    config.reset_secret_cache()
    response = register(event_factory, context, email="attacker@example.com",
                        role="admin", admin_code="anything")
    assert response["statusCode"] == 403
    assert body(response)["error"]["code"] == "ADMIN_REGISTRATION_DISABLED"


def test_admin_registration_succeeds_with_the_right_code(aws_stub, event_factory, context, body):
    response = register(event_factory, context, email="admin@example.com", role="admin")
    assert response["statusCode"] == 201
    assert body(response)["role"] == "admin"


def test_student_registration_needs_no_code(aws_stub, event_factory, context):
    assert register(event_factory, context)["statusCode"] == 201


def test_admin_code_is_never_echoed_back(aws_stub, event_factory, context):
    response = register(event_factory, context, email="admin@example.com", role="admin")
    assert conftest.TEST_ADMIN_CODE not in response["body"]
    stored = list(aws_stub.users.items.values())
    assert conftest.TEST_ADMIN_CODE not in json.dumps(stored)
