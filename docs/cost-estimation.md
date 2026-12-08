# Cost estimation

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

Covers the assignment's advanced requirement 4: report the serverless cost of
the load test and estimate the cost at larger scale.

All figures are computed by `scripts/cost_model.py`, so they can be
re-generated rather than trusted:

```bash
python3 scripts/cost_model.py              # the tables below
python3 scripts/cost_model.py --markdown   # markdown, to paste into a report
```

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

## 2. Resources consumed by one exam attempt

One attempt is one student sitting one 20-question exam once: login, start,
submit, three result polls. Every figure is traceable to specific code paths;
the derivation is commented in `scripts/cost_model.py`.

| Resource | Per attempt |
|---|---|
| API Gateway requests | 6 |
| Lambda invocations | 6.1 |
| Lambda GB-seconds | 0.1700 |
| DynamoDB read request units | 23 |
| DynamoDB write request units | 17 |
| SQS requests | 1.2 |
| CloudWatch Logs | 5 KB |
| Data out | 12 KB |

The 0.1 of a Lambda invocation is the grading worker: the event source mapping
uses `BatchSize: 10`, so ten submissions share one worker invocation.

**Marginal cost of one attempt: $0.000043, which is 0.004 US cents.**

## 3. Cost at scale

One attempt per student per month, 12 alarms, 4 CSV exports.

| Students | No free tier | With free tier | Usage only | Marginal per student |
|---|---|---|---|---|
| 200 | $1.26 | $0.26 | $0.009 | $0.00004 |
| 500 | $1.27 | $0.27 | $0.021 | $0.00004 |
| 1,000 | $1.29 | $0.29 | $0.043 | $0.00004 |
| 10,000 | $1.68 | $0.61 | $0.426 | $0.00004 |

The fixed part is **$1.25 per month** — 12 alarms and stored data. Everything to
the right of that column is what the students themselves cost.

## 4. Where the money actually goes

At 1,000 students, before free tier:

| Service | Cost | Share |
|---|---|---|
| CloudWatch alarms | $1.2000 | 92.8% |
| DynamoDB storage | $0.0500 | 3.9% |
| API Gateway requests | $0.0210 | 1.6% |
| DynamoDB writes | $0.0106 | 0.8% |
| DynamoDB reads | $0.0029 | 0.2% |
| Lambda duration | $0.0028 | 0.2% |
| CloudWatch Logs | $0.0025 | 0.2% |
| Lambda requests | $0.0012 | 0.1% |
| API Gateway data out | $0.0010 | 0.1% |
| SQS requests | $0.0005 | 0.0% |
| SNS | $0.0004 | 0.0% |
| S3 exports | $0.0003 | 0.0% |
| **Total** | **$1.2932** | 100% |

This is the single most interesting result in the whole cost analysis, and it is
the opposite of what one expects: **monitoring costs 93% of the bill, and
compute costs 0.3%.** Twelve alarms at $0.10 each is $1.20; the actual work of
serving 1,000 exams is 4.3 cents.

Two honest observations follow:

* The first ten alarms are free, so in practice the bill is $0.20, not $1.20.
  But the shape of the finding holds: fixed monitoring overhead dominates a
  low-traffic serverless workload.
* It would be *wrong* to optimise by deleting alarms. The alarms are what
  satisfy advanced requirement 2 and what makes the system operable. The correct
  reading is that this workload is so cheap that cost optimisation should be
  aimed at the fixed overhead, not the per-request path.

### Lambda memory sizing, measured

PBKDF2 at 210,000 iterations takes about **32 ms on one full core** (measured).
Lambda allocates CPU in proportion to memory, with 1,769 MB being one vCPU, so:

| Memory | Estimated duration | GB-s per login |
|---|---|---|
| 128 MB | ~446 ms | 0.0557 |
| 256 MB | ~223 ms | 0.0557 |
| 512 MB | ~111 ms | 0.0557 |
| 1,024 MB | ~56 ms | 0.0557 |

The GB-second column is **constant**. For purely CPU-bound work, doubling memory
halves the time, so the product does not change. 512 MB therefore buys roughly
4× lower login latency at essentially the same compute cost as 128 MB, which is
why the auth function is set to 512 MB.

The qualification matters for the viva: this exact cancellation only holds for
the CPU-bound part. Time spent waiting on DynamoDB does not shrink with more
CPU, and that waiting is billed at the higher memory rate. So more memory is
"free" for the hashing and slightly more expensive for the I/O.

## 5. Load test cost

A load test has no think-time economics; it is simply requests. Each simulated
user completes roughly 14 requests over a 5-minute run.

| Simulated users | Approx. requests | Cost per 5-minute run |
|---|---|---|
| 200 | 2,800 | $0.021 |
| 500 | 7,000 | $0.050 |
| 1,000 | 14,000 | $0.100 |

**A full 200 / 500 / 1,000 sweep costs about $0.17.**

Worth noting: a load test is dominated by **API Gateway request charges**, not
Lambda duration, which is the reverse of the usual intuition. At $3.50 per
million, requests are 17× the price of Lambda's $0.20 per million.

This is also the clearest cost-optimisation opportunity in the whole design:
switching to an **HTTP API** at $1.00 per million would cut API costs by 71%.
It was not done because request throttling is a REST stage feature and the
assignment requires throttling. That is a deliberate trade of about $0.025 per
1,000 exams for a required capability — and being able to state the price of a
requirement is itself the point.

## 6. Idle cost

Deployed, nobody using it:

| Service | Cost per month |
|---|---|
| CloudWatch alarms (12, of which 10 free) | $0.20 |
| DynamoDB storage | $0.05 |
| SNS | $0.0004 |
| S3 | $0.0002 |
| **Total** | **~$0.25** |

Nothing else charges while idle. No provisioned capacity, no idle EC2, no NAT
Gateway, no load balancer. For an exam platform used a few times a term this is
the whole argument for serverless, and it is worth quantifying the alternative:
a single `t3.small` running continuously is about $15 per month, roughly 60×
this, before any database.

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
| `BatchSize: 10` on the grading mapping | ten submissions per worker invocation |

## 8. Actual cost recorded for the round

To be completed at the end of the round, as the assignment requires.

| Date | Activity | Actual cost (USD) | Where read |
|---|---|---|---|
| | Week 1 foundation deployment | | Billing → Cost Explorer |
| | Load test 200 users | | |
| | Load test 500 users | | |
| | Load test 1,000 users | | |
| | **Round total** | | |

How to read it:

```bash
aws ce get-cost-and-usage \
  --time-period Start=2026-12-01,End=2026-12-31 \
  --granularity MONTHLY --metrics UnblendedCost \
  --group-by Type=DIMENSION,Key=SERVICE
```

Learner Lab accounts may not grant Cost Explorer API access. If that call is
denied, read the figure from the **AWS Academy Learner Lab** page, which shows
remaining credit, and record it here with a screenshot. Note which method was
used.

## 9. What would change the picture at real scale

The marginal cost per student is flat at $0.00004 up to 10,000 students, so this
design scales linearly and cheaply. The things that would actually change if it
grew:

1. **API Gateway becomes the dominant cost.** At 1,000,000 attempts a month,
   requests are $21 of a roughly $26 bill. Moving to HTTP API saves $15.
2. **The reserved concurrency of 10 becomes the binding constraint long before
   cost does.** The capacity analysis puts the ceiling at 300 to 400 concurrent
   students; 10,000 students sitting an exam simultaneously would need the cap
   raised to roughly 250, which costs nothing extra in itself because Lambda
   bills for use, not for reservation.
3. **CloudWatch Logs would need attention.** At 5 KB per attempt, 1,000,000
   attempts is 5 GB a month, which is at the free-tier edge. Sampling the
   success-path logs would keep it there.
