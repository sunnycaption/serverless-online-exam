# Serverless Online Multiple-Choice Exam Platform

```
Student:    Lê Thị Thanh Thúy
Student ID: 24110059
Group:      Capstone
Role:       Team Leader
```

An online multiple-choice exam platform built entirely on AWS serverless
services. Students sit an exam whose questions and options are shuffled
server-side per attempt, submit once, and are graded asynchronously through a
queue. Staff export cohort results as CSV from S3.

**Repository:** https://github.com/sunnycaption/serverless-online-exam

**Status:** Week 1 foundation. Code, infrastructure, tests and documentation are
complete and verified offline; the Docker environment and both deployment
scripts have been executed and verified too. AWS deployment is pending and must
be performed on the student's AWS Academy Learner Lab account — see
[`PROGRESS.md`](PROGRESS.md) for exactly what is done, what is not, and why.

---

## Table of contents

| Document | What is in it |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | Diagram, request flows, design decisions and the alternatives rejected, failure modes |
| [`docs/api-design.md`](docs/api-design.md) | All 12 endpoints with examples, conventions, throttling |
| [`docs/security.md`](docs/security.md) | 15 JWT attacks and their controls, passwords, validation, anti-cheating, residual risks |
| [`docs/dynamodb-design.md`](docs/dynamodb-design.md) | Access patterns, why four tables, index projections |
| [`docs/load-test-plan.md`](docs/load-test-plan.md) | Capacity analysis, Erlang-B, procedure, results template |
| [`docs/cost-estimation.md`](docs/cost-estimation.md) | Verified unit prices, cost at 200 to 10,000 students, load-test cost |
| [`docs/deployment-guide.md`](docs/deployment-guide.md) | How to deploy, demonstrate, troubleshoot and clean up |
| [`docs/environment-setup.md`](docs/environment-setup.md) | Tool installation, Learner Lab credentials |
| [`docs/docker-guide.md`](docs/docker-guide.md) | Container usage, and why not LocalStack |
| [`docs/ai-assistance.md`](docs/ai-assistance.md) | AI assistance declaration and oral-exam preparation |
| [`docs/week1-report.md`](docs/week1-report.md) | Week 1 report |
| [`WORKLOG.md`](WORKLOG.md) | Weekly worklog with hours |
| [`PROGRESS.md`](PROGRESS.md) | Current state, per item |
| [`SESSION_HANDOFF.md`](SESSION_HANDOFF.md) | How to resume work |

## Architecture at a glance

```
Browser / Locust
       |  HTTPS
       v
API Gateway REST  -- stage throttle 100 rps, burst 200
       |
       +-- auth          512 MB, reserved 5   -> users
       +-- exams         256 MB, reserved 5   -> exams, questions
       +-- submissions   256 MB, reserved 10  -> submissions  --SendMessage--> SQS
       +-- reports       512 MB, reserved 2   -> S3 (private, AES256)
                                                       |
                                       SQS grading queue (visibility 180s)
                                                       |  batch 10
                                                       v
                                              grading worker  256 MB, reserved 5
                                                       |
                                       maxReceiveCount 3 -> dead-letter queue
                                                       |
                                 CloudWatch: 12 alarms, dashboard -> SNS -> email
```

## Technology

| Layer | Choice | Note |
|---|---|---|
| API | API Gateway **REST** | REST, not HTTP API, because stage throttling is required |
| Compute | Lambda, Python 3.12 | **no layers, no VPC**, reserved concurrency on every function |
| Data | DynamoDB on-demand, 4 tables, 3 GSIs | SSE, TTL on submissions |
| Queue | SQS + dead-letter queue | `maxReceiveCount: 3`, partial batch failure |
| Storage | S3 | private, AES256, TLS-only policy, 30-day lifecycle |
| Monitoring | CloudWatch + SNS | 12 alarms, 1 dashboard |
| IaC | **plain CloudFormation** | no SAM CLI needed; creates no IAM resources |
| Auth | self-implemented JWT HS256 | no Cognito; stdlib `hmac` only |
| Tests | pytest | 289 offline, 14 against a live stack |
| Load | Locust | plus an Erlang-B capacity model |

**Zero runtime dependencies.** The functions import only the Python standard
library plus the boto3 the Lambda runtime already provides, so each deployment
package is about 21 KB and needs no `pip install`, no layer and no container.
That is what makes deployment inside a short Learner Lab session reliable.

## Repository layout

```
src/            Lambda source. common/ is bundled into every function's zip.
  common/       jwt_auth, passwords, validation, shuffle, router, aws, config
  auth/         POST /auth/register, /auth/login
  exams/        exam catalogue and question bank
  submissions/  start, submit, results  <- the load-tested path
  grading/      SQS worker
  reports/      CSV export to S3
infra/          template-week1.yaml, deploy.sh, verify.sh, cleanup.sh,
                package.sh, validate_template.py
scripts/        set-aws-creds.{sh,ps1}, check-env.sh, cost_model.py
tests/          unit/ (289 tests), integration/ (live API), fakes.py,
                harness/ (mock AWS CLI)
load-tests/     locustfile.py, seed_users.py, concurrency_model.py,
                analyze_results.py, fetch_cloudwatch.py
docs/           architecture, api-design, security, dynamodb-design,
                cost-estimation, deployment-guide, environment-setup,
                docker-guide, load-test-plan, week1-report, ai-assistance,
                bao-cao-tuan-1 (Vietnamese weekly report)
docs/diagrams/  architecture diagram in SVG, PNG and PDF
evidence/       screenshots and transcripts (see evidence/README.md)
```

## Quick start

```bash
# 1. Check the environment
bash scripts/check-env.sh

# 2. Install development dependencies (none are deployed to Lambda)
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

# 3. Run everything that works without AWS
python3 -m pytest tests/unit -q         # 289 tests, about 4 seconds
python3 infra/validate_template.py      # 11 rule classes over the template
bash infra/package.sh                   # build the five Lambda zips
python3 load-tests/concurrency_model.py # capacity prediction
python3 scripts/cost_model.py           # cost model

# 4. Deploy (needs Learner Lab credentials)
source scripts/set-aws-creds.sh
export AWS_REGION=us-east-1 OWNER_TAG=24110059
bash infra/deploy.sh
bash infra/verify.sh

# 5. Clean up at the end of the session
bash infra/cleanup.sh
```

With Docker instead:

```bash
docker compose build
docker compose run --rm tests
docker compose run --rm validate
```

## Assignment requirements

| Requirement | Where it is met | State |
|---|---|---|
| API Gateway, Lambda, DynamoDB, SQS, S3, CloudWatch | `infra/template-week1.yaml` | code complete, not deployed |
| Self-implemented JWT, no Cognito | `src/common/jwt_auth.py`, 53 tests | verified offline |
| Respect the 10 concurrent Lambda limit | `ReservedConcurrentExecutions` on all five, enforced by `MaxValue: 10` | verified in the template |
| Question bank | `questions` table, `POST /exams/{id}/questions` | verified offline |
| SQS grading | `src/grading/handler.py`, DLQ, idempotent, partial batch failure | verified offline |
| CSV score report on S3 | `src/reports/handler.py` | verified offline |
| Load test beyond 200 users, measure throttling | `load-tests/` | predicted; **measurement pending** |
| Docker environment | `Dockerfile`, `docker-compose.yml` | **verified: 289 tests pass in a container** |
| Deployment scripts | `infra/deploy.sh`, `infra/verify.sh` | **verified against a mock AWS CLI**, 9 regression tests |
| CloudWatch alarms on throttles and errors with SNS | 12 alarms in the template | code complete, not deployed |
| Hardened JWT and input validation on every endpoint | `docs/security.md` | verified offline |
| Cost of the load test and at larger scale | `docs/cost-estimation.md`, `scripts/cost_model.py` | estimated; **actual pending** |
| us-east-1 / us-west-2 only | `deploy.sh` refuses any other region | verified |
| LabRole, no IAM users or roles | validator rejects any IAM resource | verified |
| `Project` / `Owner` tags | validator requires both on every taggable resource | verified |
| Weekly worklog with hours | `WORKLOG.md` | **hours to be filled in by the student** |
| Source code on Git | https://github.com/sunnycaption/serverless-online-exam | pushed, 16 commits |
| Architecture diagram | `docs/diagrams/architecture.{svg,png,pdf}` | exported |
| Declare AI-assisted parts | `docs/ai-assistance.md` | complete |

## Headline findings so far

* **Maximum sustainable concurrency is 300 to 400 students**, not the ~680 a
  naive Little's law calculation suggests. Reserved concurrency rejects rather
  than queues, so the right model is Erlang-B, and throttling begins at about
  45% average utilisation. Two independent methods agree.
* **Monitoring is 93% of the bill.** Serving 1,000 exams costs 4.3 cents of
  compute, storage and requests; twelve CloudWatch alarms cost .20. The
  conclusion is not to delete alarms but that cost optimisation for this
  workload belongs on fixed overhead, not the request path.
* **More Lambda memory is free for CPU-bound work.** Measured: PBKDF2 at 210,000
  iterations is ~32 ms on a full core, and GB-seconds stays constant as memory
  rises, so 512 MB buys 4× lower login latency at the same compute cost.
* **Eleven bugs were found by running things, not by writing them.** Four of
  them — a leaked signing key on a command line, a compose file that broke
  outside one specific image, and two wrong values in evidence output — only
  appeared once the Docker daemon and the deployment scripts were actually
  executed. `PROGRESS.md` lists all eleven.

## Honest status

Written and verified offline; **not yet run on AWS**. No figure in this
repository is presented as measured unless it was measured. Sections awaiting
real data are blank, not filled with plausible numbers. See `PROGRESS.md`.
