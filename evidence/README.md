# Evidence

Every transcript of weeks 2 and 3 starts with the Account ID, region, UTC time and
commit hash. The resources live in the student's Learner Lab account and only exist
while a lab session runs, so the raw data is kept here.

## Re-check the numbers without AWS

These commands need only Python and the files in this repository:

```bash
python load-tests/analyze_results.py evidence/week3/load   # requests, latency, errors; client against CloudWatch
python scripts/measured_cost.py evidence/week3/load        # cost from the CloudWatch counts
python load-tests/concurrency_model.py --compare           # capacity model against the four measured runs
python infra/validate_template.py                          # 12 rules over the template
python infra/mutation_test.py                              # 8 deliberate errors, all must be caught
```

`*_stats.csv` is Locust's own summary, seen from the client. `*-cloudwatch.json` holds
what AWS counted in the same window. The two are independent, which is what makes the
comparison worth something.

## Week 1 (`week1/`, offline)

Environment audit, test suite, template validation, Docker, and the deployment scripts
run against a stand-in for the AWS CLI. Nothing in this folder comes from AWS.

## Rules

* **Never fabricate a screenshot.** A missing screenshot costs a mark; a faked
  one is academic misconduct.
* **Never mark something VERIFIED that was not checked.** `PROGRESS.md` has a
  COMPLETED state for exactly this.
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
