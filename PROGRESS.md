# Progress

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059
**Last updated:** 2026-12-28
**Repository:** https://github.com/sunnycaption/serverless-online-exam

`VERIFIED` means it was run, and the output is in the file named beside it.

## Where things stand

| Area | State | Where to check |
|---|---|---|
| Source code | VERIFIED | `python -m pytest tests/unit -q` |
| CloudFormation template | VERIFIED: 13 validator rules, 8 deliberate errors all caught | `python infra/validate_template.py`, `python infra/mutation_test.py` |
| Docker environment | VERIFIED in week 1 | `evidence/week1/docker-verification.txt` |
| Deployment on AWS | VERIFIED on 17, 23, 24 and 28 December, account 471211072836, us-east-1 | `evidence/week2/04-verify.txt`, `evidence/week3/after/02-verify.txt`, `evidence/week4/02-verify.txt` |
| Load tests with 200, 500 and 1,000 users | VERIFIED three times on 23 December, with 200 users again on 28 December | `evidence/week3/after/`, `after/run2/` and `load/`, `evidence/week4/`; `docs/load-test-plan.md` section 7 |
| Alarm, SNS topic, e-mail | VERIFIED on 23, 24 and 28 December | `evidence/week3/after/17-alarms.txt` and `alarm-fix/`, `evidence/week4/17-alarms.txt` |
| Cost of the load tests | VERIFIED against the complete bill of 23 December | `evidence/week3/after/14-measured-cost.txt`, `evidence/week4/19-billing.txt`, `docs/cost-estimation.md` section 8 |
| 429 instead of 500 when Lambda is full | VERIFIED: no client received a 500 in the last three load tests | `evidence/week3/after/04-burst.txt`, `13-analysis.txt`, `evidence/week4/13-analysis.txt` |
| All functions together within 10 instances | VERIFIED: at most 7 at once | `evidence/week3/after/15-lambda-peak-all-functions.txt` |
| New instances start faster | VERIFIED | `evidence/week3/after/16-start-up.txt` |
| Grading keeps up with 1,000 users | VERIFIED: 95% of the papers graded within 1 s at 1,000 users, within 3 s at the other levels; one that arrived alone took 28 s | `evidence/week3/after/11-load-1000-warm.txt`, `evidence/week4/23-one-paper-alone.txt` |
| Exam page at `/app` | VERIFIED on 28 December; 25 tests in Chrome against the real handlers, with AWS in memory | `evidence/week4/screenshots/`, `tests/browser/` |
| `cleanup.sh --all`, which leaves nothing behind | VERIFIED twice on 28 December | `evidence/week4/00-cleanup.txt`, `evidence/week4/22-final-cleanup.txt` |
| Deleting the system and building it again on AWS | VERIFIED on 28 December | `evidence/week4/00-cleanup.txt`, `01-deploy.txt`, `02-verify.txt` |
| Running on AWS now | nothing, since 14:24 UTC on 28 December | `evidence/week4/screenshots/04-final-cleanup.png` |
| Final report, demo video | handed in separately | |

The bugs found while running on AWS are in section 2 of each weekly report, handed in separately.

## Bugs found and fixed in week 4

Building the page showed four faults in the API (commits `b1faec9` and `4386387`), reading
the code once more before the lab run showed two others (`f81351d` and `57d0b37`), and
reading the transcripts after it one in a check (`f6f9715`).

1. **An attempt that ran out did not count.** With one attempt allowed, a student could
   open the paper, let the time pass and open the next one, as often as they liked. Now
   every started attempt counts, except one that could not be graded.
2. **A paper could be stored and never graded.** When the answers were saved but SQS
   refused the message, every further submit was answered with `ALREADY_SUBMITTED` and
   nothing else happened. Now such a submit puts the paper into the queue again.
3. **The review counted the options in the order of the author**, not in the order the
   student had seen, so `chosenIndex` pointed at the wrong text. Now it has the texts and
   the student's own order.
4. **A forgotten tab could hand in the wrong attempt.** The server took the newest attempt
   whatever the answers belonged to. Now a submit can name its paper.
5. **Two starts at the same moment gave two papers.** Neither request saw the other's
   attempt, because the index follows the table with a short delay. A student with one
   attempt could hand in one paper, read the right answers and hand in the other. Now both
   requests get the same paper.
6. **A running paper could change.** After a question was added to an open exam, or the
   signing key was replaced, a student who opened the exam again saw another order than the
   one the grader went by. Now every paper follows the order stored at the start.
7. **`verify.sh` printed `0 GSI` for every table.** The three indexes existed and were in
   use, but the query left out `Table.`, so on AWS it found nothing to count. The stand-in
   for the AWS CLI answered with the right number all the same, which is why no test failed.
   Now the stand-in is as strict as AWS and a test asks for the numbers.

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
