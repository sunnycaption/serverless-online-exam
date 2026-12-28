"""Exercise infra/deploy.sh end to end against a mock AWS CLI.

deploy.sh orchestrates 25 AWS calls in a specific order, and a single malformed
argument costs a whole Learner Lab session to discover. AWS endpoints are not
reachable from the development environment, so this test substitutes a mock CLI
(tests/harness/mock_aws.py) that answers every call and records the exact
argument vector of each one.

It verifies the script's own logic: ordering, argument construction, the
LabRole-denied fallback, content-hash S3 keys, the full parameter-override set
against the template's declared parameters, and that no secret is ever passed on
a command line.

It does not verify that AWS accepts any of it; only a real deployment shows
that.
"""
import os
import re
import shutil

import pytest

from harness import mock_aws

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

pytestmark = pytest.mark.skipif(
    not (shutil.which("bash") and shutil.which("zip")),
    reason="deploy.sh needs a Linux shell with zip and python3; run this in the lab terminal",
)

# iam:GetRole denied, nothing created yet, the last clean-up not long ago.
NEW_ACCOUNT = {"MOCK_AWS_FAIL_GETROLE": "1", "MOCK_AWS_NO_SECRET": "1", "MOCK_AWS_NO_BUCKET": "1",
               "MOCK_AWS_NO_STACK": "1", "MOCK_AWS_NAME_TAKEN": "2"}


@pytest.fixture(scope="module")
def deploy_run(tmp_path_factory):
    """Run deploy.sh once with a mock CLI; return its output and the call log."""
    return mock_aws.run_script("deploy.sh", tmp_path_factory.mktemp("deploy"),
                               ALERT_EMAIL="student@example.com", **NEW_ACCOUNT)


@pytest.fixture(scope="module")
def second_run(tmp_path_factory):
    """The stack exists, no e-mail address is given and the dashboard is switched off."""
    return mock_aws.run_script("deploy.sh", tmp_path_factory.mktemp("again"),
                               ALERT_EMAIL="", DASHBOARD="off")


def find(calls, *prefix):
    for index, call in enumerate(calls):
        if call[:len(prefix)] == list(prefix):
            return index, call
    return -1, None


def test_deploy_script_completes_successfully(deploy_run):
    completed, _ = deploy_run
    assert completed.returncode == 0, completed.stdout[-3000:] + completed.stderr[-3000:]


def test_deploy_falls_back_when_get_role_is_denied(deploy_run):
    """The lab usually denies iam:GetRole, so the conventional ARN must be used."""
    completed, calls = deploy_run
    assert "iam:GetRole was denied" in completed.stdout or "Assuming the conventional ARN" in completed.stdout
    _, deploy = find(calls, "cloudformation", "deploy")
    overrides = _overrides(deploy)
    assert overrides["LabRoleArn"] == "arn:aws:iam::123456789012:role/LabRole"


def _overrides(deploy_call):
    start = deploy_call.index("--parameter-overrides") + 1
    end = len(deploy_call)
    for position in range(start, len(deploy_call)):
        if deploy_call[position].startswith("--"):
            end = position
            break
    out = {}
    for item in deploy_call[start:end]:
        key, _, value = item.partition("=")
        out[key] = value
    return out


def test_every_required_template_parameter_is_supplied(deploy_run):
    """A template parameter with no Default must be passed, or the stack fails."""
    _, calls = deploy_run
    _, deploy = find(calls, "cloudformation", "deploy")
    assert deploy is not None, "deploy.sh never called cloudformation deploy"
    passed = set(_overrides(deploy))

    template = open(os.path.join(ROOT, "infra", "template-week1.yaml"), encoding="utf-8").read()
    section = template[template.index("Parameters:"):template.index("Conditions:")]
    # Split into one block per parameter, then check each for a Default.
    blocks = re.split(r"\n  (?=[A-Z][A-Za-z0-9]*:\n)", section)
    required = set()
    declared = set()
    for block in blocks:
        match = re.match(r"\s*([A-Z][A-Za-z0-9]*):\n", block)
        if not match:
            continue
        name = match.group(1)
        declared.add(name)
        if not re.search(r"^\s{4}Default:", block, re.M):
            required.add(name)

    assert declared, "could not parse the template's Parameters section"
    assert not (required - passed), (
        "deploy.sh does not pass required parameter(s): %s" % sorted(required - passed))
    assert not (passed - declared), (
        "deploy.sh passes parameter(s) the template does not declare: %s"
        % sorted(passed - declared))


def test_template_defaults_reach_an_existing_stack(deploy_run):
    """`cloudformation deploy` keeps the old value of a parameter it is not given,
    so a changed default in the template would silently have no effect."""
    _, calls = deploy_run
    overrides = _overrides(find(calls, "cloudformation", "deploy")[1])
    assert overrides["SubmissionsReservedConcurrency"] == "5"
    assert overrides["GradingReservedConcurrency"] == "2"
    assert overrides["ApiThrottleRateLimit"] == "100"


def test_alert_email_is_left_alone_when_not_given(second_run):
    """Passing an empty AlertEmail would delete a subscription already confirmed."""
    _, calls = second_run
    assert "AlertEmail" not in _overrides(find(calls, "cloudformation", "deploy")[1])


def test_the_dashboard_is_there_by_default(deploy_run):
    _, calls = deploy_run
    assert _overrides(find(calls, "cloudformation", "deploy")[1])["DashboardEnabled"] == "on"


def test_the_dashboard_can_be_switched_off(second_run):
    """It is most of what the platform costs while nobody sits an exam."""
    _, calls = second_run
    assert _overrides(find(calls, "cloudformation", "deploy")[1])["DashboardEnabled"] == "off"


def changes(calls):
    return [call for call in calls if call[1:] and call[1].startswith(("create", "put", "deploy", "cp"))]


def test_a_misspelt_dashboard_setting_stops_before_anything_changes(tmp_path):
    completed, calls = mock_aws.run_script("deploy.sh", tmp_path, DASHBOARD="false")
    assert completed.returncode != 0
    assert "DASHBOARD" in completed.stderr
    assert not changes(calls)


def test_a_bucket_left_by_a_deleted_stack_stops_before_anything_changes(tmp_path):
    """The reports bucket outlives the stack under a fixed name, so CloudFormation would
    fail to create it after some minutes and roll everything back."""
    completed, calls = mock_aws.run_script("deploy.sh", tmp_path, MOCK_AWS_NO_STACK="1")
    assert completed.returncode != 0
    assert "serverless-online-exam-dev-reports-123456789012" in completed.stderr
    assert "infra/cleanup.sh --all" in completed.stderr
    assert not changes(calls)


def test_no_secret_is_ever_passed_on_a_command_line(deploy_run):
    """Command-line arguments are readable through /proc and appear in ps aux.
    Secrets must go through a file, never --value."""
    _, calls = deploy_run
    offenders = [call for call in calls if "--value" in call]
    assert not offenders, (
        "these calls put a value on the command line: %s"
        % [" ".join(call[:3]) for call in offenders])
    put = [call for call in calls if call[:2] == ["ssm", "put-parameter"]]
    assert put, "deploy.sh never created the SSM parameters"
    for call in put:
        assert "--cli-input-json" in call, "put-parameter must use --cli-input-json"


def test_call_ordering_is_safe(deploy_run):
    """Validate before uploading, upload before deploying, redeploy the stage
    after the stack, and prove the secret is readable before anything depends
    on it."""
    result, calls = deploy_run
    version = find(calls, "--version")[0]
    identity = find(calls, "sts", "get-caller-identity")[0]
    upload = find(calls, "s3", "cp")[0]
    deploy = find(calls, "cloudformation", "deploy")[0]
    redeploy = find(calls, "apigateway", "create-deployment")[0]
    read_back = find(calls, "ssm", "get-parameter")[0]

    assert version == 0, "the CLI's presence should be checked first"
    assert version < identity, "check the CLI exists before calling it"
    assert identity < upload < deploy < redeploy, (
        "unsafe ordering: identity=%d upload=%d deploy=%d redeploy=%d"
        % (identity, upload, deploy, redeploy))
    validated = result.stdout.index("All checks passed.")
    assert validated < result.stdout.index("Uploading function code")
    assert read_back < deploy, "the signing key must be proven readable before deploying"


def test_code_is_uploaded_under_content_hash_keys(deploy_run):
    """A fixed S3 key would leave CloudFormation seeing no change and the old
    code still running, which is a silent and very confusing failure."""
    _, calls = deploy_run
    uploads = [call for call in calls if call[:2] == ["s3", "cp"] and call[2].endswith(".zip")]
    assert len(uploads) == 5, "expected five function zips, got %d" % len(uploads)
    keys = [call[3] for call in uploads]
    for key in keys:
        assert re.search(r"/code/dev/\w+-[0-9a-f]{16}\.zip$", key), key
    assert len(set(keys)) == 5, "two functions were uploaded to the same key"

    overrides = _overrides(find(calls, "cloudformation", "deploy")[1])
    for name in ("Auth", "Exams", "Submissions", "Grading", "Reports"):
        value = overrides["CodeKey%s" % name]
        assert any(value in key for key in keys), (
            "CodeKey%s=%s does not match any uploaded object" % (name, value))


def test_the_page_is_uploaded_as_html_and_handed_to_the_template(deploy_run):
    _, calls = deploy_run
    [upload] = [call for call in calls if call[:2] == ["s3", "cp"] and call[2].endswith("web/index.html")]
    key = _overrides(find(calls, "cloudformation", "deploy")[1])["CodeKeyWeb"]
    assert re.fullmatch(r"web/dev/index-[0-9a-f]{16}\.html", key)
    assert upload[3] == "s3://serverless-online-exam-code-123456789012-us-east-1/" + key
    assert upload[upload.index("--content-type") + 1] == "text/html; charset=utf-8"


def test_code_bucket_is_created_private_and_encrypted(deploy_run):
    _, calls = deploy_run
    assert find(calls, "s3api", "create-bucket")[0] >= 0
    _, block = find(calls, "s3api", "put-public-access-block")
    assert block is not None, "the code bucket was not locked down"
    joined = " ".join(block)
    for setting in ("BlockPublicAcls=true", "IgnorePublicAcls=true",
                    "BlockPublicPolicy=true", "RestrictPublicBuckets=true"):
        assert setting in joined, "missing %s" % setting
    assert find(calls, "s3api", "put-bucket-encryption")[0] >= 0
    assert find(calls, "s3api", "put-bucket-tagging")[0] >= 0


def test_a_bucket_name_that_is_not_free_yet_is_waited_for(deploy_run):
    completed, calls = deploy_run
    assert completed.returncode == 0, completed.stdout[-3000:] + completed.stderr[-3000:]
    assert [call[:2] for call in calls].count(["s3api", "create-bucket"]) == 3


def test_region_outside_the_allowed_set_is_refused(tmp_path):
    """The assignment permits only us-east-1 and us-west-2. The mock CLI is on
    PATH so the script gets past its CLI-presence check and actually reaches the
    region guard."""
    completed, calls = mock_aws.run_script("deploy.sh", tmp_path, AWS_REGION="eu-west-1")
    assert completed.returncode != 0
    assert "not permitted" in completed.stderr, completed.stderr[-1500:]
    assert not changes(calls), "the region guard fired too late"


def test_deploy_prints_the_evidence_fields(deploy_run):
    """Screenshots must show Account ID, Region and time."""
    completed, _ = deploy_run
    for field in ("Account:", "Region:", "Time:"):
        assert field in completed.stdout, "deploy.sh does not print %s" % field


def test_verify_counts_the_indexes_of_every_table(tmp_path):
    """Its query left out "Table.", so every run on AWS until 28 December printed 0 GSI."""
    offline = tmp_path / "offline"
    offline.mkdir()
    (offline / "curl").write_text("#!/bin/sh\n")
    (offline / "curl").chmod(0o755)
    completed, _ = mock_aws.run_script(
        "verify.sh", tmp_path, PATH=os.pathsep.join([str(offline), os.environ["PATH"]]))
    assert "-exams: ACTIVE, PAY_PER_REQUEST, 1 GSI" in completed.stdout
    assert "-submissions: ACTIVE, PAY_PER_REQUEST, 2 GSI" in completed.stdout
