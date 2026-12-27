#!/usr/bin/env bash
# Week 3, the runs with the fixes on the Learner Lab. They have to show four things: overload is
# answered with 429 and never 500, all functions together stay within the lab's 10
# Lambda instances, what warming up changes, and the load levels 200, 500 and 1,000.
#
# Run it in the lab's own terminal, after pasting the credentials:
#   bash scripts/run-week3.sh              # everything, about 50 minutes
#   bash scripts/run-week3.sh u500 u1000   # only these steps
#   nohup bash scripts/run-week3.sh > ~/week3.log 2>&1 &   # goes on if the terminal closes
#
# Every step writes evidence/week3/after/<step>.txt with the account, region, UTC
# time and commit at the top, and can be repeated on its own.
OUT="${OUT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/evidence/week3/after}"
source "$(dirname "${BASH_SOURCE[0]}")/run-week2.sh"
export AWS_PAGER="" RESULTS="${OUT}"
PY="${LOAD_PYTHON:-python3.11}"
export LOAD_PYTHON="${PY}"

step_deploy() {
  run 01-deploy bash infra/deploy.sh || return
  echo "Waiting 60 s: the stage serves the old configuration for a moment after a deploy."
  sleep 60
}
step_verify() { run 02-verify bash infra/verify.sh; }
step_unit() {
  run 03-unit-tests "${PY}" -m pytest tests/unit -q \
    && run 03-mutation-test python3 infra/mutation_test.py
}

# Any configuration change makes Lambda start fresh instances.
new_instances() {
  local seconds
  for seconds in 16 15; do
    aws lambda update-function-configuration --function-name "${STACK}-submissions" \
      --timeout "${seconds}" --region "${REGION}" --query Timeout --output text >/dev/null || return
    aws lambda wait function-updated --function-name "${STACK}-submissions" --region "${REGION}"
  done
}

burst() {
  new_instances || return
  "${PY}" - "$(api_url)" <<'PYTHON'
import collections, concurrent.futures, sys, time
import requests

def kind(reply):
    if "SERVER_BUSY" in reply.text:
        return "429 SERVER_BUSY"
    return "429 route limit" if reply.status_code == 429 else "HTTP %d" % reply.status_code

print("120 POST /exams/x/start without a token, 40 at a time. HTTP 401 means Lambda answered.")
for number, state in enumerate(("new instances", "warm", "warm"), 1):
    with concurrent.futures.ThreadPoolExecutor(40) as pool:
        replies = list(pool.map(lambda _: requests.post(
            sys.argv[1] + "/exams/x/start", json={}, timeout=20), range(120)))
    kinds = collections.Counter(map(kind, replies))
    waits = {r.headers.get("Retry-After") for r in replies if "SERVER_BUSY" in r.text}
    print("burst %d (%s): %s, Retry-After of SERVER_BUSY: %s" % (
        number, state, dict(sorted(kinds.items())), ", ".join(map(str, waits)) or "-"))
    wrong = next((r for r in replies if r.status_code not in (401, 429)), None)
    if wrong is not None:
        sys.exit("HTTP %d must not happen. Its body: %s" % (wrong.status_code, wrong.text[:300]))
    time.sleep(3)
PYTHON
}
step_burst() { run 04-burst burst; }

# A crashed function and a full one have the same response type in API Gateway, so both
# reach the client as 429. The alarm lambda-errors has to tell them apart.
crash() {
  local name="${STACK}-reports" url handler healthy broken restored since alarm=""
  url="$(api_url)/reports/exams/x/stats"
  handler="$(aws lambda get-function-configuration --function-name "${name}" --region "${REGION}" \
    --query Handler --output text)" || return
  call() { curl -s -w ' HTTP %{http_code}' "${url}"; }
  point_to() {
    aws lambda update-function-configuration --function-name "${name}" --handler "$1" \
      --region "${REGION}" --query Handler --output text
    aws lambda wait function-updated --function-name "${name}" --region "${REGION}"
  }
  echo "GET /reports/exams/x/stats without a token. HTTP 401 means the function answered."
  healthy="$(call)"; echo "healthy:  ${healthy}"
  point_to broken.nope
  since="$(date -u +%FT%TZ)"
  broken="$(call)"; echo "crashing: ${broken}"
  point_to "${handler}"
  restored="$(call)"; echo "restored: ${restored}"
  echo "Crashed at ${since}. The alarm lambda-errors, checked for up to 5 minutes:"
  for _ in {1..20}; do
    alarm="$(aws cloudwatch describe-alarm-history --alarm-name "${STACK}-lambda-errors" \
      --history-item-type StateUpdate --start-date "${since}" --region "${REGION}" \
      --query "AlarmHistoryItems[?contains(HistorySummary, 'to ALARM')].[Timestamp,HistorySummary]" \
      --output text)"
    [[ -z "${alarm}" ]] || break
    sleep 15
  done
  echo "${alarm:-no alarm}"
  [[ "${healthy}" == *"HTTP 401" && "${broken}" != *"HTTP 401" && "${restored}" == *"HTTP 401" \
     && -n "${alarm}" ]]
}
step_crash() { run 04-crashed-function crash; }

step_tests() {
  export API_BASE_URL ADMIN_REGISTRATION_CODE
  API_BASE_URL="$(api_url)"; ADMIN_REGISTRATION_CODE="$(admin_code)"
  run 05-integration-tests "${PY}" -m pytest tests/integration -v -rA
}

# A real token, issued more than an hour ago, must be refused by the live API.
expired_token() {
  local token issued reply
  read -r issued token < <("${PY}" -c '
import json
seed = json.load(open("load-tests/tokens.json"))
print(seed["createdAt"], seed["tokens"][0]["token"])')
  [[ -n "${token}" ]] || { echo "no earlier tokens.json to take a token from"; return 1; }
  echo "GET /exams with a token issued at ${issued}; tokens live for one hour"
  reply="$(curl -s -w '\nHTTP %{http_code}' -H "Authorization: Bearer ${token}" "$(api_url)/exams")"
  echo "${reply}"
  [[ "${reply}" == *"HTTP 401" ]]
}
step_expired() { run 06-expired-token expired_token; }

step_seed() {
  export API_BASE_URL ADMIN_REGISTRATION_CODE
  API_BASE_URL="$(api_url)"; ADMIN_REGISTRATION_CODE="$(admin_code)"
  run 07-seed-users "${PY}" load-tests/seed_users.py --users "${SEED_USERS:-1050}"
}

# level <file> <users> <label> <warm>: a new exam, so nobody has used-up attempts, and
# new students as well once the tokens of the others are too old
level() {
  export API_BASE_URL ADMIN_REGISTRATION_CODE
  API_BASE_URL="$(api_url)"; ADMIN_REGISTRATION_CODE="$(admin_code)"
  "${PY}" load-tests/seed_users.py --reuse-tokens || step_seed || return
  USERS="$2" SPAWN_RATE="$(($2 / 10))" LABEL="$3" WARM="$4" run "$1" bash load-tests/run-load-test.sh
}
step_cold() { new_instances && level 08-load-200-cold 200 cold 0; }
step_warm() { level 09-load-200-warm 200 warm 1; }
step_u500() { level 10-load-500-warm 500 warm 1; }
step_u1000() { level 11-load-1000-warm 1000 warm 1; }

# --- wrap-up: read everything back once CloudWatch has settled ---------------
cloudwatch_again() {
  local file
  for file in "${OUT}"/u*-cloudwatch.json; do
    echo; echo "##### $(basename "${file}")"
    python3 load-tests/fetch_cloudwatch.py --window-of "${file}" --output "${file}"
  done
}
account_peaks() {
  local file
  for file in evidence/week3/load/u*-cloudwatch.json "${OUT}"/u*-cloudwatch.json; do
    echo "$(basename "${file}" -cloudwatch.json): $(python3 load-tests/fetch_cloudwatch.py \
      --window-of "${file}" | grep -A1 'All Lambda functions' | tail -1 | tr -s ' ')"
  done
}
started() { sed -n 's/^ UTC time *: //p' "${OUT}/01-deploy.txt" | head -n 1; }  # of this run
first_requests() { # first_requests <label> <from> <to>
  echo "--- $1"
  aws logs filter-log-events --log-group-name "/aws/lambda/${STACK}-submissions" --region "${REGION}" \
    --filter-pattern '"Init Duration"' --start-time "$(date -u -d "$2" +%s)000" \
    --end-time "$(date -u -d "$3" +%s)000" --query 'events[].[message]' --output text \
    | grep -o 'Duration: .*' | sed -E 's/Billed Duration: [0-9]+ ms//; s/Max Memory Used: [0-9]+ MB//' | tr -s '[:blank:]' ' '
}
auth_per_hour() { # auth_per_hour <metric> <statistic>
  aws cloudwatch get-metric-statistics --namespace AWS/Lambda --metric-name "$1" --region "${REGION}" \
    --dimensions "Name=FunctionName,Value=${STACK}-auth" --statistics "$2" --period 3600 \
    --start-time 2026-12-23T12:00:00Z --end-time "$(date -u +%FT%TZ)" \
    --query "sort_by(Datapoints,&Timestamp)[].[Timestamp,$2]" --output text
}
start_up() {
  echo "First request of every new submissions instance, from the REPORT lines"
  first_requests "2026-12-23, 200 users, 256 MB" 2026-12-23T12:36:00Z 2026-12-23T12:38:00Z
  first_requests "this run" "$(started)" now
  echo "--- auth function, mean ms per hour (512 MB in the first run, 1,769 MB from 16:00 UTC on)"
  auth_per_hour Duration Average
  echo "--- auth function, requests served per hour"
  auth_per_hour Invocations Sum
  echo "--- auth function, requests refused per hour because its instances were busy"
  auth_per_hour Throttles Sum
}
time_per_route() { # from the "ms" field of the function's own log lines, without the refused requests
  local file window id
  echo "route, requests, mean ms, p95 ms"
  for file in evidence/week3/load/u*-cloudwatch.json "${OUT}"/u*-cloudwatch.json; do
    window="$(python3 -c '
import datetime, json, sys
window = json.load(open(sys.argv[1]))["window"]
for edge in ("start", "end"):
    print("--%s-time %d" % (edge, datetime.datetime.fromisoformat(window[edge]).timestamp()))' "${file}")"
    id="$(aws logs start-query --log-group-name "/aws/lambda/${STACK}-submissions" --region "${REGION}" \
      ${window} --query-string 'filter msg = "request ok"
        | stats count(*), avg(ms), pct(ms, 95) by route | sort route' --query queryId --output text)" || return
    sleep 5
    echo "--- $(basename "${file}" -cloudwatch.json)"
    aws logs get-query-results --query-id "${id}" --region "${REGION}" \
      --query 'results[*][*].value' --output text
  done
}
step_routes() { run 21-time-per-route time_per_route; }
alarms() {
  local kind
  for kind in StateUpdate Action; do
    echo "--- ${kind}"
    aws cloudwatch describe-alarm-history --history-item-type "${kind}" --region "${REGION}" \
      --start-date "$(date -u -d "$(started)" +%FT%TZ)" \
      --query 'reverse(AlarmHistoryItems[].[Timestamp,AlarmName,HistorySummary])' --output text \
      | sed -E "s/\.[0-9]+[+-][0-9:]+//; s/arn:aws:sns:[^:]+:[0-9]+://; s/${STACK}-//g"
  done
}
queues() {
  local key
  for key in GradingQueueUrl GradingDlqUrl; do
    echo "${key} (waiting, in flight): $(aws sqs get-queue-attributes --queue-url "$(output "${key}")" \
      --region "${REGION}" --attribute-names ApproximateNumberOfMessages \
      ApproximateNumberOfMessagesNotVisible --query Attributes --output text)"
  done
}
billing() {
  local usage='{"Dimensions":{"Key":"RECORD_TYPE","Values":["Usage"]}}' until
  until="$(date -u -d tomorrow +%F)"
  echo "USD before the lab's credits. The last day is incomplete: AWS needs about 24 hours."
  aws ce get-cost-and-usage --time-period "Start=2026-12-17,End=${until}" --granularity DAILY \
    --metrics UnblendedCost --filter "${usage}" \
    --query 'ResultsByTime[].[TimePeriod.Start,Total.UnblendedCost.Amount]' --output text
  echo "--- 2026-12-23: service, usage, USD, quantity"
  aws ce get-cost-and-usage --time-period Start=2026-12-23,End=2026-12-24 --granularity DAILY \
    --metrics UnblendedCost UsageQuantity --filter "${usage}" \
    --group-by Type=DIMENSION,Key=SERVICE Type=DIMENSION,Key=USAGE_TYPE \
    --query 'ResultsByTime[].Groups[].[Keys[0],Keys[1],Metrics.UnblendedCost.Amount,Metrics.UsageQuantity.Amount]' \
    --output text
}
step_billing() { run 19-billing billing; }
step_wrapup() {
  local bad=0
  run 12-cloudwatch cloudwatch_again || bad=1
  run 13-analysis "${PY}" load-tests/analyze_results.py "${OUT}" || bad=1
  run 14-measured-cost "${PY}" scripts/measured_cost.py "${OUT}" || bad=1
  run 15-lambda-peak-all-functions account_peaks || bad=1
  run 16-start-up start_up || bad=1
  run 17-alarms alarms || bad=1
  run 18-queues queues || bad=1
  step_billing || bad=1
  step_routes || bad=1
  return "${bad}"
}

# scripts/run-week4.sh sources this file for the functions above.
[[ "${BASH_SOURCE[0]}" == "$0" ]] || return 0

preflight
"${PY}" -c 'import jwt, locust, pytest, requests, yaml' \
  || die "first run: ${PY} -m pip install --user locust pytest requests pyyaml pyjwt"
steps=("$@")
[[ ${#steps[@]} -gt 0 ]] || steps=(deploy verify unit burst crash tests expired seed cold warm u500 u1000 wrapup)
failed=""
for step in "${steps[@]}"; do
  declare -F "step_${step}" >/dev/null || die "unknown step: ${step}"
  echo; echo "=== ${step} | $(date -u +%H:%M:%SZ) ==="
  "step_${step}" && continue
  failed="${failed} ${step}"
  # Load figures mean nothing without the deployment, or while a full Lambda is still a 500.
  [[ "${step}" == deploy || "${step}" == burst ]] && break
done
echo; echo "Done at $(date -u +%H:%M:%SZ). Evidence is in evidence/week3/after/."
[[ -z "${failed}" ]] || die "failed step(s):${failed}"
