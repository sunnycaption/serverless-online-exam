# Load test plan and capacity analysis

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

Covers advanced requirement 1: increase the simulated user load beyond 200,
measure throttling, and report the maximum sustainable concurrency within the
Lambda limit.

---

## 1. Four numbers that are not the same thing

Most confusion about this result comes from mixing these up, so the report keeps
them apart throughout:

| Term | Meaning | Typical value here |
|---|---|---|
| **Simulated users** | Locust greenlets. Each spends most of its life in think time. | 200 to 1,000 |
| **HTTP concurrency** | Requests actually in flight at one instant. | tens |
| **Lambda concurrency** | Function instances executing at one instant. **The lab allows 10 for the whole account.** | ≤ 10 |
| **Requests per second** | Throughput. | ~45 to ~75 |

1,000 simulated users is **not** 1,000 requests in flight. The script waits 5 to
15 s between every two steps, so one pass over a paper takes about 56 s and sends
three requests. 1,000 users therefore send about 53 requests per second.

## 2. Why Erlang-B and not a queueing model

Lambda reserved concurrency does **not queue**. A request arriving when every
instance is busy is rejected immediately with `429`. That makes this a *loss*
system, so the Erlang-B formula applies, not an M/M/c waiting model.

The practical consequence is counter-intuitive and is the key analytical finding
of this project: **throttling starts long before average utilisation reaches
100%.** With ten instances, holding losses under 1% permits only about 4.5
Erlangs of offered load, which is roughly 45% utilisation. With the five instances
the exam function has now it is 1.36 Erlangs, or 27%. The rest is the headroom that
absorbs requests arriving at the same moment.

A naive Little's law calculation (`throughput = concurrency / service time`) gives
a genuine upper bound, but it assumes perfectly smooth arrivals, so it is
unreachable. Reporting it as the capacity would overstate the system by about 2x.

## 3. The model, and what was wrong with it

`load-tests/concurrency_model.py --compare` checks the model against every
measured run:

| Run | Requests, model / measured | Difference | Papers, model / measured |
|---|---|---|---|
| 2026-12-17, 200 users, 1 attempt | 5,233 / 5,249 | -0.3% | 250 / 250 |
| 2026-12-23, 200 users, 10 attempts | 3,343 / 3,330 | +0.4% | 1,041 / 1,013 |
| 2026-12-23, 500 users, 10 attempts | 8,536 / 8,383 | +1.8% | 2,484 / 2,557 |
| 2026-12-23, 1,000 users, 10 attempts | 17,972 / 17,183 | +4.6% | 4,453 / 4,768 |

**Correction.** The week 1 model predicted 13,224 requests for 200 users. It left
out the wait between the steps of one pass, so it assumed 22 s per pass instead of
56 s. The week 2 report explained the gap with "one attempt per student". That was
wrong: with ten attempts the count fell further, from 5,249 to 3,330, because a
student with no attempt left keeps asking every 10 s.

The Erlang-B part holds. At 1,000 users, once the ramp was over, it predicts that
0.6% of the requests find no free instance; about 1% was measured.

**What the model cannot predict** is the split between the two kinds of refusal.
AWS applies route limits on a best-effort basis, and the model applies them exactly.

Prediction for the next run (5 instances for the exam function, 33 ms per request
assumed), written before the run: `evidence/week3/after/model-prediction.json`.

## 4. Procedure

`scripts/run-week3.sh` does all of this in the lab, from the deployment to the bill,
and writes every step to `evidence/week3/after/`. The single steps:

### Prerequisites

```bash
source scripts/set-aws-creds.sh
export API_BASE_URL="$(aws cloudformation describe-stacks \
  --stack-name serverless-online-exam-dev \
  --query "Stacks[0].Outputs[?OutputKey=='ApiBaseUrl'].OutputValue" --output text)"
export ADMIN_REGISTRATION_CODE="$(aws ssm get-parameter \
  --name /serverless-online-exam/dev/admin-code --with-decryption \
  --query Parameter.Value --output text)"
```

### Step 1 — seed accounts (not measured)

```bash
python3 load-tests/seed_users.py --users 250 --questions 20
```

Login runs PBKDF2 at 210,000 iterations. If the load test logged in, the auth
function (one instance) would saturate first and the whole measurement
would describe password hashing rather than the submission path. Real students
also log in once and then sit the exam, so logging in inside the load loop would
not be realistic either. Accounts are seeded once, at concurrency 4, and the
tokens cached in `load-tests/tokens.json`.

### Step 2 — run the sweep

```bash
SWEEP=1 RUN_TIME=5m bash load-tests/run-load-test.sh
```

Runs 200, then 500, then 1,000 simulated users, five minutes each. Every run starts
on a full minute and is followed by two minutes in which the grading queue drains
and CloudWatch catches up. Each run writes CSV, an HTML report, a log, and a
CloudWatch snapshot. `WARM=1` starts every
Lambda instance before the run, and `LABEL=warm` puts the word in the file names.

Single run instead:

```bash
USERS=300 SPAWN_RATE=30 RUN_TIME=5m bash load-tests/run-load-test.sh
```

**Cost:** $0.22 for the full sweep on 2026-12-23 (`docs/cost-estimation.md` section 5).
Agree this before running it.

### Step 3 — collect both sides of the story

```bash
python3 load-tests/analyze_results.py load-tests/results
python3 load-tests/analyze_results.py load-tests/results --markdown
python3 load-tests/fetch_cloudwatch.py --minutes 15
```

Locust reports what the client saw. CloudWatch reports what AWS did. Both are
needed, because a client-side 429 could come from the API Gateway stage throttle
or from Lambda reserved concurrency, and only the server-side metrics tell them
apart.

### Step 4 — refine the model

Add the run to `MEASURED_RUNS` in `load-tests/concurrency_model.py`, put the
measured CloudWatch `Duration` into `SERVICE`, and run it with `--compare`. A
difference above 5% means that the system or the load script does something the
model does not know about; that is how the missing waits of section 3 were found.

## 5. What to measure

Client side (Locust): requests, failures, req/s, p50/p95/p99, throttle counts
per endpoint, and grading latency from submit to graded.

Server side (CloudWatch), for the submissions function: `Invocations`,
**`Throttles`**, `Errors`, `ConcurrentExecutions` (maximum),
`Duration` (average and p95). For the API: `Count`, `4XXError`, `5XXError`,
`Latency` p95. For the queue: `NumberOfMessagesSent`,
`ApproximateAgeOfOldestMessage`, and dead letters.

The server-side throttle rate is the headline figure:

```
Throttles / (Invocations + Throttles)
```

## 6. Evidence to capture per run

- [ ] Locust HTML report (`load-tests/results/u<N>-*.html`)
- [ ] CloudWatch dashboard screenshot showing `Throttles` and `ConcurrentExecutions`, with Account ID, region and time visible
- [ ] Queue `ApproximateAgeOfOldestMessage` chart
- [ ] Alarm state history showing `submissions-throttled` moving to ALARM
- [ ] The SNS alert email received during the run
- [ ] `analyze_results.py` output
- [ ] `fetch_cloudwatch.py` JSON snapshot

The alarm firing and the email arriving are what demonstrate advanced
requirement 2, so they belong in the same evidence bundle as the load test.

## 7. Measured results

### 2026-12-23: 10 instances for the exam function, 256 MB

Files: `evidence/week3/load/`. `python load-tests/analyze_results.py
evidence/week3/load` prints the same figures without AWS access.

| Simulated users | Requests | req/s | 429 from route limits | HTTP 500 | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|---|---|---|
| 200 | 3,330 | 11.1 | 0 | 138 | 160 | 210 | 300 |
| 500 | 8,383 | 28.0 | 367 | 146 | 160 | 210 | 290 |
| 1,000 | 17,183 | 57.3 | 1,882 | 322 | 160 | 230 | 310 |

CloudWatch, submissions function:

| Simulated users | Invocations | Throttles | Server throttle rate | Peak concurrency | Mean duration | p95 duration |
|---|---|---|---|---|---|---|
| 200 | 3,192 | 138 | 4.1% | 10 | 86 ms | 122 ms |
| 500 | 7,874 | 146 | 1.8% | 10 | 79 ms | 116 ms |
| 1,000 | 14,985 | 322 | 2.1% | 10 | 77 ms | 117 ms |

Grading pipeline:

| Simulated users | Messages queued | Oldest message | Dead letters |
|---|---|---|---|
| 200 | 1,013 | 10 s | 0 |
| 500 | 2,560 | 6 s | 0 |
| 1,000 | 4,770 | 4 s | 0 |

What it showed:

1. Every HTTP 500 was a request Lambda refused: the counts are equal at all levels.
2. **Most of them came from simultaneous arrivals, not from cold starts.** Locust
   releases a whole batch of users every second. At 200 users that is 20 requests
   at once for 10 instances, and about 10 failed every second for 10 seconds. The
   model gives 142 refusals for this run and still about 100 with warm instances.
3. The first request of a new instance took about 4 s, because boto3 was loaded
   inside the request at 1/7 vCPU.
4. After the ramp, 500 users ran without a single error. At 1,000 users about 1%
   of the requests were still refused.
5. The "grading latency" that locust printed (p95 14.7 s) was its own pause before
   the first poll. The time from submitted to graded was not measured that day.
6. The functions together could reach 15 instances, 5 more than the lab allows.
7. At 1,000 users `stats.csv` counts 5,017 submits but only 4,768 papers. The others
   were 65 times 500, 9 times 429 and 175 times 409 "already submitted": every pass
   takes the next of 1,050 accounts, so two users sometimes hold the same one. API
   Gateway agrees: 2,058 4XX = 1,882 + 175 + 1 from preparing the exam.

## 8. Pitfalls

* **The lab session expires mid-test.** Credentials last hours; run the sweep
  early in a session.
* **`tokens.json` goes stale.** The JWTs last one hour. `seed_users.py
  --reuse-tokens` refuses to prepare a run that would outlive them; seed again.
* **The attempt limit distorts the test.** With `maxAttempts: 1` every student is
  used up within minutes and the rest of the run only measures
  `ATTEMPT_LIMIT_REACHED`. `seed_users.py` therefore creates exams with 10
  attempts, and `--reuse-tokens` gives each run a new exam.
* **Locust runs out of file descriptors.** 1,000 users on a laptop may need
  `ulimit -n 10000`.
* **Your own machine is the bottleneck.** If the client CPU saturates, you are
  measuring Locust rather than AWS. Watch client CPU; `req/s` well below the
  prediction with zero 429s is the signature.
* **429s counted as failures.** The locustfile deliberately records them as
  successes and counts them separately, so the failure column stays meaningful.
