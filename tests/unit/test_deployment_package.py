"""Verify each built zip loads the way the Lambda runtime will load it.

Lambda unzips the package, puts that directory on sys.path and imports the
module named in the Handler setting. This test reproduces exactly that: it
extracts build/<fn>.zip into a clean directory, puts only that directory on
sys.path, and imports handler.lambda_handler with boto3 stubbed out the way the
runtime provides it.

It is the check that catches "works in the repo, ImportError in AWS": a missing
common/__init__.py, a stray absolute import, or a file the packaging script
forgot to copy.

Skipped when build/ is absent; run `bash infra/package.sh` first.
"""
import os
import subprocess
import sys
import textwrap
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BUILD = os.path.join(ROOT, "build")
FUNCTIONS = ["auth", "exams", "submissions", "grading", "reports"]

pytestmark = pytest.mark.skipif(
    not os.path.isdir(BUILD), reason="run infra/package.sh to build the zips first"
)

# Environment every function needs; the template supplies the same names.
LAMBDA_ENV = {
    "USERS_TABLE": "t-users",
    "EXAMS_TABLE": "t-exams",
    "QUESTIONS_TABLE": "t-questions",
    "SUBMISSIONS_TABLE": "t-submissions",
    "GRADING_QUEUE_URL": "https://sqs.example/q",
    "REPORTS_BUCKET": "b-reports",
    "ALERTS_TOPIC_ARN": "arn:aws:sns:us-east-1:000000000000:t",
    "JWT_SECRET": "x" * 48,
    "STAGE": "test",
    "LOG_LEVEL": "CRITICAL",
}

PROBE = textwrap.dedent(
    '''
    import sys, types, json
    # The runtime ships boto3; stand in for it so no network or credentials are needed.
    boto3 = types.ModuleType("boto3")
    boto3.client = lambda *a, **k: None
    boto3.resource = lambda *a, **k: None
    sys.modules["boto3"] = boto3
    botocore = types.ModuleType("botocore")
    sys.modules["botocore"] = botocore

    import handler
    assert hasattr(handler, "lambda_handler"), "no lambda_handler in handler.py"

    # Exercise the entry point the way API Gateway or SQS would, on a route that
    # does not exist, so no AWS call is attempted but the whole import graph and
    # the error path both run.
    event = {"httpMethod": "GET", "resource": "/__import_probe__", "headers": {},
             "pathParameters": {}, "queryStringParameters": {}, "body": None}
    class Ctx:
        aws_request_id = "probe"
    result = handler.lambda_handler(event, Ctx())
    status = result.get("statusCode") if isinstance(result, dict) else None
    # Grading is an SQS consumer, so it returns batchItemFailures instead.
    assert status == 404 or "batchItemFailures" in result, result
    print("OK")
    '''
)


@pytest.mark.parametrize("function", FUNCTIONS)
def test_zip_is_importable_as_lambda_would(function, tmp_path):
    archive = os.path.join(BUILD, "%s.zip" % function)
    assert os.path.exists(archive), "missing %s; run infra/package.sh" % archive

    extracted = tmp_path / function
    with zipfile.ZipFile(archive) as zipped:
        names = zipped.namelist()
        assert "handler.py" in names, "handler.py must sit at the zip root"
        assert "common/__init__.py" in names, "common must be an importable package"
        zipped.extractall(extracted)

    # The probe is written INTO the extracted directory, because -I implies -E
    # and therefore ignores PYTHONPATH. With the script sitting next to
    # handler.py, sys.path[0] is the package root, which is precisely the
    # arrangement the Lambda runtime sets up.
    probe = extracted / ("probe_%s.py" % function)
    probe.write_text(PROBE)

    environment = dict(os.environ)
    environment.update(LAMBDA_ENV)
    # -E ignores PYTHONPATH and PYTHONHOME, -s ignores the user site-packages
    # directory. Note that -I is NOT used: it also implies -P, which stops
    # Python prepending the script's directory to sys.path, and that directory
    # being importable is exactly the condition under test.
    completed = subprocess.run(
        [sys.executable, "-E", "-s", str(probe)],
        capture_output=True, text=True, env=environment, cwd=str(extracted), timeout=60,
    )
    assert completed.returncode == 0, (
        "%s.zip failed to load as Lambda would:\n%s\n%s"
        % (function, completed.stdout, completed.stderr)
    )
    assert "OK" in completed.stdout


@pytest.mark.parametrize("function", FUNCTIONS)
def test_zip_carries_no_third_party_dependency(function):
    """The design promise is a dependency-free package: stdlib plus the runtime's
    boto3. A vendored library would mean a build step, which the Learner Lab
    deployment is meant to avoid."""
    with zipfile.ZipFile(os.path.join(BUILD, "%s.zip" % function)) as zipped:
        names = [name for name in zipped.namelist() if not name.endswith("/")]
    allowed_prefixes = ("handler.py", "common/")
    unexpected = [name for name in names if not name.startswith(allowed_prefixes)]
    assert not unexpected, "unexpected files in the package: %s" % unexpected
    assert not any(name.endswith((".so", ".pyd", ".dist-info")) for name in names)


@pytest.mark.parametrize("function", FUNCTIONS)
def test_zip_contains_no_tests_or_caches(function):
    with zipfile.ZipFile(os.path.join(BUILD, "%s.zip" % function)) as zipped:
        names = zipped.namelist()
    assert not [n for n in names if "__pycache__" in n or n.endswith(".pyc")]
    assert not [n for n in names if "test" in n.lower()]


def test_packages_are_small_enough_to_edit_in_the_console():
    """Under 3 MB means the code stays editable in the Lambda console, which is
    a practical help when demonstrating the system live."""
    for function in FUNCTIONS:
        size = os.path.getsize(os.path.join(BUILD, "%s.zip" % function))
        assert size < 3 * 1024 * 1024, "%s.zip is %d bytes" % (function, size)
