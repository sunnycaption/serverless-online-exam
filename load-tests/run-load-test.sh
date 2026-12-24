#!/usr/bin/env bash
# Headless load test with CSV output for the report.
#
# Prerequisites:
#   export API_BASE_URL=https://....execute-api.us-east-1.amazonaws.com/dev
#   python3 load-tests/seed_users.py --users 250
#
# Usage:
#   bash load-tests/run-load-test.sh                 # one run at USERS
#   USERS=500 RUN_TIME=5m bash load-tests/run-load-test.sh
#   SWEEP=1 bash load-tests/run-load-test.sh         # 200, 500 and 1000 in sequence
#   WARM=1 LABEL=warm bash load-tests/run-load-test.sh   # start every instance first
#
# COST WARNING: a sweep sends on the order of tens of thousands of requests.
# Read docs/cost-estimation.md and get agreement before running the 1,000-user
# step. The dominant cost is API Gateway requests, not Lambda duration.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RESULTS="${RESULTS:-${ROOT}/load-tests/results}"
BASE_URL="${API_BASE_URL:-}"
USERS="${USERS:-200}"
SPAWN_RATE="${SPAWN_RATE:-20}"
RUN_TIME="${RUN_TIME:-5m}"
SWEEP="${SWEEP:-0}"
WARM="${WARM:-0}"
LABEL="${LABEL:-}"

[[ -n "${BASE_URL}" ]] || { echo "ERROR: set API_BASE_URL first." >&2; exit 1; }
command -v locust >/dev/null 2>&1 || { echo "ERROR: locust not installed. pip install -r requirements-dev.txt" >&2; exit 1; }
[[ -f "${ROOT}/load-tests/tokens.json" ]] || { echo "ERROR: run load-tests/seed_users.py first." >&2; exit 1; }

mkdir -p "${RESULTS}"

one_run() {
  local users="$1" spawn="$2" duration="$3"
  if [[ "${WARM}" == "1" ]]; then
    echo "Warming up: 40 requests, 20 at a time, so that every instance is started."
    seq 40 | xargs -P 20 -I{} curl -s -o /dev/null -X POST "${BASE_URL}/exams/warm/start"
  fi
  # CloudWatch counts whole minutes: begin on one, so that seeding and warm-up
  # traffic stays out of this run's figures.
  sleep $(( 60 - 10#$(date +%S) ))
  local started; started="$(date +%s)"
  local stamp; stamp="$(date -u '+%Y%m%dT%H%M%SZ')"
  local prefix="${RESULTS}/u${users}${LABEL:+-${LABEL}}-${stamp}"

  echo
  echo "=============================================================="
  echo " Load test: ${users} simulated users, spawn ${spawn}/s, ${duration}"
  echo " Target:    ${BASE_URL}"
  echo " Started:   $(date -u '+%Y-%m-%dT%H:%M:%SZ') UTC"
  echo " Output:    ${prefix}*"
  echo "=============================================================="

  # ExamTaker only: @tag("auth") on LoginOnly does not exclude it without --tags,
  # so locust split the users 50/50 with the login profile.
  # --csv-full-history records a time series, not just final totals, which is
  # what makes the throttling onset visible in the report.
  locust -f "${ROOT}/load-tests/locustfile.py" \
    --headless \
    --host "${BASE_URL}" \
    --users "${users}" \
    --spawn-rate "${spawn}" \
    --run-time "${duration}" \
    --csv "${prefix}" \
    --csv-full-history \
    --html "${prefix}.html" \
    --exit-code-on-error 0 \
    ExamTaker \
    2>&1 | tee "${prefix}.log"

  echo "Finished: $(date -u '+%Y-%m-%dT%H:%M:%SZ') UTC"

  echo
  echo "Waiting 120s: the grading queue drains and CloudWatch catches up ..."
  sleep 120

  if command -v aws >/dev/null 2>&1; then
    echo
    echo "--- CloudWatch cross-check, this run only ---"
    python3 "${ROOT}/load-tests/fetch_cloudwatch.py" --since "${started}" \
      --output "${prefix}-cloudwatch.json" || echo "(CloudWatch fetch skipped)"
  fi
}

# Each sweep step gets its own exam, so no step inherits used-up attempts.
fresh_exam() { "${LOAD_PYTHON:-python3}" "${ROOT}/load-tests/seed_users.py" --reuse-tokens; }

if [[ "${SWEEP}" == "1" ]]; then
  echo "Sweep mode: 200 -> 500 -> 1000 simulated users."
  echo "Needs ADMIN_REGISTRATION_CODE. Each step is followed by a cooldown. Total time is roughly 25 minutes."
  fresh_exam; one_run 200 20 "${RUN_TIME}"
  fresh_exam; one_run 500 50 "${RUN_TIME}"
  fresh_exam; one_run 1000 100 "${RUN_TIME}"
else
  one_run "${USERS}" "${SPAWN_RATE}" "${RUN_TIME}"
fi

echo
echo "All runs complete. Build the report table with:"
echo "  python3 load-tests/analyze_results.py load-tests/results"
