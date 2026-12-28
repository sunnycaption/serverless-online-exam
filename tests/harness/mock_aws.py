#!/usr/bin/env python3
"""A stand-in for the AWS CLI, used to exercise the scripts in infra/ and scripts/ without AWS.

Why this exists: deploy.sh is ~200 lines of bash that orchestrates a dozen AWS
calls in a specific order, and a single malformed argument (a missing
--parameter-overrides entry, a quoting mistake, a wrong --query) costs a whole
Learner Lab session to discover. In week 1 the AWS endpoints could not be
reached, so the script could not be run against the real CLI.

This mock answers every call the scripts make with a plausible response and
records the full argument vector of each one to a JSONL file. The recording is
then asserted against in tests/unit/test_deploy_script.py. It is also the memory of
the mock: what an earlier call deleted is gone.

What this DOES verify: command ordering, argument construction, --query
expressions, the LabRole fallback path, the content-hash S3 keys, the complete
parameter-override set, and that the script reaches the end and exits 0.

What this does NOT verify: that AWS accepts any of it. Only a real deployment
can show that. This harness is about catching the script's own bugs.

Behaviour is switched with environment variables:
  MOCK_AWS_LOG          path to the JSONL recording (required)
  MOCK_AWS_FAIL_GETROLE 1 to simulate the lab denying iam:GetRole
  MOCK_AWS_NO_SECRET    1 to simulate the SSM parameters not existing yet
  MOCK_AWS_NO_BUCKET    1 to simulate no bucket existing yet
  MOCK_AWS_NAME_TAKEN   how often S3 refuses a new bucket because the old one of that
                        name was deleted a moment ago
  MOCK_AWS_NO_TRUST     1 to simulate a LabRole that API Gateway may not use
  MOCK_AWS_THROUGH_ROLE what a trial call through API Gateway and LabRole answers
  MOCK_AWS_NO_STACK     1 to simulate the stack not existing yet
  MOCK_AWS_STAYS        a question such as "dynamodb list-tables" that still finds something
                        after the stack is gone
  MOCK_AWS_DENIED       a question such as "sns list-topics" that is refused
"""
import json
import os
import shutil
import subprocess
import sys

STACK = "serverless-online-exam-dev"
ACCOUNT = "123456789012"
REST_API_ID = "abc123def4"
BUCKETS = ["%s-reports-%s" % (STACK, ACCOUNT), "serverless-online-exam-code-%s-us-east-1" % ACCOUNT]
LOG = os.environ.get("MOCK_AWS_LOG", "/tmp/mock-aws.jsonl")


def record(argv):
    with open(LOG, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(argv) + "\n")


def out(text):
    sys.stdout.write(text if text.endswith("\n") else text + "\n")


def did(*words):
    """Whether an earlier call started with these words."""
    with open(LOG, encoding="utf-8") as handle:
        return any(json.loads(line)[:len(words)] == list(words) for line in handle)


def exists(setting, made, gone):
    """There from the start unless `setting` is 1, later whatever the calls so far say."""
    there = os.environ.get(setting) != "1"
    with open(LOG, encoding="utf-8") as handle:
        for call in map(json.loads, handle):
            there = call[:len(made)] == made or (there and call[:len(gone)] != gone)
    return there


def stack_exists():
    return exists("MOCK_AWS_NO_STACK", ["cloudformation", "deploy"], ["cloudformation", "delete-stack"])


def dashboard_exists():
    """The last deployment decides; the stack that is there from the start has one."""
    with open(LOG, encoding="utf-8") as handle:
        deployed = [call for call in map(json.loads, handle) if call[:2] == ["cloudformation", "deploy"]]
    return stack_exists() and not (deployed and "DashboardEnabled=off" in deployed[-1])


def bucket_exists(name):
    made = ["cloudformation", "deploy"] if name == BUCKETS[0] else ["s3api", "create-bucket", "--bucket", name]
    return exists("MOCK_AWS_NO_BUCKET", made, ["s3api", "delete-bucket", "--bucket", name])


# What cleanup.sh asks at the end, and one thing each service answers while the stack exists.
QUESTIONS = {
    ("dynamodb", "list-tables"): STACK + "-exams",
    ("lambda", "list-functions"): STACK + "-auth",
    ("apigateway", "get-rest-apis"): REST_API_ID,
    ("sqs", "list-queues"): "https://sqs.us-east-1.amazonaws.com/%s/%s-grading" % (ACCOUNT, STACK),
    ("sns", "list-topics"): "arn:aws:sns:us-east-1:%s:%s-alerts" % (ACCOUNT, STACK),
    ("cloudwatch", "list-dashboards"): STACK,
}


def run_script(name, work, *arguments, typed="", **settings):
    """Run infra/<name> with this file as its `aws`, in the empty directory `work`.
    Returns the finished process and the arguments of every AWS call."""
    infra = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "infra")
    shim = work / "bin" / "aws"
    shim.parent.mkdir()
    shim.write_text('#!/bin/sh\nexec "%s" "%s" "$@"\n' % (sys.executable, os.path.abspath(__file__)))
    shim.chmod(0o755)
    no_waiting = shim.with_name("sleep")
    no_waiting.write_text("#!/bin/sh\n")
    no_waiting.chmod(0o755)
    log = work / "calls.jsonl"
    environment = {**os.environ, "AWS_REGION": "us-east-1", "STAGE": "dev",
                   # These scripts delete things: the real command must never get into an account.
                   "AWS_ACCESS_KEY_ID": "none", "AWS_SECRET_ACCESS_KEY": "none",
                   "AWS_SESSION_TOKEN": "none",
                   "MOCK_AWS_LOG": str(log), **settings}
    environment["PATH"] = os.pathsep.join([str(shim.parent), environment["PATH"]])
    # Bytes, because text mode would type "\r\n" on Windows.
    done = subprocess.run([shutil.which("bash"), os.path.join(infra, name), *arguments],
                          input=typed.encode(), env=environment, capture_output=True, timeout=600)
    done.stdout, done.stderr = done.stdout.decode("utf-8"), done.stderr.decode("utf-8")
    calls = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return done, [call for call in calls if call and call[0] != "__note__"]


def main():
    argv = sys.argv[1:]
    record(argv)
    joined = " ".join(argv)

    if "--version" in argv:
        out("aws-cli/2.31.4 Python/3.12.6 Linux/6.1 exe/x86_64.ubuntu.24")
        return 0

    if " ".join(argv[:2]) == os.environ.get("MOCK_AWS_DENIED"):
        sys.stderr.write("An error occurred (AccessDenied) when calling the operation\n")
        return 254
    if tuple(argv[:2]) in QUESTIONS:
        stays = " ".join(argv[:2]) == os.environ.get("MOCK_AWS_STAYS")
        there = dashboard_exists() if argv[1] == "list-dashboards" else stack_exists()
        out(QUESTIONS[tuple(argv[:2])] if stays or there else "")
        return 0

    # --- sts -------------------------------------------------------------
    if argv[:2] == ["sts", "get-caller-identity"]:
        identity = {
            "UserId": "AROAEXAMPLEID:user3038",
            "Account": ACCOUNT,
            "Arn": "arn:aws:sts::%s:assumed-role/voclabs/user3038=student" % ACCOUNT,
        }
        if "--query" in argv:
            query = argv[argv.index("--query") + 1]
            out(identity.get(query, "None"))
        else:
            out(json.dumps(identity))
        return 0

    # --- iam -------------------------------------------------------------
    if argv[:2] == ["iam", "get-role"]:
        if os.environ.get("MOCK_AWS_FAIL_GETROLE") == "1":
            sys.stderr.write(
                "An error occurred (AccessDenied) when calling the GetRole operation: "
                "User is not authorized to perform: iam:GetRole\n")
            return 254
        if "AssumeRolePolicyDocument" in joined:
            out("" if os.environ.get("MOCK_AWS_NO_TRUST") == "1" else "apigateway.amazonaws.com")
            return 0
        out("arn:aws:iam::%s:role/LabRole" % ACCOUNT)
        return 0

    # --- ssm -------------------------------------------------------------
    if argv[:2] == ["ssm", "get-parameter"]:
        name = argv[argv.index("--name") + 1]
        if not exists("MOCK_AWS_NO_SECRET", ["__note__", "created"], ["ssm", "delete-parameters"]):
            sys.stderr.write("An error occurred (ParameterNotFound)\n")
            return 254
        if "--query" in argv:
            query = argv[argv.index("--query") + 1]
            if query == "Parameter.Name":
                out(name)
            elif query == "Parameter.Value":
                out("mock-secret-value-not-a-real-key")
            else:
                out("None")
        else:
            out(json.dumps({"Parameter": {"Name": name, "Type": "SecureString",
                                          "Value": "mock-secret-value-not-a-real-key"}}))
        return 0

    if argv[:2] == ["ssm", "put-parameter"]:
        # A real secret must never be logged, so record that it happened and
        # assert separately that --value never appears in the recording.
        with open(LOG, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(["__note__", "created"]) + "\n")
        out(json.dumps({"Version": 1, "Tier": "Standard"}))
        return 0

    if argv[:2] == ["ssm", "delete-parameters"]:
        out("\t".join(word for word in argv if word.startswith("/")))
        return 0

    if argv[:2] == ["ssm", "describe-parameters"]:
        there = exists("MOCK_AWS_NO_SECRET", ["__note__", "created"], ["ssm", "delete-parameters"])
        out("/serverless-online-exam/dev/jwt-secret" if there else "")
        return 0

    # --- s3 --------------------------------------------------------------
    if argv[:2] == ["s3api", "head-bucket"]:
        if not bucket_exists(argv[argv.index("--bucket") + 1]):
            sys.stderr.write("An error occurred (404) when calling the HeadBucket operation\n")
            return 254
        return 0

    if argv[:2] == ["s3api", "create-bucket"]:
        with open(LOG, encoding="utf-8") as handle:
            tries = sum(json.loads(line)[:2] == argv[:2] for line in handle)
        if tries <= int(os.environ.get("MOCK_AWS_NAME_TAKEN", "0")):
            sys.stderr.write("An error occurred (OperationAborted) when calling the CreateBucket "
                             "operation: A conflicting conditional operation is currently in "
                             "progress against this resource. Please try again.\n")
            return 254
        return 0

    if argv[:2] == ["s3api", "list-objects-v2"]:
        if not bucket_exists(argv[argv.index("--bucket") + 1]):
            sys.stderr.write("An error occurred (NoSuchBucket) when calling the ListObjectsV2 operation\n")
            return 254
        out("code/dev/auth-0123456789abcdef.zip")
        return 0

    if argv[:2] == ["s3api", "list-buckets"]:
        out("\t".join(name for name in BUCKETS if bucket_exists(name)))
        return 0

    if argv[:2] == ["s3api", "list-object-versions"]:
        # Two pages: the second call finds what the first one had no room for.
        with open(LOG, encoding="utf-8") as handle:
            emptied = sum(json.loads(line)[:4] == ["s3api", "delete-objects", "--bucket", argv[3]]
                          for line in handle)
        out(json.dumps({"Objects": [{"Key": "page %d" % emptied, "VersionId": "null"}]
                        if emptied < 2 else []}))
        return 0

    if argv[:2] == ["s3api", "delete-objects"]:
        out("None")
        return 0

    if argv[:2] == ["s3api", "delete-bucket"]:
        if not did("s3api", "delete-objects", "--bucket", argv[3]):
            sys.stderr.write("An error occurred (BucketNotEmpty) when calling the DeleteBucket operation\n")
            return 254
        return 0

    if argv[:2] == ["s3", "cp"]:
        return 0

    # --- cloudformation ---------------------------------------------------
    if argv[:2] == ["cloudformation", "deploy"]:
        template = argv[argv.index("--template-file") + 1]
        if os.path.getsize(template) > 51200 and "--s3-bucket" not in argv:
            sys.stderr.write("Templates with a size greater than 51,200 bytes must be "
                             "deployed via an S3 Bucket.\n")
            return 255
        out("Waiting for changeset to be created..\nWaiting for stack create/update to complete\n"
            "Successfully created/updated stack - serverless-online-exam-dev")
        return 0

    if argv[:2] == ["cloudformation", "describe-stacks"]:
        if "--stack-name" not in argv:
            out(STACK if stack_exists() else "")
            return 0
        if not stack_exists():
            sys.stderr.write("An error occurred (ValidationError) when calling the DescribeStacks "
                             "operation: Stack with id %s does not exist\n" % STACK)
            return 254
        outputs = {
            "ApiBaseUrl": "https://%s.execute-api.us-east-1.amazonaws.com/dev" % REST_API_ID,
            "PageUrl": "https://%s.execute-api.us-east-1.amazonaws.com/dev/app" % REST_API_ID,
            "RestApiId": REST_API_ID,
            "GradingQueueUrl": "https://sqs.us-east-1.amazonaws.com/%s/serverless-online-exam-dev-grading" % ACCOUNT,
            "GradingDlqUrl": "https://sqs.us-east-1.amazonaws.com/%s/serverless-online-exam-dev-grading-dlq" % ACCOUNT,
            "ReportsBucketName": "serverless-online-exam-dev-reports-%s" % ACCOUNT,
            "AlertsTopicArn": "arn:aws:sns:us-east-1:%s:serverless-online-exam-dev-alerts" % ACCOUNT,
        }
        if "--query" in argv:
            query = argv[argv.index("--query") + 1]
            if "StackStatus" in query:
                out("CREATE_COMPLETE")
                return 0
            for key, value in outputs.items():
                if "'%s'" % key in query:
                    out(value)
                    return 0
            if "Outputs[]" in query:
                out("\n".join("%s\t%s" % kv for kv in outputs.items()))
                return 0
            out("None")
        else:
            out(json.dumps({"Stacks": [{"StackStatus": "CREATE_COMPLETE",
                                        "Outputs": [{"OutputKey": k, "OutputValue": v}
                                                    for k, v in outputs.items()]}]}))
        return 0

    # --- api gateway ------------------------------------------------------
    if argv[:2] == ["apigateway", "create-rest-api"]:
        out("trial12345")
        return 0

    if argv[:2] == ["apigateway", "test-invoke-method"]:
        out(os.environ.get("MOCK_AWS_THROUGH_ROLE", "200") + "\tPK\0")  # the log quotes the zip
        return 0

    if argv[0] == "apigateway" and argv[1].startswith(("put-", "delete-")):
        return 0

    if argv[:2] == ["apigateway", "create-deployment"]:
        out(json.dumps({"id": "dep123", "createdDate": "2026-12-09T00:00:00Z"}))
        return 0

    # --- read-only calls used by infra/verify.sh --------------------------
    # verify.sh pipes several of these into python3, so the JSON shape matters.
    if argv[:2] == ["dynamodb", "describe-table"]:
        name = argv[argv.index("--table-name") + 1]
        indexes = ([{"IndexName": "userExam-index"}, {"IndexName": "exam-index"}]
                   if name.endswith("submissions") else
                   [{"IndexName": "status-index"}] if name.endswith("exams") else [])
        table = {"Table": {"TableName": name, "TableStatus": "ACTIVE",
                           "BillingModeSummary": {"BillingMode": "PAY_PER_REQUEST"},
                           "GlobalSecondaryIndexes": indexes}}
        if "--query" in argv:
            query = argv[argv.index("--query") + 1]
            if "TableStatus" in query:
                out("ACTIVE")
            elif "BillingMode" in query:
                out("PAY_PER_REQUEST")
            elif "GlobalSecondaryIndexes" in query:
                out(str(len(indexes)) if "Table.GlobalSecondaryIndexes" in query else "0")
            else:
                out("None")
        else:
            out(json.dumps(table))
        return 0

    if argv[:2] == ["dynamodb", "describe-time-to-live"]:
        out("ENABLED")
        return 0

    if argv[:2] == ["s3api", "get-public-access-block"]:
        out("True\tTrue\tTrue\tTrue")
        return 0

    if argv[:2] == ["s3api", "get-bucket-encryption"]:
        out("AES256")
        return 0

    if argv[:2] == ["sqs", "get-queue-attributes"]:
        url = argv[argv.index("--queue-url") + 1]
        name = url.rsplit("/", 1)[-1]
        attrs = {"QueueArn": "arn:aws:sqs:us-east-1:%s:%s" % (ACCOUNT, name),
                 "VisibilityTimeout": "180", "MessageRetentionPeriod": "345600",
                 "ApproximateNumberOfMessages": "0"}
        if not name.endswith("dlq"):
            attrs["RedrivePolicy"] = json.dumps(
                {"deadLetterTargetArn": "arn:aws:sqs:us-east-1:%s:%s-dlq" % (ACCOUNT, name),
                 "maxReceiveCount": 3})
        out(json.dumps({"Attributes": attrs}))
        return 0

    if argv[:2] == ["lambda", "get-function-configuration"]:
        name = argv[argv.index("--function-name") + 1]
        memory = 512 if name.endswith(("auth", "reports")) else 256
        timeout = 30 if name.endswith("grading") else (60 if name.endswith("reports") else 15)
        out(json.dumps({"FunctionName": name, "Runtime": "python3.12",
                        "MemorySize": memory, "Timeout": timeout,
                        "Role": "arn:aws:iam::%s:role/LabRole" % ACCOUNT,
                        "Layers": [], "VpcConfig": {}}))
        return 0

    if argv[:2] == ["lambda", "get-function-concurrency"]:
        name = argv[argv.index("--function-name") + 1]
        reserved = {"auth": 1, "exams": 1, "submissions": 5, "grading": 2, "reports": 1}
        out(str(reserved.get(name.rsplit("-", 1)[-1], 5)))
        return 0

    if argv[:2] == ["lambda", "update-event-source-mapping"]:
        out("Enabling")
        return 0

    if argv[:2] == ["lambda", "list-event-source-mappings"]:
        if "--function-name" not in argv or "EventSourceMappings[0].UUID" in argv:
            out("00000000-0000-0000-0000-000000000000" if stack_exists() else "")
            return 0
        out(json.dumps({"EventSourceMappings": [
            {"State": "Enabled", "BatchSize": 100, "MaximumBatchingWindowInSeconds": 1,
             "FunctionResponseTypes": ["ReportBatchItemFailures"]}]}))
        return 0

    if argv[:2] == ["sns", "list-subscriptions-by-topic"]:
        out(json.dumps({"Subscriptions": [
            {"Protocol": "email", "Endpoint": "student@example.com",
             "SubscriptionArn": "PendingConfirmation"}]}))
        return 0

    if argv[:2] == ["cloudwatch", "describe-alarms"]:
        if "length(MetricAlarms)" in argv:
            out("12")
            return 0
        if "MetricAlarms[].AlarmName" in argv:
            out(STACK + "-lambda-errors" if stack_exists() else "")
            return 0
        names = ["submissions-throttled", "lambda-errors", "submissions-slow",
                 "auth-throttled", "auth-errors", "grading-errors", "grading-throttled",
                 "dlq-not-empty", "grading-backlog", "api-5xx", "api-4xx", "api-latency"]
        out(json.dumps({"MetricAlarms": [
            {"AlarmName": "serverless-online-exam-dev-%s" % n, "StateValue": "OK",
             "AlarmActions": ["arn:aws:sns:us-east-1:%s:alerts" % ACCOUNT]} for n in names]}))
        return 0

    if argv[:2] == ["apigateway", "get-stage"]:
        out(json.dumps({"stageName": "dev", "deploymentId": "dep123",
                        "methodSettings": {"*/*": {"throttlingRateLimit": 100.0,
                                                   "throttlingBurstLimit": 200,
                                                   "metricsEnabled": True}}}))
        return 0

    if argv[:2] == ["apigateway", "get-resources"]:
        out("12")
        return 0

    if argv[:2] in (["cloudformation", "delete-stack"], ["cloudformation", "wait"]):
        return 0

    if argv[:2] == ["cloudformation", "list-stack-resources"]:
        if not stack_exists():
            sys.stderr.write("An error occurred (ValidationError) when calling the "
                             "ListStackResources operation: Stack with id %s does not exist\n" % STACK)
            return 254
        if "--query" in argv and "length" in argv[argv.index("--query") + 1]:
            out("41")
        else:
            out(json.dumps({"StackResourceSummaries": []}))
        return 0

    if argv[:2] == ["cloudformation", "describe-stack-events"]:
        out(json.dumps({"StackEvents": []}))
        return 0

    if argv[0] == "resourcegroupstaggingapi":
        out("41")
        return 0

    if argv[:2] == ["logs", "describe-log-groups"]:
        # A function that ran once more has made its log group again.
        group = "/aws/lambda/%s-grading" % STACK
        out("" if did("logs", "delete-log-group", "--log-group-name", group) else group)
        return 0

    if argv[:2] == ["logs", "delete-log-group"]:
        return 0

    # Generic catch-all for the remaining s3api writes (create-bucket,
    # put-public-access-block, put-bucket-encryption, put-bucket-tagging).
    # It must come AFTER the specific read handlers above, or it shadows them.
    if argv[0] == "s3api":
        out("{}")
        return 0

    sys.stderr.write("mock_aws: unhandled command: %s\n" % joined)
    return 97


if __name__ == "__main__":
    sys.exit(main())
