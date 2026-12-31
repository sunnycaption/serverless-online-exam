# Serverless Online Multiple-Choice Exam Platform

```
Student:    Lê Thị Thanh Thúy
Student ID: 24110059
Group:      Capstone
Role:       Team Leader
```

An online multiple-choice exam platform built entirely on AWS serverless
services. Students sit an exam in the browser, with questions and options shuffled
server-side per attempt, submit once, and are graded asynchronously through a
queue. Staff export cohort results as CSV from S3.

**Repository:** https://github.com/sunnycaption/serverless-online-exam

**Status:** week 4 of 4. The platform was load-tested on AWS with 200, 500 and 1,000
simulated users on 2026-12-23. On 2026-12-28 it was deleted, built again from nothing,
tested together with the new exam page, and deleted for good, so nothing of it runs on
AWS any more. [`PROGRESS.md`](PROGRESS.md) lists what has been run and where the output
is, [`docs/deployment-guide.md`](docs/deployment-guide.md) how to build it again.

---

## Table of contents

| Document | What is in it |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | Diagram, request flows, design decisions and the alternatives rejected, failure modes |
| [`docs/api-design.md`](docs/api-design.md) | The 12 endpoints and the exam page, with examples, conventions, throttling |
| [`docs/security.md`](docs/security.md) | 15 JWT attacks and their controls, passwords, validation, anti-cheating, the page, residual risks |
| [`docs/dynamodb-design.md`](docs/dynamodb-design.md) | Access patterns, why four tables, index projections |
| [`docs/load-test-plan.md`](docs/load-test-plan.md) | Capacity model, procedure, measured results |
| [`docs/cost-estimation.md`](docs/cost-estimation.md) | Unit prices, cost at 200 to 1,000,000 students, cost of the load tests, actual bill |
| [`docs/deployment-guide.md`](docs/deployment-guide.md) | How to deploy, demonstrate, troubleshoot and clean up |
| [`docs/environment-setup.md`](docs/environment-setup.md) | Tool installation, Learner Lab credentials |
| [`docs/docker-guide.md`](docs/docker-guide.md) | Container usage, and why not LocalStack |
| [`evidence/README.md`](evidence/README.md) | Which file proves what, and how to re-check the numbers |
| [`WORKLOG.md`](WORKLOG.md) | Weekly worklog with hours |
| [`PROGRESS.md`](PROGRESS.md) | Current state, per item |

## Architecture at a glance

```
Browser / Locust
       |  HTTPS
       v
API Gateway REST  -- stage limit 100 req/s; start, submit, results 40 req/s each
       |              Lambda full -> 429 SERVER_BUSY, Retry-After: 2
       |
       +-- /app         no Lambda             -> exam page, one HTML file on S3 (private)
       +-- auth         1769 MB, 1 instance   -> users
       +-- exams         256 MB, 1 instance   -> exams, questions
       +-- submissions  1024 MB, 5 instances  -> submissions  --SendMessage--> SQS
       +-- reports       512 MB, 1 instance   -> S3 (private, AES256)
                                                       |
                                       SQS grading queue (visibility 180s)
                                                       |  batch 100
                                                       v
                                              grading worker 1024 MB, 2 instances
                                                       |
                                       maxReceiveCount 3 -> dead-letter queue
                                                       |
                                 CloudWatch: 12 alarms, dashboard -> SNS -> email
```

## Technology

| Layer | Choice | Note |
|---|---|---|
| Page | one HTML file | no framework, loads nothing from elsewhere; API Gateway returns it from S3 at `/app` |
| API | API Gateway **REST** | REST, not HTTP API, which cannot turn its own 500 into a 429 |
| Compute | Lambda, Python 3.12 | **no layers, no VPC**; the five functions share the 10 instances the lab allows |
| Data | DynamoDB on-demand, 4 tables, 3 GSIs | SSE, TTL on submissions |
| Queue | SQS + dead-letter queue | `maxReceiveCount: 3`, partial batch failure |
| Storage | S3 | private, AES256, TLS-only policy, 30-day lifecycle |
| Monitoring | CloudWatch + SNS | 12 alarms, 1 dashboard |
| IaC | **plain CloudFormation** | no SAM CLI needed; creates no IAM resources |
| Auth | self-implemented JWT HS256 | no Cognito; stdlib `hmac` only |
| Tests | pytest | 399 tests run offline, 25 use the page in Chrome, 18 need a live stack |
| Load | Locust | plus a capacity model checked against every measured run |

**Zero runtime dependencies.** The functions import only the Python standard
library plus the boto3 the Lambda runtime already provides, so each deployment
package is 21 to 24 KB and needs no `pip install`, no layer and no container.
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
web/            index.html, the exam page
infra/          template-week1.yaml, deploy.sh, verify.sh, cleanup.sh,
                package.sh, validate_template.py, mutation_test.py
scripts/        set-aws-creds.{sh,ps1}, check-env.sh, run-week2.sh, run-week3.sh,
                run-week4.sh, create-exam.py, sample-exam.json,
                cost_model.py, measured_cost.py
tests/          unit/ (offline), browser/ (the page in Chrome), integration/ (live API),
                fakes.py, harness/ (mock AWS CLI, the platform on one computer)
load-tests/     locustfile.py, seed_users.py, concurrency_model.py,
                analyze_results.py, fetch_cloudwatch.py
docs/           architecture, api-design, security, dynamodb-design,
                cost-estimation, deployment-guide, environment-setup,
                docker-guide, load-test-plan
docs/diagrams/  architecture diagram in SVG, PNG and PDF
evidence/       screenshots and transcripts (see evidence/README.md)
```

## Quick start

```bash
# 1. Check the environment
bash scripts/check-env.sh

# 2. Install development dependencies (none are deployed to Lambda).
#    Needs Python 3.10 or later: on the Learner Lab write python3.11 here
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt

# 3. Run everything that works without AWS
python3 -m pytest tests/unit -q         # offline tests
python3 infra/validate_template.py      # 13 rules over the template
python3 infra/mutation_test.py          # 8 deliberate errors, all must be caught
bash infra/package.sh                   # build the five Lambda zips
python3 load-tests/concurrency_model.py --compare         # model against the measured runs
python3 load-tests/analyze_results.py evidence/week3/after # results from the raw files
python3 scripts/cost_model.py           # cost model
python3 tests/harness/local_server.py   # sit an exam: open the address it prints
#    The page in Chrome, needs an installed Chrome and `pip install playwright`
python3 -m pytest tests/browser -q

# 4. Deploy (needs Learner Lab credentials)
source scripts/set-aws-creds.sh
export AWS_REGION=us-east-1 OWNER_TAG=24110059
bash infra/deploy.sh
bash infra/verify.sh

# 5. Clean up at the end of the session
bash infra/cleanup.sh                   # keeps exported results, uploaded code and keys
bash infra/cleanup.sh --all             # keeps nothing and asks every service what is left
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
| API Gateway, Lambda, DynamoDB, SQS, S3, CloudWatch | `infra/template-week1.yaml` | deployed: `evidence/week4/01-deploy.txt`, 43 of 43 checks in `evidence/week4/02-verify.txt` |
| Self-implemented JWT, no Cognito | `src/common/jwt_auth.py` | 53 tests, also checked against PyJWT |
| At most 10 concurrent Lambda instances | reserved concurrency of the five functions adds up to 10; the validator rejects more | at most 7 at once under load: `evidence/week3/after/15-lambda-peak-all-functions.txt` |
| Question bank | `questions` table, `POST /exams/{id}/questions` | `evidence/week4/05-integration-tests.txt` |
| SQS grading | `src/grading/handler.py`, dead-letter queue, idempotent, partial batch failure | 9,525 papers in the last load tests of 23 December, none in the dead-letter queue: `evidence/week3/after/12-cloudwatch.txt` |
| CSV score report on S3 | `src/reports/handler.py` | `evidence/week4/05-integration-tests.txt` |
| Load test beyond 200 users, measure throttling | `load-tests/` | `evidence/week3/after/`, `evidence/week4/`, `docs/load-test-plan.md` section 7 |
| CloudWatch alarms on throttles and errors with SNS | 12 alarms in the template | `evidence/week4/17-alarms.txt`, e-mail in `evidence/week3/after/alarm-fix/06-alarm-email.png` |
| Hardened JWT and input validation on every endpoint | `docs/security.md` | `evidence/week4/05-integration-tests.txt`, `evidence/week3/after/06-expired-token.txt` |
| Cost of the load test and at larger scale | `scripts/measured_cost.py`, `docs/cost-estimation.md` | `evidence/week3/after/14-measured-cost.txt`, `evidence/week4/19-billing.txt` |
| Docker environment | `Dockerfile`, `docker-compose.yml` | `evidence/week1/docker-verification.txt` |
| us-east-1 / us-west-2 only | `deploy.sh` refuses any other region | `evidence/week3/after/01-deploy.txt` |
| LabRole, no IAM users or roles | validator rejects any IAM resource | `python3 infra/validate_template.py` |
| `Project` / `Owner` tags | validator requires both on every taggable resource | `python3 infra/validate_template.py` |
| Resources deleted after use | `infra/cleanup.sh`, with `--all` nothing stays | `evidence/week4/22-final-cleanup.txt`, `evidence/week4/screenshots/04-final-cleanup.png` |
| Weekly worklog with hours | `WORKLOG.md` | weeks 1 to 4 |
| Architecture diagram | `docs/diagrams/architecture.{svg,png,pdf}` | |

## Main findings

* **Every HTTP 500 under load was a request Lambda refused, not an error in the
  code.** In the runs that had 500s, their number equals Lambda's `Throttles`, and
  Lambda's own `Errors` is 0. API Gateway hides the refusal behind a 500. The
  template now turns it into `429 SERVER_BUSY`, and in the three load tests since then
  no client received a 500.
* **Refusals come from people arriving at the same moment, not from cold starts.**
  Twenty students starting at once do not fit into five instances, however fast those
  are: Lambda refused 142 requests with new instances and 135 with warm ones.
* **The five instances of the exam function sustain about 800 students** who start the next
  paper right after the last (a little over 40 requests per second) with 1% of the requests
  refused and sent again. Measured once everybody had started: 0.19% refused at 500 users
  and 2.6% at 1,000.
* **Removing one limit uncovered the next.** With a faster exam function, grading could
  not keep up with 1,000 users: 95% of the papers were graded within 42 s. Since it has
  1,024 MB and takes up to 100 papers at a time, it is 1 s.
* **A paper that arrives alone waits longer than one in a crowd.** Taking papers in batches
  means that Lambda can leave a quiet queue alone for up to 20 s. A single student waited
  28 s for the mark.
* **Watching the system costs more than using it.** A day without any use costs
  $0.1355, all of it for the alarms and the dashboard. One graded paper costs
  $0.000026 in requests, compute and storage calls.
* **More Lambda memory costs little for CPU-bound work.** A login took 392 ms with
  512 MB and takes 135 ms with 1,769 MB, 2.9 times faster for 19% more money.

The numbers, and the corrections of earlier predictions, are in `docs/load-test-plan.md`
sections 3 and 7 and `docs/cost-estimation.md`. No figure in this repository is presented
as measured unless it was measured.
