#!/usr/bin/env bash
# Tear down the stack. The assignment requires resources to be stopped or
# deleted after each session and a final cost report at the end of the round.
#
# Nothing is deleted without an explicit typed confirmation.
#
# Usage: ./infra/cleanup.sh            (asks before deleting)
#        KEEP_REPORTS=1 ./infra/cleanup.sh   (leave the reports bucket alone)
set -euo pipefail

PROJECT="${PROJECT_NAME:-serverless-online-exam}"
STAGE="${STAGE:-dev}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
STACK="${PROJECT}-${STAGE}"
ACCOUNT="$(aws sts get-caller-identity --query Account --output text)"

cat <<EOF
About to delete:
  stack        ${STACK}
  region       ${REGION}
  account      ${ACCOUNT}

This removes the DynamoDB tables and every row in them, the queues, the
Lambda functions, the API and the alarms.

The reports bucket has DeletionPolicy: Retain, so CloudFormation will NOT
delete it. That is deliberate: exported results should survive a teardown.

EOF
aws cloudformation list-stack-resources --stack-name "${STACK}" --region "${REGION}" \
  --query 'StackResourceSummaries[].[ResourceType,LogicalResourceId]' --output table 2>/dev/null \
  || { echo "Stack ${STACK} not found; nothing to do."; exit 0; }

read -r -p "Type the stack name to confirm deletion: " CONFIRM
[[ "${CONFIRM}" == "${STACK}" ]] || { echo "Confirmation did not match. Nothing deleted."; exit 1; }

echo "Deleting stack ${STACK} ..."
aws cloudformation delete-stack --stack-name "${STACK}" --region "${REGION}"
aws cloudformation wait stack-delete-complete --stack-name "${STACK}" --region "${REGION}" \
  && echo "Stack deleted." \
  || { echo "Delete did not complete. Check for a retained resource blocking it:"
       aws cloudformation describe-stack-events --stack-name "${STACK}" --region "${REGION}" \
         --query 'StackEvents[?ResourceStatus==`DELETE_FAILED`].[LogicalResourceId,ResourceStatusReason]' \
         --output table; exit 1; }

# Log groups are declared in the template with DeletionPolicy: Delete, but a
# group that Lambda recreated after an invocation can be left behind and will
# then block the next deployment with "already exists".
echo "Removing any leftover log groups ..."
for fn in auth exams submissions grading reports; do
  group="/aws/lambda/${PROJECT}-${STAGE}-${fn}"
  if aws logs describe-log-groups --log-group-name-prefix "${group}" --region "${REGION}" \
      --query 'logGroups[0].logGroupName' --output text 2>/dev/null | grep -q "${group}"; then
    aws logs delete-log-group --log-group-name "${group}" --region "${REGION}" 2>/dev/null \
      && echo "  deleted ${group}"
  fi
done

echo
echo "Still present on purpose (delete by hand if you want them gone):"
echo "  s3://${PROJECT}-${STAGE}-reports-${ACCOUNT}   exported CSV results"
echo "  s3://${PROJECT}-code-${ACCOUNT}-${REGION}     function code"
echo "  SSM parameter /${PROJECT}/${STAGE}/jwt-secret"
echo
echo "Record the final cost from Billing -> Cost Explorer in docs/cost-estimation.md."
