#!/usr/bin/env bash
# Deploy the platform to AWS Learner Lab.
#
# Usage:
#   export AWS_REGION=us-east-1
#   ./infra/deploy.sh                 # deploy stage "dev"
#   STAGE=test ./infra/deploy.sh
#   DASHBOARD=off ./infra/deploy.sh   # without the CloudWatch dashboard, 3 USD a month
#
# Credentials must already be in the environment; see scripts/set-aws-creds.sh.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="${PROJECT_NAME:-serverless-online-exam}"
STAGE="${STAGE:-dev}"
REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
STACK="${PROJECT}-${STAGE}"
OWNER_TAG="${OWNER_TAG:-24110059}"
ALERT_EMAIL="${ALERT_EMAIL:-}"
DASHBOARD="${DASHBOARD:-on}"

say() { printf '\n=== %s ===\n' "$1"; }
die() { printf '\nERROR: %s\n' "$1" >&2; exit 1; }

# --- preflight -------------------------------------------------------------
say "Preflight"
command -v aws >/dev/null 2>&1 || die "AWS CLI not found. Install AWS CLI v2."
aws --version

case "${REGION}" in
  us-east-1|us-west-2) echo "Region ${REGION} is allowed by the assignment." ;;
  *) die "Region ${REGION} is not permitted. Use us-east-1 or us-west-2." ;;
esac
[[ "${DASHBOARD}" == on || "${DASHBOARD}" == off ]] || die "DASHBOARD is on or off, not '${DASHBOARD}'."

IDENTITY="$(aws sts get-caller-identity --output json 2>/dev/null)" \
  || die "Could not authenticate. Learner Lab credentials expire; refresh them and retry."
ACCOUNT_ID="$(printf '%s' "${IDENTITY}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["Account"])')"
CALLER_ARN="$(printf '%s' "${IDENTITY}" | python3 -c 'import json,sys; print(json.load(sys.stdin)["Arn"])')"
echo "Account:  ${ACCOUNT_ID}"
echo "Identity: ${CALLER_ARN}"
echo "Region:   ${REGION}"
echo "Stack:    ${STACK}"
# Printed so the deployment screenshot carries Account ID, Region and time,
# which is what the assignment asks evidence to show.
echo "Time:     $(date -u '+%Y-%m-%dT%H:%M:%SZ') (UTC)"

# The reports bucket outlives the stack and has a fixed name, so a new stack would
# fail to create it after some minutes and roll everything back.
REPORTS_BUCKET="${STACK}-reports-${ACCOUNT_ID}"
STACK_STATE="$(aws cloudformation describe-stacks --stack-name "${STACK}" --region "${REGION}" \
  --query 'Stacks[0].StackStatus' --output text 2>&1 || true)"
if [[ "${STACK_STATE}" == *"does not exist"* ]] \
    && aws s3api head-bucket --bucket "${REPORTS_BUCKET}" --region "${REGION}" >/dev/null 2>&1; then
  die "s3://${REPORTS_BUCKET} is left over from a deleted stack and a new one cannot take it over.
Copy what you still need from it, then run: bash infra/cleanup.sh --all"
fi

say "Locating LabRole"
LAB_ROLE_ARN="${LAB_ROLE_ARN:-}"
if [[ -z "${LAB_ROLE_ARN}" ]]; then
  LAB_ROLE_ARN="$(aws iam get-role --role-name LabRole \
      --query 'Role.Arn' --output text 2>/dev/null || true)"
fi
if [[ -z "${LAB_ROLE_ARN}" || "${LAB_ROLE_ARN}" == "None" ]]; then
  LAB_ROLE_ARN="arn:aws:iam::${ACCOUNT_ID}:role/LabRole"
  echo "iam:GetRole was denied, which is normal in the lab."
  echo "Assuming the conventional ARN: ${LAB_ROLE_ARN}"
else
  echo "Found: ${LAB_ROLE_ARN}"
fi

# --- validate locally before spending a deployment -------------------------
say "Validating the template"
python3 "${ROOT}/infra/validate_template.py"

# --- JWT signing key in SSM Parameter Store --------------------------------
say "JWT signing key"
SECRET_PARAM="/${PROJECT}/${STAGE}/jwt-secret"
if aws ssm get-parameter --name "${SECRET_PARAM}" --with-decryption \
     --region "${REGION}" >/dev/null 2>&1; then
  echo "Reusing the existing SecureString at ${SECRET_PARAM}"
else
  echo "Creating a new 64-character random key at ${SECRET_PARAM}"
  # The secret is passed through a 0600 temp file with --cli-input-json, not as
  # --value on the command line. Command-line arguments are world-readable
  # through /proc and show up in "ps aux" for as long as the call runs, which on
  # a shared lab machine is a real exposure. The file is unlinked immediately
  # and also on any early exit.
  PARAM_FILE="$(mktemp)"
  chmod 600 "${PARAM_FILE}"
  trap 'rm -f "${PARAM_FILE}"' EXIT INT TERM
  python3 - "${PARAM_FILE}" "${SECRET_PARAM}" "${PROJECT}" "${OWNER_TAG}" <<'PYGEN'
import json, secrets, sys
path, name, project, owner = sys.argv[1:5]
with open(path, "w", encoding="utf-8") as handle:
    json.dump({
        "Name": name,
        "Value": secrets.token_urlsafe(48),
        "Type": "SecureString",
        "Description": "JWT signing key for the exam platform",
        "Tags": [{"Key": "Project", "Value": project},
                 {"Key": "Owner", "Value": owner}],
    }, handle)
PYGEN
  aws ssm put-parameter --cli-input-json "file://${PARAM_FILE}" --region "${REGION}" >/dev/null \
    || { rm -f "${PARAM_FILE}"
         die "Could not write the SSM parameter. Check that the lab allows ssm:PutParameter."; }
  rm -f "${PARAM_FILE}"
fi
# Confirm it can actually be read back with decryption, because that is what
# the functions do at cold start. Failing here is far cheaper than failing
# inside Lambda after the stack is up.
aws ssm get-parameter --name "${SECRET_PARAM}" --with-decryption --region "${REGION}" \
    --query 'Parameter.Name' --output text >/dev/null \
  || die "The parameter exists but cannot be decrypted. Lambda would fail the same way."
echo "Read-back with decryption: OK"

say "Administrator registration code"
# Admin accounts can read the question bank including answer keys, so creating
# one requires this code. Without it configured, the API refuses admin
# registration outright.
ADMIN_CODE_PARAM="/${PROJECT}/${STAGE}/admin-code"
if aws ssm get-parameter --name "${ADMIN_CODE_PARAM}" --with-decryption \
     --region "${REGION}" >/dev/null 2>&1; then
  echo "Reusing the existing code at ${ADMIN_CODE_PARAM}"
else
  echo "Creating a new administrator registration code at ${ADMIN_CODE_PARAM}"
  # Same reasoning as the JWT key above: never on the command line.
  CODE_FILE="$(mktemp)"
  chmod 600 "${CODE_FILE}"
  trap 'rm -f "${CODE_FILE}"' EXIT INT TERM
  python3 - "${CODE_FILE}" "${ADMIN_CODE_PARAM}" "${PROJECT}" "${OWNER_TAG}" <<'PYGEN'
import json, secrets, sys
path, name, project, owner = sys.argv[1:5]
with open(path, "w", encoding="utf-8") as handle:
    json.dump({
        "Name": name,
        "Value": secrets.token_urlsafe(24),
        "Type": "SecureString",
        "Description": "Administrator registration code for the exam platform",
        "Tags": [{"Key": "Project", "Value": project},
                 {"Key": "Owner", "Value": owner}],
    }, handle)
PYGEN
  aws ssm put-parameter --cli-input-json "file://${CODE_FILE}" --region "${REGION}" >/dev/null \
    || { rm -f "${CODE_FILE}"; die "Could not write the admin code parameter."; }
  rm -f "${CODE_FILE}"
fi
echo "Retrieve it when you need to create the admin account:"
echo "  aws ssm get-parameter --name ${ADMIN_CODE_PARAM} --with-decryption --query Parameter.Value --output text"

# --- build and upload the function code ------------------------------------
say "Building deployment packages"
bash "${ROOT}/infra/package.sh"

CODE_BUCKET="${PROJECT}-code-${ACCOUNT_ID}-${REGION}"
say "Code bucket ${CODE_BUCKET}"
if aws s3api head-bucket --bucket "${CODE_BUCKET}" --region "${REGION}" 2>/dev/null; then
  echo "Bucket already exists."
else
  echo "Creating bucket."
  LOCATION=()
  [[ "${REGION}" == "us-east-1" ]] \
    || LOCATION=(--create-bucket-configuration "LocationConstraint=${REGION}")
  # Right after cleanup.sh --all, S3 may not have given the old bucket's name back yet.
  for ATTEMPT in {1..20}; do
    PROBLEM="$(aws s3api create-bucket --bucket "${CODE_BUCKET}" --region "${REGION}" \
      "${LOCATION[@]}" 2>&1 >/dev/null)" && break
    [[ "${PROBLEM}" == *OperationAborted* && "${ATTEMPT}" -lt 20 ]] || die "${PROBLEM}"
    echo "  the name is not free again yet, next try in 15 s"
    sleep 15
  done
  aws s3api put-public-access-block --bucket "${CODE_BUCKET}" \
      --public-access-block-configuration \
      'BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true' \
      --region "${REGION}"
  aws s3api put-bucket-encryption --bucket "${CODE_BUCKET}" --region "${REGION}" \
      --server-side-encryption-configuration \
      '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
  aws s3api put-bucket-tagging --bucket "${CODE_BUCKET}" --region "${REGION}" \
      --tagging "TagSet=[{Key=Project,Value=${PROJECT}},{Key=Owner,Value=${OWNER_TAG}}]"
fi

say "Uploading function code and the exam page"
# upload <file> <key without its ending> [options of aws s3 cp]: sets KEY.
# The object key carries the content hash, so a change produces a new key, which
# is what makes CloudFormation notice it. Uploading to a fixed key would leave the
# old code running.
upload() {
  local file="$1" name="$2" hash; shift 2
  hash="$(sha256sum < "${file}")"
  KEY="${name}-${hash:0:16}.${file##*.}"
  aws s3 cp "${file}" "s3://${CODE_BUCKET}/${KEY}" --region "${REGION}" --only-show-errors "$@"
  echo "  ${KEY}"
}
declare -A CODE_KEYS
for fn in auth exams submissions grading reports; do
  upload "${ROOT}/build/${fn}.zip" "code/${STAGE}/${fn}"
  CODE_KEYS[$fn]="${KEY}"
done
upload "${ROOT}/web/index.html" "web/${STAGE}/index" --content-type "text/html; charset=utf-8"
CODE_KEYS[web]="${KEY}"

# --- deploy ----------------------------------------------------------------
say "Deploying stack ${STACK}"
# `aws cloudformation deploy` keeps the previous value of any parameter it is not
# given. For the limits that would hide a changed template default, so read the
# defaults from the template and pass them. For AlertEmail it is what we want: a
# deploy without ALERT_EMAIL keeps the confirmed subscription.
LIMITS="$(awk '/^Parameters:/ {on=1; next} /^[A-Za-z]/ {on=0}
  on && /^  [A-Za-z0-9]+:/ {name=$1; sub(":", "", name)}
  on && /^    Default:/ && name ~ /ReservedConcurrency$|^ApiThrottle/ {print name "=" $2}' \
  "${ROOT}/infra/template-week1.yaml")"
[[ "$(wc -l <<< "${LIMITS}")" -eq 7 ]] || die "expected 7 limits in the template, found: ${LIMITS}"

# No --capabilities flag is needed: the template creates no IAM resources.
# --s3-bucket: AWS takes no more than 51,200 bytes of template directly.
aws cloudformation deploy \
  --template-file "${ROOT}/infra/template-week1.yaml" \
  --s3-bucket "${CODE_BUCKET}" --s3-prefix "templates/${STAGE}" \
  --stack-name "${STACK}" \
  --region "${REGION}" \
  --no-fail-on-empty-changeset \
  --tags "Project=${PROJECT}" "Owner=${OWNER_TAG}" "Stage=${STAGE}" \
  --parameter-overrides \
    "ProjectName=${PROJECT}" \
    "Stage=${STAGE}" \
    "OwnerTag=${OWNER_TAG}" \
    "LabRoleArn=${LAB_ROLE_ARN}" \
    "CodeBucket=${CODE_BUCKET}" \
    "CodeKeyAuth=${CODE_KEYS[auth]}" \
    "CodeKeyExams=${CODE_KEYS[exams]}" \
    "CodeKeySubmissions=${CODE_KEYS[submissions]}" \
    "CodeKeyGrading=${CODE_KEYS[grading]}" \
    "CodeKeyReports=${CODE_KEYS[reports]}" \
    "CodeKeyWeb=${CODE_KEYS[web]}" \
    "DashboardEnabled=${DASHBOARD}" \
    "JwtSecretParam=${SECRET_PARAM}" \
    "AdminCodeParam=${ADMIN_CODE_PARAM}" \
    ${ALERT_EMAIL:+"AlertEmail=${ALERT_EMAIL}"} \
    ${LIMITS}

# --- make sure submissions are actually graded -----------------------------
# The mapping was found Disabled after a lab session had ended. CloudFormation
# does not repair that: the template still says Enabled, so it sees no change.
say "Enabling the grading queue trigger"
MAPPING_ID="$(aws lambda list-event-source-mappings --function-name "${STACK}-grading" \
  --region "${REGION}" --query 'EventSourceMappings[0].UUID' --output text)"
aws lambda update-event-source-mapping --uuid "${MAPPING_ID}" --enabled \
  --region "${REGION}" --query State --output text

# --- force the stage to serve the current API definition -------------------
# AWS::ApiGateway::Deployment is an immutable snapshot. Editing the OpenAPI
# body updates the RestApi but does NOT replace the Deployment, so the stage
# would keep serving the previous routes. An explicit create-deployment after
# every stack update is the simplest reliable fix.
say "Redeploying the API stage"
REST_API_ID="$(aws cloudformation describe-stacks --stack-name "${STACK}" --region "${REGION}" \
  --query "Stacks[0].Outputs[?OutputKey=='RestApiId'].OutputValue" --output text)"
aws apigateway create-deployment --rest-api-id "${REST_API_ID}" \
    --stage-name "${STAGE}" --region "${REGION}" \
    --description "redeploy $(date -u '+%Y-%m-%dT%H:%M:%SZ')" >/dev/null
echo "Stage ${STAGE} now serves the current definition."

# --- outputs ---------------------------------------------------------------
say "Stack outputs"
aws cloudformation describe-stacks --stack-name "${STACK}" --region "${REGION}" \
  --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output table

API_URL="$(aws cloudformation describe-stacks --stack-name "${STACK}" --region "${REGION}" \
  --query "Stacks[0].Outputs[?OutputKey=='ApiBaseUrl'].OutputValue" --output text)"

cat <<EOF

Deployed at $(date -u '+%Y-%m-%dT%H:%M:%SZ') UTC
Account ${ACCOUNT_ID} / region ${REGION}
Exam page: ${API_URL}/app

Next steps:
  export API_BASE_URL="${API_URL}"
  ./infra/verify.sh
  pytest tests/integration -v

EOF
if [[ -n "${ALERT_EMAIL}" ]]; then
  echo "Check ${ALERT_EMAIL} and click the SNS confirmation link, or no alerts will arrive."
fi
