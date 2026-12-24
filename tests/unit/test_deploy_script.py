"""Exercise infra/deploy.sh end to end against a mock AWS CLI.

deploy.sh orchestrates 23 AWS calls in a specific order, and a single malformed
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
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEPLOY = os.path.join(ROOT, "infra", "deploy.sh")
MOCK = os.path.join(ROOT, "tests", "harness", "mock_aws.py")

pytestmark = pytest.mark.skipif(
    os.name == "nt" or not shutil.which("bash"),
    reason="deploy.sh needs a Linux shell with zip and python3; run this in the lab terminal",
)


@pytest.fixture(scope="module")
def deploy_run(tmp_path_factory):
    """Run deploy.sh once with a mock CLI; return its output and the call log."""
    return run_deploy(tmp_path_factory.mktemp("deploy"), alert_email="student@example.com")


def run_deploy(work, alert_email):
    log = work / "calls.jsonl"
    bindir = work / "bin"
    bindir.mkdir()
    shim = bindir / "aws"
    # The shebang names this interpreter by absolute path rather than going
    # through /usr/bin/env, so the shim also works in a minimal container where
    # env may only exist at /bin/env.
    shim.write_text("#!%s\n%s" % (sys.executable, open(MOCK, encoding="utf-8").read()))
    shim.chmod(0o755)

    env = dict(os.environ)
    env.update({
        "PATH": "%s:%s" % (bindir, os.environ.get("PATH", "")),
        "MOCK_AWS_LOG": str(log),
        # Reproduce the Learner Lab: iam:GetRole denied, nothing created yet.
        "MOCK_AWS_FAIL_GETROLE": "1",
        "MOCK_AWS_NO_SECRET": "1",
        "MOCK_AWS_NO_BUCKET": "1",
        "AWS_REGION": "us-east-1",
        "OWNER_TAG": "24110059",
        "ALERT_EMAIL": alert_email,
    })
    completed = subprocess.run(["bash", DEPLOY], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=600)
    calls = []
    if log.exists():
        for line in log.read_text().splitlines():
            entry = json.loads(line)
            if entry and entry[0] != "__note__":
                calls.append(entry)
    return completed, calls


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


def test_alert_email_is_left_alone_when_not_given(tmp_path):
    """Passing an empty AlertEmail would delete a subscription already confirmed."""
    _, calls = run_deploy(tmp_path, alert_email="")
    assert "AlertEmail" not in _overrides(find(calls, "cloudformation", "deploy")[1])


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
    uploads = [call for call in calls if call[:2] == ["s3", "cp"]]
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


def _mock_bin(tmp_path):
    """Install the mock CLI as `aws` on PATH and return the directory."""
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    shim = bindir / "aws"
    shim.write_text("#!%s\n%s" % (sys.executable, open(MOCK, encoding="utf-8").read()))
    shim.chmod(0o755)
    return bindir


def test_region_outside_the_allowed_set_is_refused(tmp_path):
    """The assignment permits only us-east-1 and us-west-2. The mock CLI is on
    PATH so the script gets past its CLI-presence check and actually reaches the
    region guard."""
    env = dict(os.environ)
    env.update({
        "PATH": "%s:%s" % (_mock_bin(tmp_path), os.environ.get("PATH", "")),
        "MOCK_AWS_LOG": str(tmp_path / "calls.jsonl"),
        "AWS_REGION": "eu-west-1",
        "OWNER_TAG": "24110059",
    })
    completed = subprocess.run(["bash", DEPLOY], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=120)
    assert completed.returncode != 0
    combined = completed.stdout + completed.stderr
    assert "not permitted" in combined, combined[-1500:]
    # And it must refuse before touching anything.
    log = tmp_path / "calls.jsonl"
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    mutating = [c for c in calls if any(verb in " ".join(c)
                                        for verb in ("create-bucket", "put-parameter",
                                                     "deploy", "cp"))]
    assert not mutating, "the region guard fired too late: %s" % mutating


def test_deploy_prints_the_evidence_fields(deploy_run):
    """Screenshots must show Account ID, Region and time."""
    completed, _ = deploy_run
    for field in ("Account:", "Region:", "Time:"):
        assert field in completed.stdout, "deploy.sh does not print %s" % field
