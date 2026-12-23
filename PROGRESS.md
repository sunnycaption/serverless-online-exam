# Progress

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059
**Last updated:** 2026-12-23
**Repository:** https://github.com/sunnycaption/serverless-online-exam

`VERIFIED` means it was run, and the output is in the file named beside it.
`COMPLETED` means written and tested offline, but not yet run on AWS.

## Where things stand

| Area | State | Where to check |
|---|---|---|
| Source code | VERIFIED | `python -m pytest tests/unit -q` |
| CloudFormation template | VERIFIED: 12 validator rules, 8 deliberate errors all caught | `python infra/validate_template.py`, `python infra/mutation_test.py` |
| Docker environment | VERIFIED in week 1 | `evidence/week1/docker-verification.txt` |
| Deployment on AWS | VERIFIED on 17 and 23 December, account 471211072836, us-east-1 | `evidence/week2/04-verify.txt`, `evidence/week3/02-verify.txt` |
| Load tests with 200, 500 and 1,000 users | VERIFIED on 23 December | `evidence/week3/load/`, `docs/load-test-plan.md` section 7 |
| Alarm, SNS topic, e-mail | VERIFIED on 23 December | `evidence/week3/10-alarm-history.txt`, `evidence/week3/screenshots/` |
| Cost of the load tests | VERIFIED; the bill for 23 December was still incomplete when it was read | `evidence/week3/09-measured-cost.txt`, `evidence/week3/12-billing.txt` |
| 429 instead of 500 when Lambda is full | COMPLETED | commit `b52f6b7` |
| All functions together within 10 instances | COMPLETED | commit `71250d9` |
| New instances start faster | COMPLETED | commit `29e6658` |
| Clean-up, final report, demo video | NOT STARTED (week 4) | |

The three `COMPLETED` rows came out of the measurements of 23 December. The next
lab run, `scripts/run-week3.sh`, tests them; what the model expects from that run
is already in `evidence/week3/after/model-prediction.json`.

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
* Do not commit `.env`, `load-tests/tokens.json`, an e-mail address or any AWS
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
