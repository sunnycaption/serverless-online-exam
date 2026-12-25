# Cost estimation

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

Covers the assignment's advanced requirement 4: report the serverless cost of
the load test and estimate the cost at larger scale.

| Figures | Where they come from | Re-check without AWS |
|---|---|---|
| Estimates, sections 2 to 4, 6 and 9 | resources one exam attempt uses × unit price | `python scripts/cost_model.py` |
| Load tests, section 5 | what CloudWatch counted during each run × unit price | `python scripts/measured_cost.py evidence/week3/after` |
| Actual bill, section 8 | Cost Explorer | `evidence/week3/after/19-billing.txt` |

---

## 1. Unit prices

Region **us-east-1 (US East, N. Virginia)**. Read from the AWS pricing pages and
**verified 2026-12-09**. Re-check before the final submission and update the
date; prices do change.

| Service | Unit | Price |
|---|---|---|
| Lambda | per request | $0.20 per million |
| Lambda | per GB-second (x86) | $0.0000166667 |
| API Gateway REST | per request (first 333M/month) | $3.50 per million |
| API Gateway | data out | $0.09 per GB |
| DynamoDB on-demand | write request unit | $0.625 per million |
| DynamoDB on-demand | read request unit | $0.125 per million |
| DynamoDB | storage | $0.25 per GB-month |
| SQS standard | per request | $0.40 per million |
| SNS | API request | $0.50 per million |
| SNS | email delivery | $2.00 per 100,000 |
| S3 Standard | storage | $0.023 per GB-month |
| S3 | PUT | $0.005 per 1,000 |
| S3 | GET | $0.0004 per 1,000 |
| CloudWatch Logs | ingestion | $0.50 per GB |
| CloudWatch Logs | storage | $0.03 per GB-month |
| CloudWatch | standard alarm | $0.10 per alarm per month |
| CloudWatch | dashboard | $3.00 per dashboard per month |

### Free tiers, and two traps

Perpetual (they do not expire):

* Lambda: 1,000,000 requests and 400,000 GB-seconds per month
* SQS: 1,000,000 requests per month
* SNS: 1,000,000 API requests, 1,000 email deliveries per month
* CloudWatch: 5 GB log ingestion, **10 alarms**, 3 dashboards

Two that are easy to get wrong, and both would make an estimate too optimistic:

1. **API Gateway's 1,000,000 free REST calls last only 12 months** from account
   creation. They are not treated as perpetual here.
2. **DynamoDB's free tier covers *provisioned* capacity** (25 WCU and 25 RCU),
   not on-demand request units. These tables are on-demand, so every request
   unit is billed from the first one. The 25 GB of free storage does apply.

In the Learner Lab account the bill shows $0 for Lambda, SQS and SNS, but the
alarms and the dashboard at full price: $0.1355 on every day without use, which is
($1.20 + $3.00) / 31.

## 2. Resources consumed by one exam attempt

One attempt is one student sitting one 20-question exam once: login, start,
submit, three result polls. The derivation from the code is commented in
`scripts/cost_model.py`; the Lambda times are the ones measured on 2026-12-23.

| Resource | Per attempt |
|---|---|
| API Gateway requests | 6 |
| Lambda invocations | 6.2 |
| Lambda GB-seconds | 0.348 |
| DynamoDB read request units | 22 |
| DynamoDB write request units | 17 |
| SQS requests | 1.2 |
| CloudWatch Logs | 5 KB |
| Data out | 12 KB |

The fraction of a Lambda invocation is the grading worker. SQS hands it whatever has
arrived within a second, up to 100 papers; in the last load tests that was 6.2 papers on
average. The worker reads the exam and its answers once for all of them. The first version
read them for every paper, but did not read the questions for the review: that was 23 read
units.

**One attempt costs $0.000045, about 0.005 US cents.**

A student who uses the exam page adds two requests, the page itself (8 KB, compressed) and
the list of exams. Calculated from the same prices that is another $0.000009.

## 3. Cost at scale

One attempt per student per month, 12 alarms, 1 dashboard, 4 CSV exports.

| Students | No free tier | With free tier | Usage only |
|---|---|---|---|
| 200 | $4.26 | $0.26 | $0.009 |
| 500 | $4.27 | $0.27 | $0.023 |
| 1,000 | $4.30 | $0.29 | $0.045 |
| 10,000 | $4.71 | $0.60 | $0.455 |
| 1,000,000 | $49.70 | $36.77 | $45.448 |

$4.25 a month is fixed: the dashboard, the alarms and the stored data. The last
column is what the students themselves cost.

## 4. Where the money goes

At 1,000 students, before free tier:

| Service | Cost | Share |
|---|---|---|
| CloudWatch dashboard | $3.0000 | 69.8% |
| CloudWatch alarms | $1.2000 | 27.9% |
| DynamoDB storage | $0.0500 | 1.2% |
| API Gateway requests | $0.0210 | 0.5% |
| DynamoDB writes | $0.0106 | 0.2% |
| Lambda duration | $0.0058 | 0.1% |
| DynamoDB reads | $0.0027 | 0.1% |
| CloudWatch Logs | $0.0025 | 0.1% |
| Lambda requests | $0.0012 | 0.0% |
| API Gateway data out | $0.0010 | 0.0% |
| SQS requests | $0.0005 | 0.0% |
| SNS | $0.0004 | 0.0% |
| S3 exports | $0.0003 | 0.0% |
| **Total** | **$4.2961** | 100% |

At this size the system costs almost nothing to use and $4.20 a month to watch.
The alarms have to stay, because they are how anyone learns that something broke.
The dashboard only matters while somebody looks at it, so between exam periods
`DASHBOARD=off bash infra/deploy.sh` removes it and saves 70% of the bill. The next
deployment without `DASHBOARD=off` brings it back.

The first version of this document left the dashboard out and gave $1.25 a month.
Cost Explorer showed the difference.

### Lambda memory for the login

Nearly all of a registration or login is PBKDF2 with 210,000 iterations. Lambda gives
CPU in proportion to memory, 1,769 MB being one vCPU. Both sizes were measured on
2026-12-23 (`evidence/week3/after/16-start-up.txt`):

| Memory | Mean time per request | GB-s |
|---|---|---|
| 512 MB | 392 ms | 0.196 |
| 1,769 MB | 135 ms | 0.233 |

For work that only needs CPU the price would not change: 3.5 times the memory, 3.5
times faster. Time spent waiting for DynamoDB does not shrink, so the login is 2.9
times faster and costs 19% more. It is worth it, because a single instance serves
every login.

Week 1 gave 111 ms for 512 MB. That was calculated from 32 ms on a core of the test
machine, and a Lambda vCPU turned out to be about 3.5 times slower at this.

## 5. Load test cost

The last set of runs on 2026-12-23 (`evidence/week3/after/`), five minutes per level.
"New" means that every Lambda instance had just been replaced:

| Simulated users | Papers | API Gateway | Lambda | DynamoDB | SQS | Total | Per paper |
|---|---|---|---|---|---|---|---|
| 200, new | 1,024 | $0.0116 | $0.0024 | $0.0116 | $0.0005 | $0.0261 | $0.000025 |
| 200, warm | 1,024 | $0.0115 | $0.0023 | $0.0116 | $0.0005 | $0.0258 | $0.000025 |
| 500, warm | 2,559 | $0.0292 | $0.0058 | $0.0289 | $0.0012 | $0.0651 | $0.000025 |
| 1,000, warm | 4,918 | $0.0599 | $0.0107 | $0.0556 | $0.0024 | $0.1286 | $0.000026 |
| **All** | **9,525** | $0.1122 | $0.0212 | $0.1076 | $0.0046 | **$0.2456** | $0.000026 |

API Gateway is 46% of that, DynamoDB 44% and Lambda 9%. At the same cost per paper,
10,000 papers come to $0.26 and 100,000 to $2.58.

| Set of runs on 2026-12-23 | Papers | Total | Per paper |
|---|---|---|---|
| first, `load/` | 8,343 | $0.2198 | $0.000026 |
| second, `after/run2/` | 8,059 | $0.2582 | $0.000032 |
| last, `after/` | 9,525 | $0.2456 | $0.000026 |
| **All** | **25,927** | **$0.7236** | |

The second set is dearer because grading was slow and the students asked for their results
again and again (`docs/load-test-plan.md` section 7).

These figures are too high by up to $0.0079, $0.0479 and $0.0041. API Gateway does not
bill the requests it refuses itself, and the script counts them (2,249, 13,698 and 1,183
in the three sets). The bill of section 8 shows it: the first run on 17 December alone
sent 106,836 requests, 91,647 of which were answered with a 4XX, but API Gateway was
billed for only 36,862 requests that day ($0.129017 at $3.50 per million).

An HTTP API costs $1.00 per million requests instead of $3.50, and it can limit
single routes too. It is not used because it cannot replace its own error responses
([comparison in the AWS documentation](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-vs-rest.html)),
and that is what turns a full Lambda into a 429 here. For 1,000 exams the choice
costs $0.015.

## 6. Idle cost

Deployed, nobody using it, per month:

| Service | Full price | With free tier |
|---|---|---|
| CloudWatch dashboard | $3.00 | $0 |
| CloudWatch alarms (12) | $1.20 | $0.20 |
| DynamoDB storage | $0.05 | $0.05 |
| SNS and S3 | $0.0006 | $0.0002 |
| **Total** | **$4.25** | **$0.25** |

Without the dashboard the full price is $1.25. Nothing else charges while idle: no
provisioned capacity, no EC2, no NAT Gateway, no load balancer. A single `t3.small` that
runs all month costs about $15, before any database.

`infra/cleanup.sh --all` ends the idle cost: it deletes everything and then asks every
service whether something is left.

## 7. Cost controls already in the design

| Control | Saving |
|---|---|
| No VPC, so no NAT Gateway | ~$32/month avoided — this would have been the largest line item by far |
| DynamoDB on-demand | no charge while idle |
| GSI `INCLUDE` projections instead of `ALL` | roughly halves submission write cost |
| CloudWatch Logs retention 7 days | avoids unbounded log storage growth |
| `ReservedConcurrentExecutions` on every function | caps the worst case of a runaway loop or an attack |
| Submissions TTL 90 days | storage does not grow forever |
| S3 lifecycle: reports expire after 30 days, old versions after 7 | same |
| `MinimumCompressionSize` on the API | reduces data-out charges |
| SQS long polling (20 s) | avoids paying for empty receives |
| `BatchSize: 100` on the grading mapping | 9,525 papers needed 1,544 invocations in the last load tests |

## 8. Actual cost

Cost Explorer, usage before the lab's credits, read on 2026-12-24 at 03:21 UTC
(`evidence/week3/after/19-billing.txt`):

| Date | Activity | USD |
|---|---|---|
| 2026-12-17 | First deployment, three runs with 200 users | 0.2599 |
| 2026-12-18 to 12-22 | Nobody used it, 0.1355 a day | 0.6774 |
| 2026-12-23 | Deployments, three sets of load tests | 0.3708, incomplete |
| | **Total so far** | **1.3081** |

CloudWatch is $0.88 of that, API Gateway $0.26, DynamoDB $0.13, Cost Explorer
$0.04, KMS and S3 together less than a cent (17 to 22 December are split by service in
`evidence/week3/12-billing.txt`). Lambda, SQS and SNS stayed inside the free tier. The Cost Explorer line comes from reading the bill: AWS charges $0.01 for each request.

AWS takes about 24 hours to complete a day, and 23 December is not complete yet.
CloudWatch stands at $0.0937 instead of $0.1355. API Gateway was billed for 36,944
requests so far. The load tests alone sent 102,200, about 85,000 of which it has to
bill.

How to read it:

```bash
bash scripts/run-week3.sh billing     # writes evidence/week3/after/19-billing.txt
```

## 9. What would change at real scale

The cost per student stays flat, so 1,000,000 attempts a month cost $45.45 plus the
fixed part.

1. **API Gateway becomes the largest item**: $21.00 of the $45.45, followed by
   DynamoDB with $13.38 and Lambda with $7.04.
2. **Concurrency becomes the limit long before cost does.** 10,000 students working
   at the pace of the load test send 536 requests a second and keep 13 instances of the
   exam function busy on average. Keeping refusals at 0.1% takes 25 (Erlang-B, 24 ms per
   request), and the lab allows 10 for everything. More instances cost nothing extra,
   because Lambda bills for use.
3. **CloudWatch Logs reach the edge of the free tier.** At 5 KB per attempt,
   1,000,000 attempts are 5 GB a month.
