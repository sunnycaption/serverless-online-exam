"""Shared pytest fixtures.

src/ is put on sys.path so that `from common import ...` resolves exactly the
same way it does inside the Lambda deployment package, where common/ sits at
the zip root next to handler.py.
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import fakes  # noqa: E402

TEST_SECRET = "unit-test-secret-key-at-least-32-bytes-long"
TEST_ADMIN_CODE = "unit-test-admin-registration-code"


def set_environment(monkeypatch):
    monkeypatch.setenv("USERS_TABLE", "exam-users")
    monkeypatch.setenv("EXAMS_TABLE", "exam-exams")
    monkeypatch.setenv("QUESTIONS_TABLE", "exam-questions")
    monkeypatch.setenv("SUBMISSIONS_TABLE", "exam-submissions")
    monkeypatch.setenv("GRADING_QUEUE_URL", "https://sqs.local/queue/grading")
    monkeypatch.setenv("REPORTS_BUCKET", "exam-reports-bucket")
    monkeypatch.setenv("ALERTS_TOPIC_ARN", "arn:aws:sns:us-east-1:000000000000:exam-alerts")
    monkeypatch.setenv("JWT_SECRET", TEST_SECRET)
    monkeypatch.setenv("ADMIN_REGISTRATION_CODE", TEST_ADMIN_CODE)
    monkeypatch.setenv("JWT_ISSUER", "serverless-online-exam")
    monkeypatch.setenv("JWT_AUDIENCE", "exam-api")
    monkeypatch.setenv("JWT_TTL_SECONDS", "3600")
    monkeypatch.setenv("STAGE", "test")
    monkeypatch.setenv("LOG_LEVEL", "CRITICAL")
    # Unit tests must stay fast; the production default of 210,000 is asserted
    # separately in test_passwords.py.
    monkeypatch.setenv("PBKDF2_ITERATIONS", "100000")


@pytest.fixture(autouse=True)
def environment(monkeypatch):
    set_environment(monkeypatch)
    from common import config

    config.reset_secret_cache()
    yield
    config.reset_secret_cache()


def build_stub(monkeypatch):
    """Wire every AWS accessor in common.aws to an in-memory fake."""
    from common import aws

    tables = {
        "exam-users": fakes.FakeTable("exam-users", "userId"),
        "exam-exams": fakes.FakeTable(
            "exam-exams", "examId", indexes={"status-index": ("status", "createdAt")}
        ),
        "exam-questions": fakes.FakeTable("exam-questions", "examId", "questionId"),
        "exam-submissions": fakes.FakeTable(
            "exam-submissions",
            "submissionId",
            # Projections mirror infra/template-week1.yaml exactly.
            indexes={
                "userExam-index": (
                    "userExamKey", "startedAt", {"status", "expiresAt", "attemptNo"},
                ),
                "exam-index": (
                    "examId", "submittedAt",
                    {"userId", "status", "score", "attemptNo", "correctCount", "questionCount",
                     "earnedPoints", "totalPoints", "passed", "late", "startedAt", "gradedAt"},
                ),
            },
        ),
    }
    sqs = fakes.FakeSqs()
    s3 = fakes.FakeS3()
    sns = fakes.FakeSns()
    ssm = fakes.FakeSsm({"/exam/test/jwt-secret": TEST_SECRET})
    client = fakes.FakeDynamoClient(tables)

    monkeypatch.setattr(aws, "table", lambda name: tables[name])
    monkeypatch.setattr(aws, "ddb_client", lambda: client)
    monkeypatch.setattr(aws, "sqs", lambda: sqs)
    monkeypatch.setattr(aws, "s3", lambda: s3)
    monkeypatch.setattr(aws, "sns", lambda: sns)
    monkeypatch.setattr(aws, "ssm", lambda: ssm)

    class Stub:
        pass

    stub = Stub()
    stub.tables = tables
    stub.users = tables["exam-users"]
    stub.exams = tables["exam-exams"]
    stub.questions = tables["exam-questions"]
    stub.submissions = tables["exam-submissions"]
    stub.sqs = sqs
    stub.s3 = s3
    stub.sns = sns
    stub.ssm = ssm
    return stub


@pytest.fixture
def aws_stub(monkeypatch):
    return build_stub(monkeypatch)


@pytest.fixture
def context():
    return fakes.FakeContext()


def load_script(relative):
    """Import a script by path; load-tests/ and scripts/ are not packages."""
    import importlib.util

    path = os.path.join(ROOT, relative)
    spec = importlib.util.spec_from_file_location(os.path.basename(path)[:-3], path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_template():
    """The CloudFormation template as plain data; !Ref, !Sub and the like become their text."""
    import yaml

    class Loader(yaml.SafeLoader):
        pass

    def plain(loader, _suffix, node):
        build = {yaml.ScalarNode: loader.construct_scalar,
                 yaml.SequenceNode: loader.construct_sequence,
                 yaml.MappingNode: loader.construct_mapping}[type(node)]
        return build(node)

    Loader.add_multi_constructor("!", plain)
    with open(os.path.join(ROOT, "infra", "template-week1.yaml"), encoding="utf-8") as handle:
        return yaml.load(handle, Loader=Loader)


def api_event(method, resource, body=None, path_params=None, token=None, query=None):
    """Build an API Gateway REST proxy event."""
    import json

    headers = {"Content-Type": "application/json"}
    if token:
        # Mixed case on purpose: API Gateway does not normalise header names.
        headers["AuThorization"] = "Bearer %s" % token
    return {
        "httpMethod": method,
        "resource": resource,
        "path": resource,
        "headers": headers,
        "pathParameters": path_params or {},
        "queryStringParameters": query or {},
        "body": json.dumps(body) if isinstance(body, (dict, list)) else body,
        "requestContext": {"requestId": "test-request", "stage": "test"},
        "isBase64Encoded": False,
    }


@pytest.fixture
def event_factory():
    return api_event


def body_of(response):
    import json

    return json.loads(response["body"])


@pytest.fixture
def body():
    return body_of
