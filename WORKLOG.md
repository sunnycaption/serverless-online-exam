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

1. **Hours are the student's own figures.** Weeks 1 and 2 are copied from the
   submitted weekly reports. A blank cell has not been filled in yet; it is never
   an estimate by the AI. The table of the AI session carries no hours.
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

### Hours, as in the submitted week 1 report

| Task | Hours |
|---|---|
| Study the AWS services; design the architecture, data model and API | 2.0 |
| Source code of the five Lambda functions and the test suite | 2.0 |
| CloudFormation template, deployment and check scripts | 1.5 |
| Docker setup, running the tests, reviewing the results | 1.5 |
| Architecture diagram, technical documents, weekly report | 1.0 |
| **Week 1 total** | **8.0** |

---

## Week 2 — implement core features on AWS and test each component

Hours as in the submitted week 2 report. AI-assisted; who did what is in
`docs/ai-assistance.md` section 3.

| Date | Task | Hours | Status | Evidence |
|---|---|---|---|---|
| 2026-12-17 | Review the week 1 feedback; try GET and POST integrations on the lab | 1.0 | VERIFIED | `evidence/week2/get-experiment/` |
| 2026-12-17 | Validator rule 12, mutation runner and tests | 2.0 | VERIFIED | `evidence/week2/02-mutation-test.txt` |
| 2026-12-17 | Week 2 runner; deploy and test on the Learner Lab | 3.0 | VERIFIED | `evidence/week2/03-deploy.txt` to `06-component-state.txt` |
| 2026-12-17 | Load test with 200 users, fixes to the load tools, CloudWatch data | 2.5 | VERIFIED | `evidence/week2/load-u200/` |
| 2026-12-17 | Evidence and weekly report | 2.5 | COMPLETED | `docs/bao-cao-tuan-2.md` |
| | **Week 2 total** | **11.0** | | |

## Week 3 — integration, security, monitoring, automation

| Date | Task | Hours | Status | Evidence |
|---|---|---|---|---|
| 2026-12-23 | Route limits, 429 test rewritten to send in parallel | | VERIFIED | commits `4088c13`, `566e0d3` |
| 2026-12-23 | Deploy; fix the disabled grading trigger and the checks `verify.sh` did not count | | VERIFIED | commit `68072de`, `evidence/week3/02-verify.txt` |
| 2026-12-23 | Load tests with 200, 500 and 1,000 users, CloudWatch data | | VERIFIED | `evidence/week3/load/` |
| 2026-12-23 | SNS e-mail, test alarm, measured cost, Cost Explorer | | VERIFIED | commits `c61b632`, `f2ca87d` |
| 2026-12-23 | Check the raw data again; design of the fix | | VERIFIED | commit `51191d1` |
| 2026-12-23 | 429 when Lambda is full, 10 instances in total, faster start | | VERIFIED | commits `b52f6b7`, `71250d9`, `29e6658`, `afba5e6` |
| 2026-12-23 | Correct the load tools and the capacity model | | VERIFIED | commits `2ae824b`, `65ec12f`, `4196c9c` |
| 2026-12-23 | Second set of load tests: grading too slow at 1,000 users | | VERIFIED | `evidence/week3/after/run2/` |
| 2026-12-23 | Faster grading, higher route limits; third set of load tests | | VERIFIED | commits `dac74a6`, `d7ffc9c`, `evidence/week3/after/` |
| 2026-12-24 | An alarm had missed a crash: longer window, tested again | | VERIFIED | commit `6b8f403`, `evidence/week3/after/alarm-fix/` |
| 2026-12-24 | Weekly report | | COMPLETED | `docs/bao-cao-tuan-3.md` |
| | **Week 3 total** | | | |

## Week 4 — overall testing, cost optimisation, cleanup, report, demo

| Date | Task | Description | Hours | Status | Evidence |
|---|---|---|---|---|---|
| | | | | | |
| | **Week 4 total** | | | | |

Planned: overall test, delete the resources, final report, demo video (10 minutes
maximum).

---

## Hours summary

| Week | Hours | Minimum required |
|---|---|---|
| 1 | 8 | 8 |
| 2 | 11 | 8 |
| 3 | | 8 |
| 4 | | 8 |
| **Total** | | **32** |
