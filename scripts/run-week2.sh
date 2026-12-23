#!/usr/bin/env bash
# Week 2: deploy to the Learner Lab, test every component, run the 200-user load
# test, and save every transcript under evidence/week2/ with the Account ID,
# region, UTC time and commit hash at the top of each file.
#
# Run it from WSL Ubuntu or the Learner Lab's own terminal, NOT Git Bash on
# Windows: Git Bash has no `zip`, and its `python3` is the Microsoft Store stub.
#
#   source scripts/set-aws-creds.sh          # paste the Learner Lab credentials
#   export ALERT_EMAIL=you@example.com       # optional: SNS alert subscription
#   bash scripts/run-week2.sh                # all steps
#   bash scripts/run-week2.sh components     # one step: preflight validate deploy
#                                            # verify components load metrics
#
# Credentials are read from the environment only. Nothing secret is written to
# the evidence files; the admin registration code is read from SSM into a
# variable and never printed.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT}"
OUT="${OUT:-${ROOT}/evidence/week2}"
PROJECT="${PROJECT_NAME:-serverless-online-exam}"
STAGE="${STAGE:-dev}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
STACK="${PROJECT}-${STAGE}"
LOAD_USERS="${LOAD_USERS:-200}"
mkdir -p "${OUT}"

die() { echo "ERROR: $*" >&2; exit 1; }

# --- preflight: tools and credentials, before anything touches AWS ----------
preflight() {
  local missing=()
  for tool in aws zip curl git; do command -v "${tool}" >/dev/null 2>&1 || missing+=("${tool}"); done
  python3 -c 'import sys; assert sys.version_info >= (3, 7)' 2>/dev/null || missing+=("python3>=3.7")
  [[ ${#missing[@]} -eq 0 ]] || die "missing: ${missing[*]}. Use WSL Ubuntu: sudo apt install zip curl python3-pip, then install AWS CLI v2."
  python3 -c 'import requests, yaml, pytest' 2>/dev/null \
    || die "python packages missing: pip3 install --user pytest requests pyyaml boto3 (unpinned: the Learner Lab terminal has Python 3.7)"
  IDENTITY="$(aws sts get-caller-identity --output json 2>/dev/null)" \
    || die "no valid AWS credentials. Start the lab, then: source scripts/set-aws-creds.sh"
  ACCOUNT_ID="$(printf '%s' "${IDENTITY}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["Account"])')"
  # The lab terminal falls back to the Vocareum host's own role when ~/.aws/credentials
  # is missing; that is not the student's account, so refuse it.
  [[ "${IDENTITY}" != *":assumed-role/runserver/"* ]] \
    || die "these are the Vocareum host credentials, not your lab's. Paste AWS Details > AWS CLI into ~/.aws/credentials"
  COMMIT="$(git rev-parse --short HEAD)"
}

# header <file>: the fields the assignment requires on every piece of evidence
header() {
  {
    echo "========================================================================"
    echo " $(basename "$1" .txt)"
    echo " Account ID : ${ACCOUNT_ID}"
    echo " Region     : ${REGION}"
    echo " Stack      : ${STACK}"
    echo " UTC time   : $(date -u '+%Y-%m-%d %H:%M:%SZ')"
    echo " Commit     : ${COMMIT}"
    echo "========================================================================"
  } > "$1"
}

# The repository is public: no e-mail address and no login token in a transcript.
redact() {
  sed -uE 's/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/<email>/g; s/eyJ[A-Za-z0-9_-]+(\.[A-Za-z0-9_-]+)*/<token>/g'
}

# run <name> <command...>: run, tee into ${OUT}/<name>.txt, keep exit code
run() {
  local name="$1"; shift
  local file="${OUT}/${name}.txt"
  header "${file}"
  echo; echo ">>> ${name}: $*"
  "$@" 2>&1 | redact | tee -a "${file}"
  local status="${PIPESTATUS[0]}"
  echo "exit status: ${status}" | tee -a "${file}"
  return "${status}"
}

api_url() {
  aws cloudformation describe-stacks --stack-name "${STACK}" --region "${REGION}" \
    --query "Stacks[0].Outputs[?OutputKey=='ApiBaseUrl'].OutputValue" --output text
}
output() {
  aws cloudformation describe-stacks --stack-name "${STACK}" --region "${REGION}" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text
}
admin_code() {
  aws ssm get-parameter --name "/${PROJECT}/${STAGE}/admin-code" --with-decryption \
    --region "${REGION}" --query Parameter.Value --output text
}

step_validate() {
  run 01-template-validation python3 infra/validate_template.py
  run 02-mutation-test python3 infra/mutation_test.py
}

step_deploy() { run 03-deploy bash infra/deploy.sh; }
step_verify() { run 04-verify bash infra/verify.sh; }

step_components() {
  export API_BASE_URL; API_BASE_URL="$(api_url)"
  [[ -n "${API_BASE_URL}" && "${API_BASE_URL}" != "None" ]] || die "stack has no ApiBaseUrl; deploy first"
  export ADMIN_REGISTRATION_CODE; ADMIN_REGISTRATION_CODE="$(admin_code)"
  # auth, exams, submissions, grading (SQS), reports (S3), throttling: one test per behaviour
  run 05-integration-tests python3 -m pytest tests/integration -v -rA
  run 06-component-state component_state
}

component_state() {
  echo "--- SQS: grading queue and dead letter queue (both should be 0 after the tests) ---"
  for key in GradingQueueUrl GradingDlqUrl; do
    aws sqs get-queue-attributes --queue-url "$(output "${key}")" --region "${REGION}" \
      --attribute-names ApproximateNumberOfMessages ApproximateNumberOfMessagesNotVisible \
      --query "Attributes" --output table
  done
  echo "--- S3: CSV reports written by the export test ---"
  aws s3 ls "s3://$(output ReportsBucketName)/" --recursive --region "${REGION}"
  echo "--- DynamoDB: item counts ---"
  for key in UsersTableName ExamsTableName QuestionsTableName SubmissionsTableName; do
    printf '%-22s %s\n' "${key}" "$(aws dynamodb scan --table-name "$(output "${key}")" \
      --select COUNT --region "${REGION}" --query Count --output text)"
  done
  echo "--- Lambda: reserved concurrency ---"
  for fn in auth exams submissions grading reports; do
    printf '%-12s %s\n' "${fn}" "$(aws lambda get-function-concurrency \
      --function-name "${STACK}-${fn}" --region "${REGION}" \
      --query ReservedConcurrentExecutions --output text)"
  done
  echo "--- SNS: subscriptions (PendingConfirmation means the email link was not clicked) ---"
  aws sns list-subscriptions-by-topic --topic-arn "$(output AlertsTopicArn)" --region "${REGION}" \
    --query "Subscriptions[].[Protocol,SubscriptionArn]" --output table
  echo "--- CloudWatch: alarm states ---"
  aws cloudwatch describe-alarms --alarm-name-prefix "${STACK}" --region "${REGION}" \
    --query "MetricAlarms[].[AlarmName,StateValue]" --output table
}

step_load() {
  export API_BASE_URL; API_BASE_URL="$(api_url)"
  export ADMIN_REGISTRATION_CODE; ADMIN_REGISTRATION_CODE="$(admin_code)"
  # LOAD_PYTHON: the Learner Lab python3 (3.7) segfaults at exit in weakref after
  # seeding; LOAD_PYTHON=python3.11 (where pip3 put locust) avoids it.
  run 07-seed-users "${LOAD_PYTHON:-python3}" load-tests/seed_users.py --users "$((LOAD_USERS + 50))" || return
  USERS="${LOAD_USERS}" run "08-load-test-u${LOAD_USERS}" bash load-tests/run-load-test.sh
}

step_metrics() {
  run 09-cloudwatch-metrics python3 load-tests/fetch_cloudwatch.py --minutes 20 \
    --output "${OUT}/cloudwatch-u${LOAD_USERS}.json"
}

# scripts/run-week3.sh sources this file for the functions above.
[[ "${BASH_SOURCE[0]}" == "$0" ]] || return 0

preflight
steps=("$@")
[[ ${#steps[@]} -gt 0 ]] || steps=(validate deploy verify components load metrics)
failed=""
for step in "${steps[@]}"; do
  [[ "${step}" == preflight ]] && continue
  declare -F "step_${step}" >/dev/null || die "unknown step: ${step}"
  "step_${step}" || failed="${failed} ${step}"
  # deploy must succeed before anything that reads the stack
  [[ "${step}" == deploy && "${failed} " == *" deploy "* ]] && break
done

echo
echo "Evidence written to evidence/week2/. Still needed by hand: console screenshots"
echo "showing Account ID, Region and the clock (see evidence/README.md)."
[[ -z "${failed}" ]] || die "failed step(s):${failed}"
echo "All steps passed."
