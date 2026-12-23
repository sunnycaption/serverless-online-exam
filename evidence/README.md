# Evidence

Required by the assignment: console and CLI screenshots showing **Account ID,
Region and time**, source code and templates in Git, a report with an
architecture diagram, and a demo video of at most 10 minutes.

Every screenshot must show Account ID, Region and the time. In the console these
are in the top navigation bar; for CLI output, `infra/deploy.sh` and
`infra/verify.sh` print all three at the top of their output.

---

## Week 1

### Environment
- [ ] `week1/environment-audit.txt` — `bash scripts/check-env.sh > evidence/week1/environment-audit.txt`
- [ ] `week1/test-suite.txt` — `python3 -m pytest tests/unit -q > evidence/week1/test-suite.txt`
- [ ] `week1/docker-verification.txt` — the transcript from `docs/docker-guide.md` section 7
- [ ] `week1/template-validation.txt` — `python3 infra/validate_template.py > evidence/week1/template-validation.txt`

### AWS identity and lab
- [ ] `week1/aws-identity.png` — `aws sts get-caller-identity` output
- [ ] `week1/learner-lab.png` — the lab page showing the session is running and the remaining credit

### Deployment
- [ ] `week1/deploy-output.txt` — `bash infra/deploy.sh 2>&1 | tee evidence/week1/deploy-output.txt`
- [ ] `week1/verify-output.txt` — `bash infra/verify.sh 2>&1 | tee evidence/week1/verify-output.txt`
- [ ] `week1/cloudformation-stack.png` — stack in `CREATE_COMPLETE` with the resource count
- [ ] `week1/cloudformation-resources.png` — the resource list

### Per service
- [ ] `week1/dynamodb-tables.png` — four tables, on-demand, showing the GSIs
- [ ] `week1/dynamodb-submissions-indexes.png` — both GSIs with their projections
- [ ] `week1/s3-bucket-public-access.png` — all four blocks on
- [ ] `week1/s3-bucket-encryption.png` — AES256 default encryption
- [ ] `week1/sqs-queues.png` — grading queue and DLQ with `maxReceiveCount: 3`
- [ ] `week1/sns-topic.png` — topic with a **confirmed** subscription
- [ ] `week1/lambda-functions.png` — five functions
- [ ] `week1/lambda-concurrency.png` — reserved concurrency on each, **none above 10**
- [ ] `week1/apigateway-stage.png` — stage showing the throttle rate and burst
- [ ] `week1/cloudwatch-alarms.png` — 12 alarms, each with an SNS action
- [ ] `week1/cloudwatch-dashboard.png` — the dashboard
- [ ] `week1/tags.png` — `Project` and `Owner` tags on resources

### Working system
- [ ] `week1/integration-tests.txt` — `pytest tests/integration -v`
- [ ] `week1/api-smoke.txt` — the curl transcript from `docs/deployment-guide.md` section 5
- [ ] `week1/no-answer-leak.txt` — the `grep -c answerIndex` check returning 0
- [ ] `week1/admin-gate.txt` — self-assigning `role: admin` returning 403

---

## Weeks 2 to 4

### Load testing (advanced requirement 1)
- [ ] `loadtest/u200-*.html`, `u500-*.html`, `u1000-*.html` — Locust reports
- [ ] `loadtest/analyze-output.txt` — `analyze_results.py` output
- [ ] `loadtest/cloudwatch-throttles-200.png`, `-500.png`, `-1000.png`
- [ ] `loadtest/cloudwatch-concurrency.png` — peak at exactly 10, never above
- [ ] `loadtest/cloudwatch-queue-backlog.png`
- [ ] `loadtest/cloudwatch-snapshot.json` — `fetch_cloudwatch.py --output`

### Alarms and notifications (advanced requirement 2)
- [ ] `alarms/alarm-in-alarm-state.png` — `submissions-throttled` in ALARM
- [ ] `alarms/alarm-history.png` — state transitions during the load test
- [ ] `alarms/sns-email.png` — the alert email actually received

### Security (advanced requirement 3)
- [ ] `security/jwt-tests.txt` — the 53 JWT tests passing
- [ ] `security/tampered-token.txt` — 401 on a modified token
- [ ] `security/expired-token.txt` — 401 on an expired token
- [ ] `security/validation-rejections.txt` — 400 on invalid input per endpoint
- [ ] `security/s3-anonymous-403.txt` — anonymous GET on the bucket returning 403

### Cost (advanced requirement 4)
- [ ] `cost/cost-explorer-by-service.png`
- [ ] `cost/learner-lab-credit.png` — credit before and after
- [ ] `cost/cost-model-output.txt` — `python3 scripts/cost_model.py`

### Final
- [ ] `final/architecture-diagram.png` — from `docs/architecture.md`
- [ ] `final/demo-video.mp4` — **10 minutes maximum**
- [ ] `final/cleanup-output.txt` — `infra/cleanup.sh` transcript

---

## Rules

* **Never fabricate a screenshot.** A missing screenshot costs a mark; a faked
  one is academic misconduct.
* **Never mark something VERIFIED that was not checked.** `PROGRESS.md` has a
  BLOCKED state for exactly this.
* **Redact credentials.** Account ID is required and fine. Access keys, secret
  keys and session tokens must never appear. If a terminal screenshot includes
  `aws_secret_access_key`, retake it.
* Capture evidence **as you go**. A lab session ends and takes the resources
  with it, and re-deploying to retake one screenshot wastes a sitting.

## Suggested demo video structure (10 minutes)

| Time | Content |
|---|---|
| 0:00–1:00 | Architecture diagram, services used, the constraints |
| 1:00–2:00 | CloudFormation stack and the deployed resources |
| 2:00–4:00 | Admin creates and publishes an exam; a student sits it; result appears |
| 4:00–5:30 | Anti-cheating: two students get different orders; no answer key in the response |
| 5:30–7:00 | Security: tampered token 401, invalid input 400, admin self-assignment 403 |
| 7:00–8:30 | Load test: throttling, the CloudWatch dashboard, the alarm firing, the email |
| 8:30–9:30 | Cost: the model and the actual bill |
| 9:30–10:00 | What is unfinished, and what would be done next |

## Week 2

`evidence/week2/` holds one transcript per step of `scripts/run-week2.sh`
(01-template-validation ... 09-cloudwatch-metrics), each headed with the
Account ID, region, UTC time and commit hash. `mutation-test.txt` is the
deliberate-error run of the template validator (7/7 caught).

Load test, 200 users, 5 minutes. The final run is the top-level
07/08/10 files and `load-u200/` (commit 74295a2; its CloudWatch cross-check
is at the end of 08, and 10 is the per-function Lambda table). Two earlier
runs are kept because each exposed a defect in the load test itself:

- `u200-run1-retry-storm/`: rejected users retried with no wait, 106k requests.
- `u200-run2-split-login/`: locust also ran the LoginOnly profile, half the users.

`screenshots/` holds the terminal captures (01-04 deploy and components,
11-12 the final load run, `u200-run1-*` and `u200-run2-*` the earlier runs).

`get-experiment/` (screenshots 13-18): the four GET routes switched to an
integration `httpMethod: GET` on Learner Lab. A: the validator blocks it.
B/B2: deployed anyway (validator skipped in the lab copy only), the routes
return 500 and verify.sh fails 2 checks. C: back to POST, deploy.sh and
verify.sh 14/14, stack outputs.

## Week 3 (`week3/`, Learner Lab, 2026-12-23)

- `01`-`12`: the runs the report uses, each with account, region, UTC time and commit.
- `load/`: per load level (u200, u500, u1000) the Locust `_stats.csv`, `_failures.csv`,
  `_stats_history.csv`, HTML report, and `-cloudwatch.json` for the same window (UTC).
  The u200 window also contains the last registrations of the seeding step, so its
  API Gateway request count is higher than Locust's; Lambda figures are not affected.
- `before-trigger-fix/`: the grading trigger was Disabled; verify.sh printed [FAIL]
  but counted 0 failures. A test account's token is redacted in the traceback.
- `discarded/`: earlier attempts (rejected route path, stage limit not applied, and a
  sweep stopped because its students would have run out of attempts).
- Re-check the cost without AWS: `python scripts/measured_cost.py evidence/week3/load`
