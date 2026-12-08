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
| **Lambda concurrency** | Function instances executing at one instant. **Capped at 10.** | ≤ 10 |
| **Requests per second** | Throughput. | ~45 to ~75 |

1,000 simulated users is **not** 1,000 requests in flight. A student spends
about 5.5 s reading a 20-question paper and 5 to 15 s between attempts, against
roughly 64 ms of actual server work. So 1,000 users generate on the order of 70
requests per second, not 1,000.

## 2. Why Erlang-B and not a queueing model

Lambda reserved concurrency does **not queue**. A request arriving when all ten
instances are busy is rejected immediately with `429`. That makes this a *loss*
system, so the Erlang-B formula applies, not an M/M/c waiting model.

The practical consequence is counter-intuitive and is the key analytical finding
of this project: **throttling starts long before average utilisation reaches
100%.** With ten instances, holding losses under 1% permits only about 4.5
Erlangs of offered load, which is roughly 45% utilisation. The other 55% is not
waste — it is the headroom that absorbs the natural burstiness of arrivals.

A naive Little's law calculation (`throughput = concurrency / service time`)
gives 156 requests per second and about 680 users. That is a genuine upper bound
but it assumes perfectly smooth arrivals, so it is unreachable. Reporting it as
the capacity would overstate the system by roughly 2×.

## 3. Predicted capacity

From `load-tests/concurrency_model.py`, with a measured mean service time of
64 ms across the three endpoints:

| Throttle budget | Offered load | Utilisation | Requests/s | Sustainable users |
|---|---|---|---|---|
| ≤ 0.1% | 3.09 Erlangs | 30.9% | 48.3 | **210** |
| ≤ 1.0% | 4.46 Erlangs | 44.6% | 69.7 | **304** |
| ≤ 5.0% | 6.22 Erlangs | 62.2% | 97.1 | **423** |

Cross-checked with an independent discrete-event simulation (same script), which
models the instance pool, cold starts, the API Gateway token bucket and client
retries:

| Simulated users | req/s | accepted/s | Throttle % | Lambda 429 | API 429 | p50 ms | p95 ms | Peak concurrency |
|---|---|---|---|---|---|---|---|---|
| 100 | 22.4 | 22.4 | 0.00% | 0 | 0 | 40.6 | 108.7 | 9 |
| 200 | 44.1 | 44.1 | 0.07% | 9 | 0 | 40.5 | 108.6 | 10 |
| 300 | 61.2 | 61.0 | 0.43% | 79 | 0 | 40.5 | 108.4 | 10 |
| 400 | 73.5 | 72.8 | 0.95% | 210 | 0 | 40.5 | 108.2 | 10 |
| 500 | 74.0 | 72.4 | 2.15% | 343 | 134 | 40.5 | 108.5 | 10 |
| 1,000 | 79.8 | 73.6 | 7.82% | 370 | 1,503 | 40.9 | 108.6 | 10 |

The two methods agree: Erlang-B predicts 304 users at a 1% throttle budget, and
the simulation stays under 1% up to 400. Both are far from the 681 that Little's
law suggests.

### Predicted answer

> **With `ReservedConcurrentExecutions: 10`, the maximum sustainable load is
> roughly 300 to 400 concurrent students, delivering about 70 requests per
> second. Throttling first appears around 200 users, reaches 1% near 300 to 400,
> and becomes severe (8%) at 1,000, at which point the API Gateway stage
> throttle also begins rejecting requests.**

Three further predictions, each of which is a falsifiable check on the model:

* **p50 latency stays flat** at roughly 40 ms across all load levels, because
  Lambda rejects rather than queues. Client *wall-clock* time does rise, through
  retries. If measured p50 climbs with load instead, the model is wrong.
* **Peak `ConcurrentExecutions` never exceeds 10.** If CloudWatch shows 11, the
  reserved concurrency is not actually applied.
* **At 1,000 users most 429s come from API Gateway, not Lambda.** That is why
  both metrics must be fetched separately.

These are predictions. Section 7 is where the measured results go.

## 4. Procedure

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
function (reserved concurrency 5) would saturate first and the whole measurement
would describe password hashing rather than the submission path. Real students
also log in once and then sit the exam, so logging in inside the load loop would
not be realistic either. Accounts are seeded once, at concurrency 4, and the
tokens cached in `load-tests/tokens.json`.

### Step 2 — run the sweep

```bash
SWEEP=1 RUN_TIME=5m bash load-tests/run-load-test.sh
```

Runs 200, then 500, then 1,000 simulated users, five minutes each, with a
60-second cooldown so the grading queue drains between steps. Each run writes
CSV, an HTML report, a log, and a CloudWatch snapshot.

Single run instead:

```bash
USERS=300 SPAWN_RATE=30 RUN_TIME=5m bash load-tests/run-load-test.sh
```

**Cost:** about $0.17 for the full sweep (`docs/cost-estimation.md` section 5).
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

Replace the assumed service times in `ServiceModel` inside
`load-tests/concurrency_model.py` with the measured CloudWatch `Duration`, then
re-run it. If the refined model still disagrees with the measurement, something
in the system is not what the model assumes — and finding out what is the
interesting part of the exercise.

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

## 7. Measured results — to be completed

Run the sweep, then fill this in from `analyze_results.py --markdown`.

| Simulated users | Requests | req/s | Throttled (429) | Throttle rate | p50 ms | p95 ms | p99 ms | Failures |
|---|---|---|---|---|---|---|---|---|
| 200 | | | | | | | | |
| 500 | | | | | | | | |
| 1,000 | | | | | | | | |

CloudWatch, submissions function:

| Simulated users | Invocations | Throttles | Server throttle rate | Peak concurrency | Mean duration | p95 duration |
|---|---|---|---|---|---|---|
| 200 | | | | | | |
| 500 | | | | | | |
| 1,000 | | | | | | |

Grading pipeline:

| Simulated users | Messages queued | Worst backlog age | Dead letters | p95 submit-to-graded |
|---|---|---|---|---|
| 200 | | | | |
| 500 | | | | |
| 1,000 | | | | |

### Conclusion — to be written after measurement

Answer these four, in one or two sentences each:

1. What is the maximum sustainable concurrency within the limit of 10, and at
   what throttle rate?
2. Did measurement agree with the Erlang-B prediction of ~300 users? If not, by
   how much and what explains the gap?
3. Did p50 latency stay flat as predicted, confirming that reserved concurrency
   rejects rather than queues?
4. Did the grading queue keep up, or did a backlog build at 1,000 users?

## 8. Pitfalls

* **The lab session expires mid-test.** Credentials last hours; run the sweep
  early in a session.
* **`tokens.json` goes stale.** The JWTs last one hour. Re-seed before a long
  sweep, or 401s will swamp the results.
* **The attempt limit stops the test.** `maxAttempts: 1` means each seeded
  student can sit the exam once; the locustfile treats the resulting `409` as a
  completed task. For a long run, seed more students or create the exam with a
  higher `maxAttempts`.
* **Locust runs out of file descriptors.** 1,000 users on a laptop may need
  `ulimit -n 10000`.
* **Your own machine is the bottleneck.** If the client CPU saturates, you are
  measuring Locust rather than AWS. Watch client CPU; `req/s` well below the
  prediction with zero 429s is the signature.
* **429s counted as failures.** The locustfile deliberately records them as
  successes and counts them separately, so the failure column stays meaningful.
