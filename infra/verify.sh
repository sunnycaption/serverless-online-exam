#!/usr/bin/env bash
# Verify the deployed platform and print evidence for the report.
#
# Every line of output is a fact read back from AWS, not an assumption. Run it
# right after deploy.sh and capture the output as evidence; it includes the
# Account ID, the region and the UTC time, which the assignment requires
# screenshots to show.
#
# Usage: ./infra/verify.sh
set -uo pipefail

PROJECT="${PROJECT_NAME:-serverless-online-exam}"
STAGE="${STAGE:-dev}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
STACK="${PROJECT}-${STAGE}"
PASS=0
FAIL=0

ok()   { printf '  [ OK ]   %s\n' "$1"; PASS=$((PASS+1)); }
bad()  { printf '  [FAIL]   %s\n' "$1"; FAIL=$((FAIL+1)); }
info() { printf '  [info]   %s\n' "$1"; }
# The python blocks print their own [ OK ]/[FAIL] lines from a subshell, where
# PASS and FAIL cannot be updated, so those lines are tallied at the end.
TALLY="$(mktemp)"; trap 'rm -f "${TALLY}"' EXIT
pycheck() { python3 "$@" | tee -a "${TALLY}"; }
head2() { printf '\n--- %s ---\n' "$1"; }

check() { # check <description> <expected> <actual>
  if [[ "$2" == "$3" ]]; then ok "$1 = $3"; else bad "$1: expected '$2', got '$3'"; fi
}

printf '========================================================\n'
printf ' Verification of the deployed platform\n'
printf ' Stack:   %s\n' "${STACK}"
printf ' Region:  %s\n' "${REGION}"
printf ' Time:    %s UTC\n' "$(date -u '+%Y-%m-%d %H:%M:%S')"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text 2>/dev/null)"
printf ' Account: %s\n' "${ACCOUNT:-UNAVAILABLE}"
printf '========================================================\n'
[[ -z "${ACCOUNT}" ]] && { echo "Not authenticated. Refresh Learner Lab credentials."; exit 1; }

head2 "CloudFormation stack"
STATUS="$(aws cloudformation describe-stacks --stack-name "${STACK}" --region "${REGION}" \
  --query 'Stacks[0].StackStatus' --output text 2>/dev/null)"
if [[ "${STATUS}" == "CREATE_COMPLETE" || "${STATUS}" == "UPDATE_COMPLETE" ]]; then
  ok "stack status = ${STATUS}"
else
  bad "stack status = ${STATUS:-NOT_FOUND}"
  echo "Recent failure reasons:"
  aws cloudformation describe-stack-events --stack-name "${STACK}" --region "${REGION}" \
    --query 'StackEvents[?ResourceStatus==`CREATE_FAILED`||ResourceStatus==`UPDATE_FAILED`].[LogicalResourceId,ResourceStatusReason]' \
    --output table 2>/dev/null | head -30
  exit 1
fi
RESOURCE_COUNT="$(aws cloudformation list-stack-resources --stack-name "${STACK}" \
  --region "${REGION}" --query 'length(StackResourceSummaries)' --output text)"
info "managed resources: ${RESOURCE_COUNT}"

get_output() {
  aws cloudformation describe-stacks --stack-name "${STACK}" --region "${REGION}" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text 2>/dev/null
}
API_URL="$(get_output ApiBaseUrl)"
QUEUE_URL="$(get_output GradingQueueUrl)"
DLQ_URL="$(get_output GradingDlqUrl)"
BUCKET="$(get_output ReportsBucketName)"
TOPIC_ARN="$(get_output AlertsTopicArn)"

head2 "DynamoDB tables"
for table in users exams questions submissions; do
  name="${PROJECT}-${STAGE}-${table}"
  state="$(aws dynamodb describe-table --table-name "${name}" --region "${REGION}" \
    --query 'Table.TableStatus' --output text 2>/dev/null)"
  if [[ "${state}" == "ACTIVE" ]]; then
    billing="$(aws dynamodb describe-table --table-name "${name}" --region "${REGION}" \
      --query 'Table.BillingModeSummary.BillingMode' --output text)"
    indexes="$(aws dynamodb describe-table --table-name "${name}" --region "${REGION}" \
      --query 'length(Table.GlobalSecondaryIndexes||`[]`)' --output text 2>/dev/null || echo 0)"
    ok "${name}: ACTIVE, ${billing}, ${indexes} GSI"
  else
    bad "${name}: ${state:-MISSING}"
  fi
done
TTL="$(aws dynamodb describe-time-to-live --table-name "${PROJECT}-${STAGE}-submissions" \
  --region "${REGION}" --query 'TimeToLiveDescription.TimeToLiveStatus' --output text 2>/dev/null)"
check "submissions TTL" "ENABLED" "${TTL}"

head2 "S3 reports bucket"
if aws s3api head-bucket --bucket "${BUCKET}" --region "${REGION}" 2>/dev/null; then
  ok "bucket exists: ${BUCKET}"
  BLOCKED="$(aws s3api get-public-access-block --bucket "${BUCKET}" --region "${REGION}" \
    --query 'PublicAccessBlockConfiguration.[BlockPublicAcls,BlockPublicPolicy,IgnorePublicAcls,RestrictPublicBuckets]' \
    --output text 2>/dev/null | tr -d '\t ')"
  check "all four public-access blocks" "TrueTrueTrueTrue" "${BLOCKED}"
  ENC="$(aws s3api get-bucket-encryption --bucket "${BUCKET}" --region "${REGION}" \
    --query 'ServerSideEncryptionConfiguration.Rules[0].ApplyServerSideEncryptionByDefault.SSEAlgorithm' \
    --output text 2>/dev/null)"
  check "default encryption" "AES256" "${ENC}"
  # Prove, rather than assert, that the bucket is not world readable.
  # No "|| echo 000" here: curl's -w already emits 000 when the request fails,
  # and appending another produced the nonsense value "000000".
  HTTP="$(curl -s -o /dev/null -w '%{http_code}' --max-time 15 \
            "https://${BUCKET}.s3.${REGION}.amazonaws.com/" 2>/dev/null)"
  HTTP="${HTTP:-000}"
  if [[ "${HTTP}" == "403" ]]; then
    ok "anonymous HTTP GET returns 403 Forbidden"
  else
    bad "anonymous HTTP GET returned ${HTTP}; expected 403"
  fi
else
  bad "bucket ${BUCKET} not reachable"
fi

head2 "SQS grading queue and DLQ"
for url in "${QUEUE_URL}" "${DLQ_URL}"; do
  [[ -z "${url}" ]] && { bad "queue URL missing from stack outputs"; continue; }
  attrs="$(aws sqs get-queue-attributes --queue-url "${url}" --region "${REGION}" \
    --attribute-names All --output json 2>/dev/null)"
  if [[ -z "${attrs}" ]]; then bad "cannot read ${url}"; continue; fi
  printf '%s' "${attrs}" | pycheck -c '
import json, sys
a = json.load(sys.stdin)["Attributes"]
name = a["QueueArn"].split(":")[-1]
print("  [ OK ]   %s: visibility=%ss retention=%ss messages=%s" % (
    name, a["VisibilityTimeout"], a["MessageRetentionPeriod"],
    a.get("ApproximateNumberOfMessages", "0")))
redrive = a.get("RedrivePolicy")
if redrive:
    policy = json.loads(redrive)
    status = " OK " if policy.get("maxReceiveCount") == 3 else "FAIL"
    print("  [%s]   %s: maxReceiveCount=%s -> DLQ" % (status, name, policy.get("maxReceiveCount")))
'
done

head2 "Lambda functions and reserved concurrency"
TOTAL_RESERVED=0
for fn in auth exams submissions grading reports; do
  name="${PROJECT}-${STAGE}-${fn}"
  cfg="$(aws lambda get-function-configuration --function-name "${name}" --region "${REGION}" \
    --output json 2>/dev/null)"
  if [[ -z "${cfg}" ]]; then bad "${name}: MISSING"; continue; fi
  reserved="$(aws lambda get-function-concurrency --function-name "${name}" --region "${REGION}" \
    --query 'ReservedConcurrentExecutions' --output text 2>/dev/null)"
  [[ "${reserved}" =~ ^[0-9]+$ ]] && TOTAL_RESERVED=$((TOTAL_RESERVED + reserved))
  printf '%s' "${cfg}" | pycheck -c "
import json, sys
c = json.load(sys.stdin)
reserved = '${reserved}'
over = reserved not in ('None', '') and int(reserved) > 10
print('  [%s]   %s: %s %sMB %ss reserved=%s%s' % (
    'FAIL' if over or reserved in ('None','') else ' OK ',
    c['FunctionName'], c['Runtime'], c['MemorySize'], c['Timeout'], reserved,
    '  <-- EXCEEDS THE LIMIT OF 10' if over else ''))
print('  [info]   %s: role=%s layers=%d vpc=%s' % (
    c['FunctionName'], c['Role'].split('/')[-1], len(c.get('Layers') or []),
    bool((c.get('VpcConfig') or {}).get('VpcId'))))
"
done
# The lab's limit of 10 running instances is for the account, not per function.
if [[ "${TOTAL_RESERVED}" -le 10 ]]; then
  ok "reserved concurrency of all functions together = ${TOTAL_RESERVED}"
else
  bad "reserved concurrency of all functions together = ${TOTAL_RESERVED}, above the lab limit of 10"
fi

head2 "SQS to Lambda event source mapping"
aws lambda list-event-source-mappings --function-name "${PROJECT}-${STAGE}-grading" \
  --region "${REGION}" --output json 2>/dev/null | pycheck -c '
import json, sys
mappings = json.load(sys.stdin).get("EventSourceMappings", [])
if not mappings:
    print("  [FAIL]   no event source mapping: submissions would never be graded")
for m in mappings:
    partial = "ReportBatchItemFailures" in (m.get("FunctionResponseTypes") or [])
    print("  [%s]   state=%s batchSize=%s window=%ss partialFailure=%s" % (
        " OK " if m["State"] == "Enabled" and partial else "FAIL",
        m["State"], m["BatchSize"], m.get("MaximumBatchingWindowInSeconds", 0), partial))
'

head2 "SNS alert topic"
if [[ -n "${TOPIC_ARN}" ]]; then
  ok "topic: ${TOPIC_ARN}"
  aws sns list-subscriptions-by-topic --topic-arn "${TOPIC_ARN}" --region "${REGION}" \
    --output json 2>/dev/null | pycheck -c '
import json, sys
subs = json.load(sys.stdin).get("Subscriptions", [])
if not subs:
    print("  [info]   no subscriptions: alarms will fire but nobody is notified.")
    print("  [info]   redeploy with ALERT_EMAIL=you@example.com to add one.")
for s in subs:
    pending = s["SubscriptionArn"] == "PendingConfirmation"
    print("  [%s]   %s -> %s%s" % (
        "info" if pending else " OK ", s["Protocol"], s["Endpoint"],
        "  <-- NOT CONFIRMED: click the link in that inbox" if pending else " (confirmed)"))
'
else
  bad "no SNS topic in stack outputs"
fi

head2 "CloudWatch alarms"
aws cloudwatch describe-alarms --alarm-name-prefix "${PROJECT}-${STAGE}" --region "${REGION}" \
  --output json 2>/dev/null | pycheck -c '
import json, sys
alarms = json.load(sys.stdin).get("MetricAlarms", [])
print("  [info]   %d alarm(s) configured" % len(alarms))
for a in sorted(alarms, key=lambda x: x["AlarmName"]):
    actions = "SNS" if a.get("AlarmActions") else "NO ACTION"
    print("  [%s]   %-46s %-18s %s" % (
        " OK " if a.get("AlarmActions") else "FAIL",
        a["AlarmName"], a["StateValue"], actions))
'

head2 "API Gateway stage and throttling"
API_ID="$(get_output RestApiId)"
if [[ -n "${API_ID}" ]]; then
  aws apigateway get-stage --rest-api-id "${API_ID}" --stage-name "${STAGE}" \
    --region "${REGION}" --output json 2>/dev/null | pycheck -c '
import json, sys
stage = json.load(sys.stdin)
settings = stage.get("methodSettings", {})
if not settings:
    print("  [FAIL]   no method settings: throttling is not configured")
for path, s in settings.items():
    print("  [%s]   %s rate=%s/s burst=%s metrics=%s" % (
        " OK " if s.get("throttlingRateLimit") else "FAIL", path,
        s.get("throttlingRateLimit"), s.get("throttlingBurstLimit"),
        s.get("metricsEnabled")))
print("  [info]   stage=%s deployment=%s" % (stage["stageName"], stage["deploymentId"]))
'
  ROUTES="$(aws apigateway get-resources --rest-api-id "${API_ID}" --region "${REGION}" \
    --query 'length(items)' --output text)"
  info "API resources: ${ROUTES}"
fi

head2 "Live API smoke test"
if [[ -n "${API_URL}" ]]; then
  info "base URL: ${API_URL}"
  CODE="$(curl -s -o /dev/null -w '%{http_code}' "${API_URL}/exams")"
  check "GET /exams without a token" "401" "${CODE}"
  CODE="$(curl -s -o /dev/null -w '%{http_code}' -H 'Authorization: Bearer not.a.token' "${API_URL}/exams")"
  check "GET /exams with a forged token" "401" "${CODE}"
  CODE="$(curl -s -o /dev/null -w '%{http_code}' -X POST -H 'Content-Type: application/json' \
    -d '{"email":"bad","password":"x"}' "${API_URL}/auth/register")"
  check "POST /auth/register with invalid input" "400" "${CODE}"
  CODE="$(curl -s -o /dev/null -w '%{http_code}' "${API_URL}/no-such-route")"
  info "GET an unknown route returned ${CODE} (403 or 404 are both normal for API Gateway)"
  PAGE="$(curl -s -w '\n%{http_code}' "${API_URL}/app")"
  check "GET /app, the exam page" "200" "${PAGE##*$'\n'}"
  check "title of the exam page" "Thi trắc nghiệm" "$(sed -n 's:.*<title>\(.*\)</title>.*:\1:p' <<< "${PAGE}")"
else
  bad "no API URL in stack outputs"
fi

head2 "Resource tagging"
aws resourcegroupstaggingapi get-resources --region "${REGION}" \
  --tag-filters "Key=Project,Values=${PROJECT}" \
  --query 'length(ResourceTagMappingList)' --output text 2>/dev/null \
  | while read -r n; do info "resources carrying Project=${PROJECT}: ${n}"; done

PASS=$((PASS + $(grep -cF '[ OK ]' "${TALLY}")))
FAIL=$((FAIL + $(grep -cF '[FAIL]' "${TALLY}")))
printf '\n========================================================\n'
printf ' Passed: %s    Failed: %s\n' "${PASS}" "${FAIL}"
printf '========================================================\n'
if [[ "${FAIL}" -gt 0 ]]; then
  echo "Some checks failed. Record them as BLOCKED in PROGRESS.md with the reason."
  exit 1
fi
echo "All checks passed."
