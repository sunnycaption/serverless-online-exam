# Worklog

```
Student:    Lê Thị Thanh Thúy
Student ID: 24110059
Group:      Capstone
Role:       Team Leader
Project:    Serverless Online Multiple-Choice Exam Platform
```

The assignment requires a weekly worklog recording each student's role and hours.

**Two rules observed in this file:**

1. **Hours are not invented.** Rows below marked *AI-assisted* record work done
   in an AI session on 2026-12-09 and carry no student hours. Rows for your own
   work have blank hours for you to fill in with real figures as you go.
2. **AI-assisted work is labelled**, as the assignment requires. The full
   declaration is in `docs/ai-assistance.md`.

---

## Week 1

### AI-assisted work (2026-12-09)

Code, infrastructure and documentation drafted and verified offline. No AWS
resources were created; the session had no AWS access. See
`docs/ai-assistance.md` for the full scope and for the list of bugs found.

| Date | Task | Description | Status | Evidence |
|---|---|---|---|---|
| 2026-12-09 | Environment audit | OS, toolchain, Docker daemon, GitHub and AWS access checked in the sandbox | VERIFIED | `scripts/check-env.sh` output |
| 2026-12-09 | Project structure | Repository tree, `.gitignore`, requirements, local git init | VERIFIED | repository |
| 2026-12-09 | JWT implementation | HS256 from stdlib `hmac`; 15 attack classes addressed | VERIFIED | 53 tests, cross-validated against PyJWT |
| 2026-12-09 | Password hashing | PBKDF2-HMAC-SHA256 at 210,000 iterations, bcrypt optional | VERIFIED | 13 tests; cost measured at ~32 ms per full core |
| 2026-12-09 | Input validation | Strict schema on every endpoint, unknown fields rejected | VERIFIED | 84 tests |
| 2026-12-09 | Anti-cheating | HMAC-seeded Fisher-Yates, unbiased, stable per attempt | VERIFIED | 16 tests incl. chi-square over 6,000 shuffles |
| 2026-12-09 | Exam and submission handlers | start, submit, results; reload-safe, single-submit | VERIFIED | 29 flow tests |
| 2026-12-09 | Grading worker | SQS consumer, idempotent, partial batch failure, DLQ | VERIFIED | 21 tests |
| 2026-12-09 | CSV export | S3 PutObject with SSE, presigned URL, sparse GSI query | VERIFIED | 3 tests |
| 2026-12-09 | Test fakes | In-memory DynamoDB/SQS/S3/SNS honouring real expressions and GSI projections | VERIFIED | 289 tests run offline |
| 2026-12-09 | CloudFormation template | 41 resources; no IAM, no VPC, no layers | VERIFIED | `infra/validate_template.py` passes |
| 2026-12-09 | Template validator | 11 rule classes; mutation-tested with 6 defects | VERIFIED | all 6 detected |
| 2026-12-09 | Deploy / verify / cleanup scripts | Build, upload by content hash, deploy, redeploy stage, 40+ checks | COMPLETED | `bash -n` clean; not run against AWS |
| 2026-12-09 | Lambda packaging | Five zips, 20.5–22.9 KB, no dependencies | VERIFIED | 16 tests importing each zip as Lambda would |
| 2026-12-09 | Docker environment | Dockerfile, compose with 6 services, `.dockerignore` | COMPLETED | `docker compose config` valid; daemon unavailable |
| 2026-12-09 | Load-test tooling | locustfile, seeding, CSV analyser, CloudWatch fetcher | COMPLETED | syntax verified; analyser tested on synthetic CSV |
| 2026-12-09 | Capacity analysis | Erlang-B plus discrete-event simulation | VERIFIED | both executed and in agreement |
| 2026-12-09 | Cost model | Verified unit prices, per-attempt inventory from code | VERIFIED | executed; self-check for linearity |
| 2026-12-09 | Documentation | 12 documents plus README, PROGRESS, SESSION_HANDOFF | COMPLETED | `docs/` |
| 2026-12-09 | Security review | Found and fixed self-assignable admin role | VERIFIED | 6 new tests |
| 2026-12-09 | Docker daemon brought up | Started dockerd; registry blocked, so assembled a base image with `docker import` | VERIFIED | `evidence/week1/docker-verification.txt` |
| 2026-12-09 | Docker compose exercised | All three default services run; found and fixed a missing `working_dir` | VERIFIED | same file; 289 tests pass in a container |
| 2026-12-09 | Mock AWS CLI harness | `deploy.sh` and `verify.sh` run end to end, 23 calls audited | VERIFIED | `evidence/week1/deploy-dryrun-mock-aws.txt` |
| 2026-12-09 | Deployment script audit | Found the signing key being passed on a command line; fixed | VERIFIED | 9 regression tests |
| 2026-12-09 | AWS reachability proven | Every endpoint returns `CONNECT tunnel failed, 403`; recorded rather than assumed | VERIFIED | `PROGRESS.md` section 2 |
| 2026-12-09 | Architecture diagram | Drawn and exported to SVG, PNG and PDF | VERIFIED | `docs/diagrams/architecture.png` |
| 2026-12-09 | Weekly report (Vietnamese) | Written with the verification transcripts as an appendix | COMPLETED | `docs/bao-cao-tuan-1.md` |
| 2026-12-09 | Pushed to GitHub | 16 commits; removed the Claude co-author trailer and fixed a placeholder author email | VERIFIED | https://github.com/sunnycaption/serverless-online-exam |
| 2026-12-09 | Documentation audit | Corrected stale counts and claims across 8 files | VERIFIED | `scripts/check-docs-consistency.py` |

### My own work

Fill this in with real dates and real hours as you do the work. Keep the task
names so the two tables line up.

| Date | Task | Description | Hours | Status | Evidence |
|---|---|---|---|---|---|
| | Install tools | Docker Desktop, AWS CLI v2, Python, venv | | | `evidence/week1/environment-audit.txt` |
| | Build the Docker image properly | `docker compose build` (verifies the apt and pip layers, which the sandbox could not) | | | `docker compose run --rm tests` |
| | Review the code | Read and understand JWT, shuffle, grading idempotency, the template | | | notes |
| | ~~Push to GitHub~~ | Done in the AI session | — | DONE | https://github.com/sunnycaption/serverless-online-exam |
| | Deploy Week 1 | `infra/deploy.sh` on the Learner Lab | | | `evidence/week1/deploy-output.txt` |
| | Verify the deployment | `infra/verify.sh`, record every FAIL | | | `evidence/week1/verify-output.txt` |
| | Confirm SNS | Click the confirmation link, check the status | | | `evidence/week1/sns-topic.png` |
| | Seed an exam | Admin account, exam, questions, publish | | | `evidence/week1/api-smoke.txt` |
| | Integration tests | `pytest tests/integration -v` | | | `evidence/week1/integration-tests.txt` |
| | Capture evidence | Screenshots per `evidence/README.md` | | | `evidence/week1/` |
| | ~~Architecture diagram~~ | Done in the AI session | — | DONE | `docs/diagrams/architecture.png` |
| | Write the Week 1 report | Fill in `docs/week1-report.md` | | | that file |
| | Clean up | `infra/cleanup.sh`, record the cost | | | `evidence/week1/cleanup-output.txt` |
| | **Week 1 total** | | | | |

Target: at least 8 hours. `docs/week1-report.md` has an estimate of 10 to 13.

---

## Week 2 — implement core features on AWS and test each component

| Date | Task | Description | Hours | Status | Evidence |
|---|---|---|---|---|---|
| | | | | | |
| | **Week 2 total** | | | | |

Planned: deploy and exercise each component individually; seed load-test users;
first load-test run at 200 users; begin filling in
`docs/load-test-plan.md` section 7.

## Week 3 — integration, security, monitoring, automation

| Date | Task | Description | Hours | Status | Evidence |
|---|---|---|---|---|---|
| | | | | | |
| | **Week 3 total** | | | | |

Planned: full load-test sweep at 200/500/1,000; capture throttling and the alarm
firing with the SNS email; verify every security control against the live API;
add CORS if a browser demo is wanted.

## Week 4 — overall testing, cost optimisation, cleanup, report, demo

| Date | Task | Description | Hours | Status | Evidence |
|---|---|---|---|---|---|
| | | | | | |
| | **Week 4 total** | | | | |

Planned: refine the capacity model with measured durations; record actual cost;
delete resources; final report; demo video (10 minutes maximum).

---

## Hours summary

| Week | Hours | Minimum required |
|---|---|---|
| 1 | | 8 |
| 2 | | 8 |
| 3 | | 8 |
| 4 | | 8 |
| **Total** | | **32** |
