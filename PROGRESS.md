# Progress

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059
**Last updated:** 2026-12-24
**Repository:** https://github.com/sunnycaption/serverless-online-exam

`VERIFIED` means it was run, and the output is in the file named beside it.
`COMPLETED` means written and tested offline, but not yet run on AWS.

## Where things stand

| Area | State | Where to check |
|---|---|---|
| Source code | VERIFIED | `python -m pytest tests/unit -q` |
| CloudFormation template | VERIFIED: 12 validator rules, 8 deliberate errors all caught | `python infra/validate_template.py`, `python infra/mutation_test.py` |
| Docker environment | VERIFIED in week 1 | `evidence/week1/docker-verification.txt` |
| Deployment on AWS | VERIFIED on 17, 23 and 24 December, account 471211072836, us-east-1 | `evidence/week2/04-verify.txt`, `evidence/week3/after/02-verify.txt` |
| Load tests with 200, 500 and 1,000 users | VERIFIED three times on 23 December | `evidence/week3/after/`, `after/run2/` and `load/`; `docs/load-test-plan.md` section 7 |
| Alarm, SNS topic, e-mail | VERIFIED on 23 and 24 December | `evidence/week3/after/17-alarms.txt` and `alarm-fix/`, `evidence/week3/screenshots/` |
| Cost of the load tests | VERIFIED; the bill for 23 December was still incomplete when it was read | `evidence/week3/after/14-measured-cost.txt`, `evidence/week3/after/19-billing.txt` |
| 429 instead of 500 when Lambda is full | VERIFIED: no client received a 500 in the last two load tests | `evidence/week3/after/04-burst.txt`, `13-analysis.txt` |
| All functions together within 10 instances | VERIFIED: at most 7 at once | `evidence/week3/after/15-lambda-peak-all-functions.txt` |
| New instances start faster | VERIFIED | `evidence/week3/after/16-start-up.txt` |
| Grading keeps up with 1,000 users | VERIFIED: 95% of the papers graded within 1 s at 1,000 users, within 3 s at the other levels | `evidence/week3/after/11-load-1000-warm.txt` |
| Clean-up, final report, demo video | NOT STARTED (week 4) | |

The bugs found while running on AWS are in section 2 of each weekly report.

## Bugs found and fixed in week 1

1. Email regex accepted `a@example..com` — tightened, test added.
2. Double submit returned `NO_ACTIVE_ATTEMPT` instead of `ALREADY_SUBMITTED`.
3. Scoring read `optionOrders` from an eventually consistent GSI — changed to a
   strongly consistent base-table read; the fakes now model GSI projections.
4. YAML anchors in the template — CloudFormation rejects aliases; expanded, and
   the validator now refuses them.
5. A code comment claimed more Lambda memory was "cheaper" for CPU-bound work —
   measurement showed cost is constant; corrected.
6. Fixed costs leaked into the per-attempt cost figure, inflating it 16× —
   fixed, with a reconciliation check added.
7. **`role: "admin"` was accepted from any caller at registration** — an
   unauthenticated attacker could have read every answer key. Now gated by an
   SSM-held code, failing closed, six tests.
8. **`deploy.sh` passed the JWT signing key as `--value` on the command line** —
   command-line arguments are readable through `/proc` and show up in `ps aux`
   for the life of the call, so on a shared lab machine the key was exposed to
   any other user. Both secrets now go through a 0600 temp file with
   `--cli-input-json`, unlinked immediately and on any early exit. A regression
   test asserts no call ever passes `--value`.
9. **`docker-compose.yml` relied on the image's `WORKDIR`** — `tests`,
   `package` and `validate` started in `/` and every relative path failed.
   `working_dir: /app` is now explicit on all four repo-mounting services.
10. **`verify.sh` printed the nonsense HTTP status `000000`** — `curl -w
    '%{http_code}'` already emits `000` on failure, and the `|| echo "000"`
    appended a second one. Also fixed a misaligned status column, which matters
    because this output is submitted as evidence.
11. **The offline base image placed binaries only under `/bin`** — on Ubuntu
    `/bin` is a symlink to `/usr/bin`, so a `#!/usr/bin/env` shebang failed with
    the opaque `cannot execute: required file not found`. Both paths are now
    populated.

## Do not do these

* Do not mark anything VERIFIED without a result to show for it.
* Do not commit `.env`, `load-tests/tokens.json`, a private e-mail address or any AWS
  credential.
* Do not add an IAM resource to the template; the lab will refuse it and the
  validator will reject it first.
* Do not add `LoggingLevel` to the API stage; it needs an account-level IAM role
  the lab does not permit, and the stack update will fail.
* Do not raise one function's reserved concurrency without lowering another's:
  the five values add up to the 10 instances the lab allows, and the validator
  rejects more.
* Do not delete the reports bucket without checking whether its CSV files are
  needed as evidence.
