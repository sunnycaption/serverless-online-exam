"""Slow first-use work happens while Lambda initialises, not in a student's request."""
import importlib
import sys
import types

import pytest

from common import aws, config


@pytest.fixture
def in_lambda(monkeypatch):
    """The variable the Lambda runtime sets, and a boto3 that records what is created."""
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "exam-test-submissions")
    created = []
    boto3 = types.ModuleType("boto3")
    boto3.resource = lambda name: created.append("resource " + name) or object()
    boto3.client = lambda name: created.append("client " + name) or object()
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    aws.reset()
    yield created
    aws.reset()


def test_nothing_is_loaded_outside_lambda(in_lambda, monkeypatch):
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME")
    aws.preload(aws.sqs)
    assert in_lambda == []


def test_clients_exist_before_the_first_request(in_lambda):
    aws.preload(aws.sqs)
    assert in_lambda == ["resource dynamodb", "client sqs"]
    aws.sqs()
    assert in_lambda == ["resource dynamodb", "client sqs"], "the request created it again"


def test_a_failing_loader_does_not_break_the_import(in_lambda):
    """SSM may be briefly unavailable. The request path tries again and reports it."""
    def broken():
        raise RuntimeError("SSM is unavailable")

    aws.preload(broken, aws.sqs)
    assert "client sqs" in in_lambda


def test_the_exam_handler_has_its_signing_key_before_the_first_request(in_lambda, monkeypatch):
    from submissions import handler

    reads = []

    class Ssm:
        def get_parameter(self, **kwargs):
            reads.append(kwargs["Name"])
            return {"Parameter": {"Value": "k" * 48}}

    monkeypatch.delenv("JWT_SECRET")
    monkeypatch.setenv("JWT_SECRET_PARAM", "/exam/test/jwt-secret")
    monkeypatch.setattr(aws, "ssm", lambda: Ssm())
    config.reset_secret_cache()

    importlib.reload(handler)  # what Lambda does once per new instance
    assert reads == ["/exam/test/jwt-secret"]
    config.get_jwt_secret()
    assert len(reads) == 1, "the first request read it again"
