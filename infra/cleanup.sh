#!/usr/bin/env bash
# Tear down the stack. The assignment requires resources to be stopped or
# deleted after each session and a final cost report at the end of the round.
#
# Nothing is deleted without an explicit typed confirmation.
#
# Usage: ./infra/cleanup.sh         the stack; exported results, uploaded code and the
#                                   two keys in SSM stay
#        ./infra/cleanup.sh --all   those as well, then every service is asked what is
#                                   left. Can be repeated after an interruption.
set -euo pipefail
# Git Bash on Windows would pass /aws/lambda/... on as C:/.../aws/lambda/...
export MSYS_NO_PATHCONV=1

ALL="${1:-}"
[[ -z "${ALL}" || "${ALL}" == --all ]] || { echo "Unknown option: ${ALL}" >&2; exit 2; }

PROJECT="${PROJECT_NAME:-serverless-online-exam}"
STAGE="${STAGE:-dev}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
STACK="${PROJECT}-${STAGE}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"
REPORTS="${STACK}-reports-${ACCOUNT}"
CODE="${PROJECT}-code-${ACCOUNT}-${REGION}"

cat <<EOT
About to delete:
  stack        ${STACK}
  region       ${REGION}
  account      ${ACCOUNT}

This removes the DynamoDB tables and every row in them, the queues, the
Lambda functions, the API and the alarms.

EOT
if [[ -n "${ALL}" ]]; then
  cat <<EOT
And for good, because of --all:
  s3://${REPORTS}   every exported result
  s3://${CODE}   function code and the exam page, of all stages
  SSM parameters /${PROJECT}/${STAGE}/jwt-secret and admin-code

EOT
fi

HAVE_STACK=1
aws cloudformation list-stack-resources --stack-name "${STACK}" --region "${REGION}" \
  --query 'StackResourceSummaries[].[ResourceType,LogicalResourceId]' --output table 2>/dev/null \
  || HAVE_STACK=""
if [[ -z "${HAVE_STACK}" ]]; then
  echo "Stack ${STACK} not found."
  [[ -n "${ALL}" ]] || { echo "Nothing to do."; exit 0; }
fi

# On a line of its own: a prompt that waits behind it is not shown when the output is piped.
echo "Type the stack name to confirm deletion:"
read -r CONFIRM || true
[[ "${CONFIRM}" == "${STACK}" ]] || { echo "Confirmation did not match. Nothing deleted."; exit 1; }

if [[ -n "${HAVE_STACK}" ]]; then
  echo "Deleting stack ${STACK} ..."
  aws cloudformation delete-stack --stack-name "${STACK}" --region "${REGION}"
  aws cloudformation wait stack-delete-complete --stack-name "${STACK}" --region "${REGION}" \
    && echo "Stack deleted." \
    || { echo "Delete did not complete. Check for a retained resource blocking it:"
         aws cloudformation describe-stack-events --stack-name "${STACK}" --region "${REGION}" \
           --query 'StackEvents[?ResourceStatus==`DELETE_FAILED`].[LogicalResourceId,ResourceStatusReason]' \
           --output table; exit 1; }
fi

# Log groups are declared in the template with DeletionPolicy: Delete, but a
# group that Lambda recreated after an invocation can be left behind and will
# then block the next deployment with "already exists".
echo "Removing any leftover log groups ..."
for group in $(aws logs describe-log-groups --log-group-name-prefix "/aws/lambda/${STACK}-" \
    --region "${REGION}" --query 'logGroups[].logGroupName' --output text); do
  aws logs delete-log-group --log-group-name "${group}" --region "${REGION}" && echo "  deleted ${group}"
done

if [[ -z "${ALL}" ]]; then
  cat <<EOT

Still present on purpose (infra/cleanup.sh --all deletes them too):
  s3://${REPORTS}   exported CSV results
  s3://${CODE}   function code and the exam page
  SSM parameters /${PROJECT}/${STAGE}/jwt-secret and admin-code

A new stack cannot take over the reports bucket, so --all has to come before the
next deployment.
EOT
else
  delete_bucket() { # with every version in it, 1,000 at a time
    local bucket="$1" versions problem
    aws s3api head-bucket --bucket "${bucket}" --region "${REGION}" >/dev/null 2>&1 || return 0
    while :; do
      versions="$(aws s3api list-object-versions --bucket "${bucket}" --region "${REGION}" --no-paginate \
        --query '{Objects: [Versions, DeleteMarkers][].{Key: Key, VersionId: VersionId}}' --output json)"
      [[ "${versions}" == *'"Key"'* ]] || break
      # From standard input: the list can be longer than an argument may be.
      problem="$(aws s3api delete-objects --bucket "${bucket}" --region "${REGION}" \
        --delete file:///dev/stdin --query 'Errors[0].[Key,Message]' --output text <<< "${versions}")"
      [[ -z "${problem}" || "${problem}" == None ]] || { echo "  s3://${bucket}: ${problem}"; exit 1; }
    done
    aws s3api delete-bucket --bucket "${bucket}" --region "${REGION}"
    echo "  deleted s3://${bucket}"
  }
  echo "Removing the buckets and the keys ..."
  delete_bucket "${REPORTS}"
  delete_bucket "${CODE}"
  aws ssm delete-parameters --region "${REGION}" --query DeletedParameters --output text \
    --names "/${PROJECT}/${STAGE}/jwt-secret" "/${PROJECT}/${STAGE}/admin-code"

  LEFT=""
  left() { # left <what> <query> <aws command>: passes only when the service knows of nothing
    local what="$1" query="$2" found; shift 2
    # SQS goes on listing a deleted queue for up to a minute.
    for _ in 1 2 3 4 5 6; do
      found="$(aws "$@" --region "${REGION}" --query "${query}" --output text)" \
        || { found="no answer"; break; }
      [[ -n "${found}" && "${found}" != None ]] || { echo "  none   ${what}"; return; }
      sleep 15
    done
    echo "  LEFT   ${what}: ${found}"
    LEFT=1
  }
  printf '\nWhat is left in account %s, region %s, at %s:\n' \
    "${ACCOUNT}" "${REGION}" "$(date -u '+%Y-%m-%d %H:%M:%SZ')"
  left "CloudFormation stacks" "Stacks[?StackName=='${STACK}'].StackName" cloudformation describe-stacks
  left "DynamoDB tables" "TableNames[?starts_with(@, '${STACK}-')]" dynamodb list-tables
  left "Lambda functions" "Functions[?starts_with(FunctionName, '${STACK}-')].FunctionName" lambda list-functions
  left "Lambda triggers" "EventSourceMappings[?contains(FunctionArn, ':${STACK}-')].UUID" \
    lambda list-event-source-mappings
  left "API Gateway APIs" "items[?starts_with(name, '${STACK}-')].id" apigateway get-rest-apis
  left "SQS queues" "QueueUrls" sqs list-queues --queue-name-prefix "${STACK}-"
  left "SNS topics" "Topics[?contains(TopicArn, ':${STACK}-')].TopicArn" sns list-topics
  left "CloudWatch alarms" "MetricAlarms[].AlarmName" cloudwatch describe-alarms --alarm-name-prefix "${STACK}-"
  left "CloudWatch dashboards" "DashboardEntries[].DashboardName" \
    cloudwatch list-dashboards --dashboard-name-prefix "${STACK}"
  left "Log groups" "logGroups[].logGroupName" \
    logs describe-log-groups --log-group-name-prefix "/aws/lambda/${STACK}-"
  left "S3 buckets" "Buckets[?Name=='${REPORTS}' || Name=='${CODE}'].Name" s3api list-buckets
  left "SSM parameters" "Parameters[?starts_with(Name, '/${PROJECT}/${STAGE}/')].Name" ssm describe-parameters
  [[ -z "${LEFT}" ]] || { echo "Not everything is gone. Run the same command again."; exit 1; }
  echo "Nothing of ${STACK} is left."
fi

echo
echo "Record the final cost from Billing -> Cost Explorer in docs/cost-estimation.md."
