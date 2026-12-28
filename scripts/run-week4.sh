#!/usr/bin/env bash
# Week 4: delete everything, build it again from this repository, test it, measure 200
# users once more, and after the demo leave nothing behind. For the lab's CloudShell:
#
#   export ALERT_EMAIL=you@example.com   # receives a confirmation link, later the alarms
#   bash scripts/run-week4.sh part1      # about 10 minutes, asks for the stack name
#   bash scripts/run-week4.sh part2      # about 13 minutes, after confirming the address
#   bash scripts/run-week4.sh demo       # the results page by page, for the video
#   bash scripts/run-week4.sh finish     # about 5 minutes, asks for the stack name
#   bash scripts/run-week4.sh billing    # a day later, when AWS has completed the bill
#
# The stack name can come with the command: ... part1 <<< serverless-online-exam-dev
#
# A part ends at the first step that fails and can be started again; single steps work
# too: bash scripts/run-week4.sh verify unit
#
# Every step writes evidence/week4/<step>.txt, and all of them are packed for the download
# as evidence/week4.tgz. Steps that week 3 had as well keep their file names, so that both
# can be compared.
OUT="${OUT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/evidence/week4}"
export LOAD_PYTHON="${LOAD_PYTHON:-python3}" SEED_USERS=250
export PATH="${HOME}/.local/bin:${PATH}"  # where pip puts locust
source "$(dirname "${BASH_SOURCE[0]}")/run-week3.sh"

# The exam page needs API Gateway to read S3 as LabRole. Whether the lab allows that has to
# be known before a working system is deleted: the role must trust API Gateway, and a
# throw-away API must really get a file with it.
labrole() {
  local role bucket key api root reply
  role="$(aws iam get-role --role-name LabRole --query Role.Arn --output text)" || return
  [[ "$(aws iam get-role --role-name LabRole --output text --query \
      "Role.AssumeRolePolicyDocument.Statement[].Principal.Service | [] | [?@=='apigateway.amazonaws.com'] | [0]")" \
     == apigateway.amazonaws.com ]] || { echo "API Gateway may not use ${role}. Nothing was deleted."; return 1; }
  echo "${role} trusts apigateway.amazonaws.com"

  bucket="${PROJECT}-code-${ACCOUNT_ID}-${REGION}"
  key="$(aws s3api list-objects-v2 --bucket "${bucket}" --max-keys 1 --region "${REGION}" \
    --query 'Contents[0].Key' --output text 2>/dev/null)"
  [[ -n "${key}" && "${key}" != None ]] || { echo "No uploaded file is left to try it with."; return 0; }
  api="$(aws apigateway create-rest-api --name "${STACK}-trial" --region "${REGION}" \
    --query id --output text)" || return
  root="$(aws apigateway get-resources --rest-api-id "${api}" --region "${REGION}" \
    --query 'items[0].id' --output text)"
  local get=(--rest-api-id "${api}" --resource-id "${root}" --http-method GET --region "${REGION}")
  reply="$(aws apigateway put-method "${get[@]}" --authorization-type NONE >/dev/null \
    && aws apigateway put-integration "${get[@]}" --type AWS --integration-http-method GET \
      --uri "arn:aws:apigateway:${REGION}:s3:path/${bucket}/${key}" --credentials "${role}" >/dev/null \
    && aws apigateway put-method-response "${get[@]}" --status-code 200 >/dev/null \
    && aws apigateway put-integration-response "${get[@]}" --status-code 200 \
      --selection-pattern 200 >/dev/null \
    && aws apigateway test-invoke-method "${get[@]}" --query '[status, log]' --output text \
    | tr -d '\0')"
  aws apigateway delete-rest-api --rest-api-id "${api}" --region "${REGION}"
  # Only this much of the log: it also quotes the session token of the role.
  echo "A trial API read s3://${bucket}/${key} with this role: HTTP ${reply%%[!0-9]*}"
  grep -o 'Execution failed.*' <<< "${reply}"
  [[ "${reply}" == 200* ]]
}
step_labrole() { run 00-labrole labrole; }

step_cleanup() {
  run 00-cleanup bash infra/cleanup.sh --all || return
  echo "Waiting 60 s: SQS gives the name of a deleted queue back after a minute."
  sleep 60
}
step_sample() {
  export API_BASE_URL ADMIN_REGISTRATION_CODE
  API_BASE_URL="$(api_url)"; ADMIN_REGISTRATION_CODE="$(admin_code)"
  run 20-sample-exam python3 scripts/create-exam.py scripts/sample-exam.json --close-others \
    && echo "Exam page: ${API_BASE_URL}/app"
}
step_results() {
  run 12-cloudwatch cloudwatch_again \
    && run 13-analysis "${PY}" load-tests/analyze_results.py "${OUT}" \
    && run 14-measured-cost "${PY}" scripts/measured_cost.py "${OUT}" \
    && run 17-alarms alarms \
    && run 18-queues queues
}
# The three sets of load tests of 23 December were calculated at $0.72, but the bill covers
# the whole day. To explain the difference it takes what CloudWatch counted on that day.
whole_day() {
  local file="${OUT}/19-usage-of-2026-12-23.json"
  echo '{"window": {"start": "2026-12-23T00:00:00+00:00", "end": "2026-12-24T00:00:00+00:00"}}' > "${file}"
  python3 load-tests/fetch_cloudwatch.py --window-of "${file}" --period 3600 --output "${file}"
}
step_billing() { run 19-billing billing && run 19-usage-of-2026-12-23 whole_day; }
# Cost: the dashboard is $3.00 of the $4.25 a month. The alarms have to stay without it.
dashboard_off() {
  local left alarms
  DASHBOARD=off bash infra/deploy.sh || return
  left="$(aws cloudwatch list-dashboards --dashboard-name-prefix "${STACK}" --region "${REGION}" \
    --query 'DashboardEntries[].DashboardName' --output text)" || return
  alarms="$(aws cloudwatch describe-alarms --alarm-name-prefix "${STACK}-" --region "${REGION}" \
    --query 'length(MetricAlarms)' --output text)" || return
  echo "Dashboards left: ${left:-none}. Alarms left: ${alarms}."
  [[ -z "${left}" && "${alarms}" == 12 ]]
}
step_dashboard() { run 21-dashboard-off dashboard_off; }
step_final() { run 22-final-cleanup bash infra/cleanup.sh --all; }

step_demo() {
  next_page() { read -r -p "Enter shows the next page. "; printf '\033[H\033[2J'; }
  export API_BASE_URL ADMIN_REGISTRATION_CODE
  API_BASE_URL="$(api_url)"; ADMIN_REGISTRATION_CODE="$(admin_code)"
  "${PY}" -m pytest tests/integration -v \
    -k "unauthenticated or tampered or invalid_input or create_an_exam or self_assigned" || return
  next_page
  echo "Unit tests, then integration tests against the live API:"
  grep -h ' passed' "${OUT}/03-unit-tests.txt" "${OUT}/05-integration-tests.txt"
  next_page
  head -n 40 "${OUT}/13-analysis.txt"
  next_page
  # Only what cost something, so that the total of every day stays on the screen.
  awk -F'\t' 'NF < 4 || $3 >= 0.001' "${OUT}/19-billing.txt"
}

# CloudShell forgets installed packages when it closes, and preflight needs some of them.
# locust first: it cannot be imported any more once another package has loaded ssl.
"${PY}" -c 'import locust, boto3, jwt, pytest, requests, yaml' 2>/dev/null \
  || { echo "Installing the Python packages ..."
       "${PY}" -m pip install -q boto3 locust pytest requests pyyaml pyjwt; } \
  || die "pip could not install the packages"
preflight
case "${1:-}" in
  part1) steps=(labrole cleanup deploy verify unit tests sample) ;;
  part2) steps=(seed warm crash results billing sample) ;;
  finish) steps=(dashboard final) ;;
  *) steps=("$@") ;;
esac
[[ ${#steps[@]} -gt 0 ]] || die "say part1, part2, finish or the names of single steps"
for step in "${steps[@]}"; do
  declare -F "step_${step}" >/dev/null || die "unknown step: ${step}"
done
trap 'cd "${OUT}/.." && tar -czf "$(basename "${OUT}").tgz" "$(basename "${OUT}")"' EXIT
for step in "${steps[@]}"; do
  echo; echo "=== ${step} | $(date -u +%H:%M:%SZ) ==="
  "step_${step}" || die "${step} failed, the steps after it did not run"
done
echo; echo "Done at $(date -u +%H:%M:%SZ). Everything to download: ${OUT}.tgz"
