# Evidence

Every transcript of weeks 2 to 4 starts with the Account ID, region, UTC time and
commit hash. The system ran in a Learner Lab account and was deleted on 2026-12-28
(`week4/22-final-cleanup.txt`), so the raw data is kept here.

## Re-check the numbers without AWS

These commands need only Python and the files in this repository:

```bash
python load-tests/analyze_results.py evidence/week3/after  # requests, latency, errors; client against CloudWatch
python scripts/measured_cost.py evidence/week3/after       # cost from the CloudWatch counts
python load-tests/concurrency_model.py --compare           # capacity model against the measured runs
# the last three need Python 3.10 or later (python3.11 on the Learner Lab) and: pip install -r requirements-dev.txt
python infra/validate_template.py                          # 13 rules over the template
python infra/mutation_test.py                              # 8 deliberate errors, all must be caught
python -m pytest tests/unit -q                             # unit tests
```

`*_stats.csv` is Locust's own summary, seen from the client. `*-cloudwatch.json` holds
what AWS counted in the same window. The two are independent, which is what makes the
comparison worth something. The first two commands take any folder with these files:
`evidence/week3/load`, `after/run2` and `after` are the three sets of week 3, and
`evidence/week4` is the run of week 4.

## Week 1 (`week1/`, offline)

Environment audit, test suite, template validation, Docker, and the deployment scripts
run against a stand-in for the AWS CLI. Nothing in this folder comes from AWS.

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

## Week 3 (`week3/`, Learner Lab, 2026-12-23 and 24)

Three sets of load tests ran on 23 December. The last one, in `after/`, has the main figures of
the report.

- `01`-`12`: the steps of the first set, each with account, region, UTC time and commit.
- `load/`: per load level (u200, u500, u1000) the Locust `_stats.csv`, `_failures.csv`,
  `_stats_history.csv`, HTML report, and `-cloudwatch.json` for the same window (UTC).
  The u200 window also contains the last registrations of the seeding step, so its
  API Gateway request count is higher than Locust's; Lambda figures are not affected.
- `after/`: the third set, from 17:35 UTC, commit 363e852, with every fix except the one to
  the alarms (next item). One file per step
  of `scripts/run-week3.sh`, and per load level the same files as in `load/`.
  `model-prediction.json` was committed before the run. `20-new-connection.txt` (17:15 UTC)
  measures what opening a connection costs. The `ValidationError` in `01-deploy.txt` is AWS
  refusing to check a template of more than 51,200 bytes. The deployment itself went through
  S3 and succeeded, and `deploy.sh` no longer asks for that check.
- `after/alarm-fix/`: the alarm `lambda-errors` missed the crash test of 17:39 UTC
  (`after/04-crashed-function.txt`; `after/17-alarms.txt` has no entry for it). This folder
  holds the deployment of the fix, commit 6b8f403, on 24 December from AWS CloudShell, and
  the crash test repeated with it: the alarm fired after 55 s and SNS took the message. The
  commit changes only the alarms and the lab script, so the load tests still describe the
  system. `06-alarm-email.png` is the e-mail of that alarm, opened on 28 December: OK to
  ALARM at 02:25:14 UTC, the second `05-alarm-history.txt` names. Gmail shows Vietnam time.
- `after/06-expired-token.txt`, `19-billing.txt`, `21-time-per-route.txt`,
  `22-slow-grading.txt`, `24-5xx-before-the-load-tests.txt` and
  `alarm-fix/05-alarm-history.txt` were written later on 24 December, so their headers name
  a later commit than the load tests. File 24 explains the 5XX that the dashboard
  (`after/screenshots/07-dashboard.png`) shows while the accounts
  are created.
- `after/23-recheck-on-lab.txt`: the commands at the top of this file, run on 24 December
  in the Learner Lab terminal from a fresh clone and without AWS credentials.
- `after/run2/`: the second set, 16:41 to 17:25 UTC, commit afba5e6. No client received a 500,
  but at 1,000 users the grading queue grew to 45 s. Its 500-user window also contains the 30
  requests of `20-new-connection.txt`. These files were written in the folder above, so the
  paths printed inside them lack `run2/`.
- `after/wrong-response-type/`: the first attempt at the fix, 16:21 UTC. A full Lambda was
  still answered with 500, because the gateway response had the wrong type; the replies in
  `04-burst.txt` name the right one. The header of `04-crashed-function.txt` in this folder
  says afba5e6, but the deployed stack was still d803e5a.
- `screenshots/`: the first set and the confirmed SNS address. `*-crop.png` are the same
  pictures cut to the terminal, for the report.
- `before-trigger-fix/`: the grading trigger was Disabled and 400 papers were waiting;
  verify.sh printed [FAIL] but counted 0 failures. A test account's token is redacted in the traceback.
- `discarded/`: earlier attempts (rejected route path, stage limit not applied, and a
  sweep stopped because its students would have run out of attempts).

## Week 4 (`week4/`, Learner Lab, 2026-12-28)

The system of 24 December was deleted, built again from nothing, tested and deleted for good,
all from AWS CloudShell. One file per step of `scripts/run-week4.sh`. The files `00` to `18` and
`20` are from 12:10 to 12:33 UTC, commit 87f32ab. The files `19`, `21` and `22` were written
later that day on commit 9c0d65e, which changes only the lab script.

- `00-labrole.txt`: LabRole trusts API Gateway, which needs it to read the exam page from S3. A
  small API made for this check, and deleted right after it, read a file of the code bucket.
- `00-cleanup.txt`: 41 resources deleted, then twelve kinds of resources listed: none left.
- `01-deploy.txt`, `02-verify.txt`: the new system with new keys, 43 of 43 checks passed.
- `03-unit-tests.txt`, `03-mutation-test.txt`, `05-integration-tests.txt`: all unit tests, the 8
  deliberate errors, and 18 tests against the API on AWS.
- `07-seed-users.txt`, `09-load-200-warm.txt`, `u200-warm-*`, `12` to `14`: the load test with 200
  users, what CloudWatch counted in the same window, and what it cost.
- `04-crashed-function.txt`, `17-alarms.txt`: a function broken on purpose at 12:30:11 UTC, the
  alarm `lambda-errors` 97 s later, and the history of all alarms of the day.
- `18-queues.txt`: nothing left in the grading queue or in the dead-letter queue.
- `19-billing.txt`, `19-usage-of-2026-12-23.*`: Cost Explorer at 13:07 UTC with the complete bill
  of 23 December, and what CloudWatch counted on that day.
- `20-sample-exam.txt`: the exam with ten questions that `screenshots/01` and `02` show.
- `21-dashboard-off.txt`: deployed again with `DASHBOARD=off`: no dashboard, still 12 alarms.
- `22-final-cleanup.txt`: everything deleted. Nothing is left at 14:24:28 UTC.
- `23-one-paper-alone.txt`: the log lines of one paper that was handed in while nobody else
  handed in, copied from the CloudWatch logs of the two functions, so it has no header. The
  student saw the mark after 28 s (`docs/load-test-plan.md` section 7).
- `screenshots/`: two students with the same exam in different orders, a result, the dashboard
  with the load test, and the terminal after the final clean-up.

**`0 GSI` in the transcripts of `verify.sh` is wrong.** Its query left out `Table.`, so it printed
0 for every table on AWS until 28 December. The three indexes were there: the exam page reads
the list of open exams from one, and starting an exam and the CSV export in
`05-integration-tests.txt` read the other two. The script is corrected since commit f6f9715.
