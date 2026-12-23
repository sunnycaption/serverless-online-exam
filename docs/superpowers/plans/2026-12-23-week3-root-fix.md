# Week 3 Root Fix Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Overload reaches the client as 429 instead of 500, all functions together stay within 10 Lambda instances, and one more lab run proves it with data the teacher can re-check.

**Architecture:** An API Gateway gateway response turns Lambda's refusal into 429. The ten instances are split across the five functions, and the exam function gets more memory and does its start-up work before the first request. The load tools and the capacity model are corrected first, so the lab run has a prediction to be compared with.

**Tech Stack:** CloudFormation, Python 3.12 Lambda, bash, Locust, pytest.

**Spec:** `docs/superpowers/specs/2026-12-23-week3-root-fix-design.md`

## Global Constraints

- Branch `week3-root-fix`. Commit author `Le Thi Thanh Thuy <228666844+sunnycaption@users.noreply.github.com>`, no co-author trailer (repo convention).
- Reserved concurrency: submissions 5, grading 2, auth 1, exams 1, reports 1; the total never exceeds 10.
- Overload reply: HTTP 429, header `Retry-After: 2`, body `{"error":{"code":"SERVER_BUSY","message":"All exam servers are busy. Retry in a few seconds."}}`.
- Route throttle on start, submit and results: 20 req/s, burst 5 each (first planned as 12 and 2, 2, 1; changed in Task 5 after the model showed needless refusals).
- Anything run with `python3` in the lab must work on Python 3.7.
- Leave `baocaotuan2.docx` and `docs/minh-chung-tuan-2.docx` alone: they are the student's.
- No e-mail address, token or credential in the repository. No estimated figure where a measurement belongs.

## Review Focus

- The stack already exists: a changed template default must reach it (Task 2, `test_template_defaults_reach_an_existing_stack`).
- Redeploying without `ALERT_EMAIL` must keep the confirmed subscription (Task 2, `test_alert_email_is_left_alone_when_not_given`).
- SSM failing while Lambda initialises must not break the function for good (Task 3, `test_a_failing_loader_does_not_break_the_import`).
- Seeding against a one-instance auth function meets 429s and must retry, not lose the account (Task 4, `test_seeding_retries_when_auth_is_busy`).
- Runs recorded at 256 MB must still be priced at 256 MB (Task 4, `test_cost_uses_the_memory_of_the_run`).

---

### Task 1: A full Lambda answers 429

**Files:**
- Modify: `infra/template-week1.yaml` (RestApi Body), `tests/integration/test_live_api.py`, `docs/api-design.md` section 4
- Test: `tests/unit/test_validate_template.py`

**Interfaces:**
- Produces: `load_template() -> dict` in the test file (CloudFormation tags read as plain values); error code `SERVER_BUSY`.

- [ ] **Step 1: Failing test** `test_a_full_lambda_reaches_the_client_as_429`

```python
reply = load_template()["Resources"]["RestApi"]["Properties"]["Body"][
    "x-amazon-apigateway-gateway-responses"]["API_CONFIGURATION_ERROR"]
assert reply["statusCode"] == "429"
assert reply["responseParameters"]["gatewayresponse.header.Retry-After"] == "'2'"
assert json.loads(reply["responseTemplates"]["application/json"])["error"]["code"] == "SERVER_BUSY"
```

- [ ] **Step 2:** Run `python -m pytest tests/unit/test_validate_template.py -q`. Expected: 1 failed, KeyError.
- [ ] **Step 3:** Add the gateway response to the OpenAPI body with the values above.
- [ ] **Step 4:** Live test `test_throttling_returns_429_under_a_burst`: keep `set(statuses) <= {401, 429}`, drop the text match on "Too Many Requests", print how many 429s say `SERVER_BUSY`.
- [ ] **Step 5:** `docs/api-design.md` section 4: the two 429s, who sends each, `Retry-After`, and the trade-off that an integration misconfiguration now also shows as 429.
- [ ] **Step 6:** Run the test file and `python infra/validate_template.py`. Expected: pass, `All checks passed.` Commit.

### Task 2: Ten instances in total

**Files:**
- Modify: `infra/template-week1.yaml`, `infra/validate_template.py` (rule 5), `infra/mutation_test.py`, `infra/deploy.sh`, `infra/verify.sh`
- Test: `tests/unit/test_validate_template.py`, `tests/unit/test_deploy_script.py` (runs on Linux only)

**Interfaces:**
- Consumes: `load_template()`.
- Produces: `deploy.sh` passes every `*ReservedConcurrency` and `ApiThrottle*` default read from the template.

- [ ] **Step 1: Failing tests**

```python
def test_all_functions_together_stay_within_ten_instances():
    defaults = [spec["Default"] for name, spec in load_template()["Parameters"].items()
                if name.endswith("ReservedConcurrency")]
    assert len(defaults) == 5 and sum(defaults) <= 10

def test_grading_never_pulls_more_batches_than_it_has_instances():
    # otherwise throttled batches count as failed receives and end in the DLQ
    template = load_template()
    mapping = template["Resources"]["GradingEventSourceMapping"]["Properties"]
    assert (mapping["ScalingConfig"]["MaximumConcurrency"]
            == template["Parameters"]["GradingReservedConcurrency"]["Default"])
```

  In `test_every_deliberate_error_is_caught` expect `8/8 caught`. In `test_deploy_script.py`: `test_template_defaults_reach_an_existing_stack` (overrides hold `SubmissionsReservedConcurrency=5` and `ApiThrottleRateLimit=100`) and `test_alert_email_is_left_alone_when_not_given` (no `AlertEmail` key in the overrides).

- [ ] **Step 2:** Run the validator tests. Expected: 3 failed.
- [ ] **Step 3:** Template: the defaults from Global Constraints, `ScalingConfig: {MaximumConcurrency: 2}`, `MemorySize` submissions 1024 and auth 1769, route throttles 12/s with burst 2, 2, 1.
- [ ] **Step 4:** Validator rule 5 also fails with `adds up to N across all functions, above the limit of 10`. Mutation 1 matches the new submissions default; mutation 8 raises the grading default to 3.
- [ ] **Step 5:** `deploy.sh`: read the tunable defaults from the template's Parameters section with awk and pass them; pass `AlertEmail` only when `ALERT_EMAIL` is set. `verify.sh`: one more check that the reserved values add up to at most 10.
- [ ] **Step 6:** Run `python -m pytest tests/unit/test_validate_template.py -q`, `python infra/mutation_test.py`, `bash -n infra/deploy.sh infra/verify.sh`. Expected: pass, `8/8 caught`. Commit.

### Task 3: Start-up work leaves the first request

**Files:**
- Modify: `src/common/aws.py`, the five `src/*/handler.py`
- Test: `tests/unit/test_preload.py`

**Interfaces:**
- Produces: `aws.ddb_resource()` and `aws.preload(*loaders) -> None`. `preload` does nothing unless `AWS_LAMBDA_FUNCTION_NAME` is set; it then calls `ddb_resource` and each loader, and logs a loader that raises instead of raising.

- [ ] **Step 1: Failing tests**

```python
def test_nothing_is_loaded_outside_lambda(monkeypatch): ...      # loader not called
def test_loaders_run_during_lambda_init(monkeypatch): ...        # ddb_resource and loader called once
def test_a_failing_loader_does_not_break_the_import(monkeypatch): ...  # RuntimeError swallowed, later loaders still run
def test_submissions_handler_loads_the_key_before_the_first_request(monkeypatch): ...
    # import handler with AWS_LAMBDA_FUNCTION_NAME set and a stub boto3: get_parameter called once
```

- [ ] **Step 2:** Run `python -m pytest tests/unit/test_preload.py -q`. Expected: fail, no attribute `preload`.
- [ ] **Step 3:** Implement. Handlers call it once after `logger`: submissions `aws.preload(config.get_jwt_secret, aws.sqs)`; auth `aws.preload(config.get_jwt_secret, aws.ddb_client)`; exams `aws.preload(config.get_jwt_secret)`; reports `aws.preload(config.get_jwt_secret, aws.s3)`; grading `aws.preload()`. Correct the module docstring, which claims lazy loading is cheaper.
- [ ] **Step 4:** Run the whole unit suite. Expected: only the 8 known Windows failures in `test_deploy_script.py`. Commit.

### Task 4: The load test measures what it says

**Files:**
- Modify: `load-tests/locustfile.py`, `load-tests/run-load-test.sh`, `load-tests/seed_users.py`, `load-tests/fetch_cloudwatch.py`, `load-tests/analyze_results.py`, `scripts/measured_cost.py`
- Test: `tests/unit/test_load_tools.py`

**Interfaces:**
- Produces: `locustfile.grading_seconds(result: dict) -> float | None` (`gradedAt - submittedAt`); summary lines `refused by a full Lambda (429)`, `submits retried`, `papers lost`; `seed_users.post_when_free(session, url, payload)`; CloudWatch JSON keys `memoryMb` (`sub`, `grad`) and metric `account_ConcurrentExecutions`; `run-load-test.sh` reads `WARM=1` and `LABEL`.

- [ ] **Step 1: Failing tests** for the two Review Focus lines, plus:

```python
def test_grading_time_comes_from_the_server():
    # run in a subprocess: importing locust patches the interpreter
    assert grading_seconds({"submittedAt": "2026-12-24T10:00:00Z", "gradedAt": "2026-12-24T10:00:07Z"}) == 7
def test_analysis_ties_client_errors_to_lambda_throttles():
    # evidence/week3/load: 138, 146 and 322 on both sides
```

- [ ] **Step 2:** Run `python -m pytest tests/unit/test_load_tools.py -q`. Expected: fail.
- [ ] **Step 3:** Implement. A submit that gets 429 waits 1-3 s times the attempt number and tries again, 6 attempts at most, then counts as a lost paper. `WARM=1` sends 40 unauthenticated `POST /exams/warm/start`, 20 at a time, then waits 3 s. `analyze_results.py` prints one cross-check row per run: HTTP 500, route 429, full-Lambda 429, Lambda Throttles, API 5XX. `measured_cost.py` uses `memoryMb` and falls back to 256.
- [ ] **Step 4:** Run the tests, `python load-tests/analyze_results.py evidence/week3/load` and `python scripts/measured_cost.py evidence/week3/load`. Expected: pass; throttles equal 5XX; total still $0.2198. Commit.

### Task 5: The model follows the load script

**Files:**
- Modify: `load-tests/concurrency_model.py` (simulation rewritten, Erlang-B kept), `docs/load-test-plan.md` sections 3 and 7
- Test: `tests/unit/test_concurrency_model.py`
- Create: `evidence/week3/after/model-prediction.json`

**Interfaces:**
- Produces: `simulate(users, spawn_rate, tokens, max_attempts, slots, route_limits=None, service_scale=1.0, first_request=4.1, warm=False, seed=1) -> dict` with `requests`, `papers`, `refused`, `routeLimited`; `MEASURED_RUNS`, the four runs with their settings and measured counts; CLI flags `--compare` and `--json`.

- [ ] **Step 1: Failing tests**

```python
@pytest.mark.parametrize("run", MEASURED_RUNS, ids=lambda run: run["name"])
def test_request_count_is_within_five_percent(run): ...
def test_two_hundred_user_ramp_is_explained():    # refused within 10% of 138, over seeds 1-5
def test_warming_alone_does_not_remove_the_ramp_errors():   # warm=True still refuses 80 or more
def test_ten_attempts_send_fewer_requests_than_one():       # why the week 2 explanation was wrong
```

- [ ] **Step 2:** Run it. Expected: fail, no `simulate`.
- [ ] **Step 3:** Rewrite the simulation as `load-tests/locustfile.py` behaves: 5-15 s wait between every two steps, think time 20 x U(0.15, 0.4) s, one poll per paper, users released in one batch per second, a new token per attempt, no retry on start. Service times from the measurement: start 106 ms, submit 86 ms, results 31 ms, plus 74 ms outside Lambda.
- [ ] **Step 4:** Write the prediction for the next run (5 slots, warm, `service_scale` 0.45) to `evidence/week3/after/model-prediction.json`. Fill sections 3 and 7 of the load test plan with the 23 December numbers and the correction.
- [ ] **Step 5:** Run the tests and `python load-tests/concurrency_model.py --compare`. Expected: pass, four rows within 5%. Commit.

### Task 6: One script for the lab session

**Files:**
- Create: `scripts/run-week3.sh`
- Modify: `scripts/run-week2.sh` (`OUT` overridable; stops before running steps when sourced)

**Interfaces:**
- Consumes: `run`, `header`, `api_url`, `admin_code`, `output`, `preflight` from `run-week2.sh`; `WARM`, `LABEL` from Task 4.
- Produces: steps `deploy verify tests burst expired seed cold warm u500 u1000 wrapup`, each writing to `evidence/week3/after/`.

- [ ] **Step 1:** Write the steps. `cold` changes the submissions timeout to 16 and back to 15 so that every instance is new, then runs 200 users. `warm` repeats it with `WARM=1`. `expired` calls `GET /exams` with a token from the previous `tokens.json` and prints only the status and the error code. `wrapup` re-reads CloudWatch per run and for the 23 December windows, then cost, start-up times from the REPORT lines, alarm history, queues, and Cost Explorer without credits.
- [ ] **Step 2:** Dry run in Git Bash with stub `aws`, `locust`, `curl` and `python3` on PATH. Expected: every step writes a file with account, region, UTC time and commit, and no token or address appears in any of them. Commit.

### Task 7: The repository tells the current truth

**Files:**
- Modify: `docs/ai-assistance.md`, `WORKLOG.md`, `PROGRESS.md`, `SESSION_HANDOFF.md`, `README.md`, `docs/architecture.md`, `scripts/check-docs-consistency.py`

- [ ] **Step 1:** Run `python scripts/check-docs-consistency.py`. Expected: 22 mismatches (the failing test).
- [ ] **Step 2:** `ai-assistance.md`: who did what in weeks 2 and 3, including that the AI ran the AWS commands and measurements and drafted the reports, and that the student signed in, started the lab and pasted credentials. `WORKLOG.md`: weeks 1 and 2 hours exactly as in the submitted reports (8 h and 11 h); week 3 tasks with the hours left blank. `PROGRESS.md` and `README.md`: deployed, measured, current limits. `SESSION_HANDOFF.md`: a line saying it is a record of 9 December.
- [ ] **Step 3:** The script checks living documents only; dated reports and the handoff are records.
- [ ] **Step 4:** Run it again. Expected: 0 mismatches. Commit.

## After the tasks

Whole-branch review, fixes, push the branch. The remaining work needs the student:

1. **Lab run** (student starts the lab and pastes credentials). First check: does the burst return `SERVER_BUSY`? If a 500 is left, find the response type with `$context.error.responseType` and correct the template before anything is measured. Then the steps of `run-week3.sh`, and screenshots.
2. **Report.** Numbers from `evidence/week3/after/` only; structure of weeks 1 and 2 plus a table of the teacher's requirements and a correction of the week 2 figures; written with humanizer; the AI declaration stays. Update the diagram, cost documents and section 7 of the load test plan, then Word, merge to `main`, zip.
