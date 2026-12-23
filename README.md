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

**Status:** week 3 of 4. The platform runs on AWS and was load-tested with 200, 500
and 1,000 simulated users on 2026-12-23. [`PROGRESS.md`](PROGRESS.md) lists what has
been run, where the output is, and what is still open.

---

## Table of contents

| Document | What is in it |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | Diagram, request flows, design decisions and the alternatives rejected, failure modes |
| [`docs/api-design.md`](docs/api-design.md) | All 12 endpoints with examples, conventions, throttling |
| [`docs/security.md`](docs/security.md) | 15 JWT attacks and their controls, passwords, validation, anti-cheating, residual risks |
| [`docs/dynamodb-design.md`](docs/dynamodb-design.md) | Access patterns, why four tables, index projections |
| [`docs/load-test-plan.md`](docs/load-test-plan.md) | Capacity model, procedure, measured results |
| [`docs/cost-estimation.md`](docs/cost-estimation.md) | Unit prices, cost at 200 to 1,000,000 students, cost of the load tests, actual bill |
| [`docs/deployment-guide.md`](docs/deployment-guide.md) | How to deploy, demonstrate, troubleshoot and clean up |
| [`docs/environment-setup.md`](docs/environment-setup.md) | Tool installation, Learner Lab credentials |
| [`docs/docker-guide.md`](docs/docker-guide.md) | Container usage, and why not LocalStack |
| [`docs/ai-assistance.md`](docs/ai-assistance.md) | AI assistance declaration and oral-exam preparation |
| `docs/bao-cao-tuan-1.md`, `-2.md`, `-3.md` | Weekly reports (Vietnamese) |
| [`evidence/README.md`](evidence/README.md) | Which file proves what, and how to re-check the numbers |
| [`WORKLOG.md`](WORKLOG.md) | Weekly worklog with hours |
| [`PROGRESS.md`](PROGRESS.md) | Current state, per item |

## Architecture at a glance

```
Browser / Locust
       |  HTTPS
       v
API Gateway REST  -- stage limit 100 req/s; start, submit, results 20 req/s each
       |              Lambda full -> 429 SERVER_BUSY, Retry-After: 2
       |
       +-- auth         1769 MB, 1 instance   -> users
       +-- exams         256 MB, 1 instance   -> exams, questions
       +-- submissions  1024 MB, 5 instances  -> submissions  --SendMessage--> SQS
       +-- reports       512 MB, 1 instance   -> S3 (private, AES256)
                                                       |
                                       SQS grading queue (visibility 180s)
                                                       |  batch 10
                                                       v
                                              grading worker  256 MB, 2 instances
                                                       |
                                       maxReceiveCount 3 -> dead-letter queue
                                                       |
                                 CloudWatch: 12 alarms, dashboard -> SNS -> email
```

## Technology

| Layer | Choice | Note |
|---|---|---|
| API | API Gateway **REST** | REST, not HTTP API, which cannot turn its own 500 into a 429 |
| Compute | Lambda, Python 3.12 | **no layers, no VPC**; the five functions share the 10 instances the lab allows |
| Data | DynamoDB on-demand, 4 tables, 3 GSIs | SSE, TTL on submissions |
| Queue | SQS + dead-letter queue | `maxReceiveCount: 3`, partial batch failure |
| Storage | S3 | private, AES256, TLS-only policy, 30-day lifecycle |
| Monitoring | CloudWatch + SNS | 12 alarms, 1 dashboard |
| IaC | **plain CloudFormation** | no SAM CLI needed; creates no IAM resources |
| Auth | self-implemented JWT HS256 | no Cognito; stdlib `hmac` only |
| Tests | pytest | 324 tests run offline, 14 against a live stack |
| Load | Locust | plus a capacity model checked against every measured run |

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
scripts/        set-aws-creds.{sh,ps1}, check-env.sh, run-week2.sh, run-week3.sh,
                cost_model.py, measured_cost.py, build-word-report.py
tests/          unit/ (offline), integration/ (live API), fakes.py,
                harness/ (mock AWS CLI)
load-tests/     locustfile.py, seed_users.py, concurrency_model.py,
                analyze_results.py, fetch_cloudwatch.py
docs/           architecture, api-design, security, dynamodb-design,
                cost-estimation, deployment-guide, environment-setup,
                docker-guide, load-test-plan, ai-assistance,
                bao-cao-tuan-1 to 3 (Vietnamese weekly reports)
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
python3 -m pytest tests/unit -q         # offline tests
python3 infra/validate_template.py      # 12 rules over the template
python3 infra/mutation_test.py          # 8 deliberate errors, all must be caught
bash infra/package.sh                   # build the five Lambda zips
python3 load-tests/concurrency_model.py --compare         # model against the measured runs
python3 load-tests/analyze_results.py evidence/week3/load # results from the raw files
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

| Requirement | Where it is met | Evidence |
|---|---|---|
| API Gateway, Lambda, DynamoDB, SQS, S3, CloudWatch | `infra/template-week1.yaml` | deployed: `evidence/week3/01-deploy.txt`, 39 of 39 checks in `evidence/week3/02-verify.txt` |
| Self-implemented JWT, no Cognito | `src/common/jwt_auth.py` | 53 tests, also checked against PyJWT |
| At most 10 concurrent Lambda instances | reserved concurrency of the five functions adds up to 10; the validator rejects more | tested offline; not yet measured on AWS |
| Question bank | `questions` table, `POST /exams/{id}/questions` | `evidence/week3/03-integration-tests.txt` |
| SQS grading | `src/grading/handler.py`, dead-letter queue, idempotent, partial batch failure | 8,343 papers in three load tests, none in the dead-letter queue: `evidence/week3/07-cloudwatch-per-run.txt` |
| CSV score report on S3 | `src/reports/handler.py` | `evidence/week3/03-integration-tests.txt` |
| Load test beyond 200 users, measure throttling | `load-tests/` | `evidence/week3/load/`, `docs/load-test-plan.md` section 7 |
| CloudWatch alarms on throttles and errors with SNS | 12 alarms in the template | `evidence/week3/10-alarm-history.txt`, e-mail in `evidence/week3/screenshots/` |
| Hardened JWT and input validation on every endpoint | `docs/security.md` | `evidence/week3/03-integration-tests.txt` |
| Cost of the load test and at larger scale | `scripts/measured_cost.py`, `docs/cost-estimation.md` | `evidence/week3/09-measured-cost.txt`, `evidence/week3/12-billing.txt` |
| Docker environment | `Dockerfile`, `docker-compose.yml` | `evidence/week1/docker-verification.txt` |
| us-east-1 / us-west-2 only | `deploy.sh` refuses any other region | `evidence/week3/01-deploy.txt` |
| LabRole, no IAM users or roles | validator rejects any IAM resource | `python3 infra/validate_template.py` |
| `Project` / `Owner` tags | validator requires both on every taggable resource | `python3 infra/validate_template.py` |
| Weekly worklog with hours | `WORKLOG.md` | week 3 hours still to be filled in by the student |
| Architecture diagram | `docs/diagrams/architecture.{svg,png,pdf}` | |
| Declare AI-assisted parts | `docs/ai-assistance.md` | |

## Main findings

* **Every HTTP 500 under load was a request Lambda refused, not an error in the
  code.** In all measured runs the number of 500s equals Lambda's `Throttles`, and
  Lambda's own `Errors` is 0. API Gateway hides the refusal behind a 500; the
  template now turns it into `429 SERVER_BUSY`.
* **Most refusals come from people arriving at the same moment, not from cold
  starts.** Twenty students starting at once do not fit into ten instances, however
  fast those are.
* **With 10 instances, 500 simulated users ran without an error once the first
  minute was over; with 1,000 about 1% of the requests were refused.** Numbers and
  corrections of the earlier predictions: `docs/load-test-plan.md` sections 3 and 7.
* **Watching the system costs more than using it.** From 17 to 23 December
  CloudWatch made up $0.83 of the $0.98 that Cost Explorer showed. One graded paper
  costs $0.000026.
* **More Lambda memory is free for CPU-bound work.** A login took 388 ms with 512 MB,
  nearly all of it PBKDF2. The GB-seconds stay the same as memory rises, so with
  1,769 MB it should take about 112 ms at the same price.

The changes that follow from the measurements of 23 December (429 when Lambda is
full, 10 instances in total, faster start) are tested offline and not yet measured on
AWS. No figure in this repository is presented as measured unless it was measured.
