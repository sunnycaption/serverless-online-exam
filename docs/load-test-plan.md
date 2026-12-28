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
| **Requests per second** | Throughput. | 11 to 57 |

1,000 simulated users is **not** 1,000 requests in flight. The script waits 5 to
15 s between every two steps, so one pass over a paper takes about 56 s and sends
three requests. 1,000 users therefore send about 53 requests per second, and more if
they have to ask for their results several times.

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
| 2026-12-17, 200 users, 1 attempt | 5,220 / 5,249 | -0.6% | 250 / 250 |
| 2026-12-23, first run, 200 users, 10 attempts | 3,320 / 3,330 | -0.3% | 1,031 / 1,013 |
| first run, 500 users | 8,551 / 8,383 | +2.0% | 2,503 / 2,557 |
| first run, 1,000 users | 17,963 / 17,183 | +4.5% | 4,462 / 4,768 |
| third run, 200 users, new instances | 3,336 / 3,321 | +0.5% | 1,033 / 1,024 |
| third run, 200 users, warm | 3,375 / 3,287 | +2.7% | 1,047 / 1,024 |
| third run, 500 users | 8,385 / 8,347 | +0.5% | 2,558 / 2,558 |
| third run, 1,000 users | 17,277 / 17,088 | +1.1% | 4,898 / 4,917 |
| 2026-12-28, 200 users, warm, 249 accounts instead of 1,050 | 3,363 / 3,336 | +0.8% | 1,028 / 1,016 |

The second run is missing because its grading queue was the bottleneck, and the model does
not know that queue (section 7).

**Correction.** The week 1 model predicted 13,224 requests for 200 users. It left
out the wait between the steps of one pass, so it assumed 22 s per pass instead of
56 s. The week 2 report explained the gap with "one attempt per student". That was
wrong: with ten attempts the count fell further, from 5,249 to 3,330, because a
student with no attempt left keeps asking every 10 s.

Erlang-B gives the right order of magnitude, but too few refusals: 0.64% at 1,000 users
once everybody has started, where 1.73% was measured. Section 7 works out what that means
for the load the system sustains.

**What the model cannot predict** is the split between the two kinds of refusal.
AWS applies route limits on a best-effort basis, and the model applies them exactly.

**Two predictions, committed before the runs.** For the second run of 23 December
(`evidence/week3/after/run2/model-prediction.json`) the model got the number of requests
right within 0.7% at 200 and 500 users, and two other things wrong:

* p95 latency: 142 ms predicted, 200 to 210 ms measured. The model ignored that the first
  request of every user opens a new connection, which takes 127 ms longer
  (`evidence/week3/after/20-new-connection.txt`). At 200 users these are 6% of all requests,
  so the p95 falls among them.
* 1,000 users: 18,977 requests predicted, 26,027 measured. The model has no grading queue,
  and that queue was the bottleneck (section 7).

The connection time was then added to the model. For the third run
(`evidence/week3/after/model-prediction.json`) it got the requests right within 2.7%, the
papers within 2.2% and the sum of all 429s within 12%. It was wrong about who refuses: at
200 users it expected 150 refusals from the route limits and next to none from Lambda.
In fact the route limits let everything through and Lambda refused all 142, because AWS
does not enforce a burst of 5 exactly.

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

**Cost:** $0.22 to $0.26 for each sweep on 2026-12-23 (`docs/cost-estimation.md`
section 5).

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

- Locust HTML report (`load-tests/results/u<N>-*.html`)
- CloudWatch dashboard screenshot showing `Throttles` and `ConcurrentExecutions`, with Account ID, region and time visible
- Queue `ApproximateAgeOfOldestMessage` chart
- Alarm state history showing `submissions-throttled` moving to ALARM
- The SNS alert email received during the run
- `analyze_results.py` output
- `fetch_cloudwatch.py` JSON snapshot

The alarm firing and the email arriving are what demonstrate advanced
requirement 2, so they belong in the same evidence bundle as the load test.

## 7. Measured results

### 2026-12-23, first run: 10 instances for the exam function, 256 MB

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
6. All functions together reached 15 instances at 1,000 users, 5 more than the lab allows
   (`evidence/week3/after/15-lambda-peak-all-functions.txt`).
7. At 1,000 users `stats.csv` counts 5,017 submits but only 4,768 papers. The others
   were 65 times 500, 9 times 429 and 175 times 409 "already submitted": every pass
   takes the next of 1,050 accounts, so two users sometimes hold the same one. API
   Gateway agrees: 2,058 4XX = 1,882 + 175 + 1 from preparing the exam.

### 2026-12-23, second run: 5 instances with 1,024 MB, 2 for grading

A full Lambda now answers 429. The exam function has half the instances and four times
the memory, and the grading function 2 instances instead of 5, so that all functions
together stay within 10. The load script sends a refused submit again. "New" means that
every instance had just been replaced, "warm" that 40 requests had started them before
the run. Files: `evidence/week3/after/run2/`.

| Simulated users | Requests | 429 from route limits | 429, Lambda full | HTTP 500 | Papers | Oldest message |
|---|---|---|---|---|---|---|
| 200, new | 3,338 | 4 | 137 | 0 | 1,033 | 4 s |
| 200, warm | 3,332 | 9 | 131 | 0 | 1,034 | 5 s |
| 500, warm | 8,564 | 506 | 134 | 0 | 2,541 | 8 s |
| 1,000, warm | 26,027 | 13,179 | 259 | 0 | 3,450 | 45 s |

The 500s were gone, but at 1,000 users **the grading function had become the bottleneck**.
Its two instances started at most 73 batches of 10 papers a minute while up to 968 papers
came in. The queue grew, the students asked for their results again and again, and the
`results` route refused 10,752 of those requests. A student starts the next paper only
after the result of the last one, so 28% fewer papers were handed in than in the first run.

Almost half of the time was waiting: a batch took 0.93 s to grade, and an instance waited
another 0.7 to 0.9 s until it received the next one, however long the queue was. The
function now takes up to 100 papers per batch, which leaves fewer waits, and has 1,024 MB,
which makes each paper faster.

### 2026-12-23, third run: 1,024 MB and batches of 100 for grading

The route limits also went up, from 20 to 40 requests per second, because a request takes
24 ms now instead of 77. Files: `evidence/week3/after/`. `python
load-tests/analyze_results.py evidence/week3/after` prints the same figures without AWS.

| Simulated users | Requests | req/s | 429 from route limits | 429, Lambda full | HTTP 500 | Papers lost | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|---|
| 200, new | 3,321 | 11.1 | 0 | 142 | 0 | 0 | 110 | 200 | 230 |
| 200, warm | 3,287 | 11.0 | 0 | 135 | 0 | 0 | 110 | 210 | 240 |
| 500, warm | 8,347 | 27.8 | 127 | 347 | 0 | 0 | 110 | 210 | 240 |
| 1,000, warm | 17,088 | 57.0 | 1,056 | 521 | 0 | 0 | 100 | 220 | 310 |

CloudWatch, exam function; "all" counts every function of the account:

| Simulated users | Invocations | Throttles | Server throttle rate | Peak concurrency | Peak, all | Mean duration | p95 duration |
|---|---|---|---|---|---|---|---|
| 200, new | 3,180 | 142 | 4.3% | 5 | 5 | 24 ms | 39 ms |
| 200, warm | 3,154 | 135 | 4.1% | 5 | 5 | 23 ms | 35 ms |
| 500, warm | 7,877 | 347 | 4.2% | 5 | 6 | 24 ms | 38 ms |
| 1,000, warm | 15,517 | 534 | 3.3% | 5 | 7 | 22 ms | 32 ms |

Grading:

| Simulated users | Papers | Submitted to graded, p50 / p95 / max | Oldest message | Dead letters |
|---|---|---|---|---|
| 200, new | 1,024 | 1 / 3 / 13 s | 1 s | 0 |
| 200, warm | 1,024 | 1 / 2 / 7 s | 1 s | 0 |
| 500, warm | 2,559 | 1 / 2 / 11 s | 1 s | 0 |
| 1,000, warm | 4,918 | 1 / 1 / 3 s | 1 s | 0 |

What it showed:

1. **No client received a 500 and no paper was lost.** Every request Lambda refused reached
   the client as `429 SERVER_BUSY`: 142 and 142, 135 and 135, 347 and 347. At 1,000 users
   AWS counts 13 more than Locust. Requests that are still under way when Locust stops are
   missing in its figures, and Lambda refused 16 in that minute.
2. **Grading keeps up** with up to 1,061 papers a minute. A paper takes 22 ms instead of 93.
   95% were graded within 1 to 3 s of being handed in, and the oldest message CloudWatch saw
   in the queue was 1 s old. A few papers took longer, 13 s at most. They waited for Lambda
   to fetch them, not for the function: its longest call took 0.6 s, and while the two
   slowest papers waited, Lambda took nothing from the queue for 11.6 s
   (`evidence/week3/after/22-slow-grading.txt`). They were the last of a wave, and nobody
   else handed in during that time. On such a quiet queue Lambda can wait up to 20 s (see 28
   December). At 1,000 users, with papers coming in all the time, none took longer than 3 s.
3. **Most refusals fall into the first minute**, when Locust lets a tenth of the users start
   in each of ten seconds: 20 to 42% of the requests of that minute. Starting the instances
   beforehand changes little (142 refusals with new instances, 135 with warm ones), because
   20 requests at once do not fit into 5 instances however warm they are.
4. **The sustainable load is about 800 users** who start the next paper right after the last,
   or a little over 40 requests per second. Minutes 2 to 5 of each level:

   | Simulated users | req/s | Refused by Lambda | Refused by route limits | Erlang-B |
   |---|---|---|---|---|
   | 200 | 10.8 | 0 | 0 | 0.00% |
   | 500 | 26.7 | 0.19% | 0 | 0.05% |
   | 1,000 | 54.9 | 1.73% | 0.89% | 0.64% |

   With Lambda's `Duration` as the service time, Erlang-B allows 59 requests per second and
   1,100 users at 1% refusals. That is too optimistic. The measured shares fit if a request
   keeps its instance 7 to 9 ms longer than `Duration` says, and the first run fits as well
   (1.08% at 1,000 users with 10 instances: 7 ms). What the instance does in that time was
   not measured. Counting it in, 1% is reached at 41 to 47 requests per second, which is 760
   to 880 users. On average 1.4 of the 5 instances are then busy.

### 2026-12-28: 200 users on the system built from nothing

The system had just been deleted and deployed again. The load came from CloudShell in
us-east-1, next to the API. On 23 December it came from the lab's terminal in us-west-2 (the
bill of that day lists S3 traffic between the two regions). Files: `evidence/week4/`.

| Simulated users | Requests | req/s | 429 from route limits | 429, Lambda full | HTTP 500 | Papers lost | p50 ms | p95 ms | p99 ms |
|---|---|---|---|---|---|---|---|---|---|
| 200, warm | 3,336 | 11.1 | 0 | 148 | 0 | 0 | 48 | 60 | 95 |

| Simulated users | Invocations | Throttles | Server throttle rate | Peak concurrency | Mean duration | p95 duration | Papers | Submitted to graded, p50 / p95 / max | Dead letters |
|---|---|---|---|---|---|---|---|---|---|
| 200, warm | 3,188 | 148 | 4.4% | 5 | 25 ms | 35 ms | 1,016 | 1 / 3 / 19 s | 0 |

1. **The rebuilt system behaves like the old one.** Lambda refused 148 requests, all in the
   first minute; on 23 December it was 135. The latency that API Gateway measures itself is the
   same, p95 57.5 ms and 57.1 ms.
2. **The client waited less only because it was closer**, 48 ms instead of 110 ms in the median.
3. **A paper that arrives alone waits longer than one in a crowd.** Later that day one student
   handed in a paper on the exam page while nobody else did, and saw the mark after 28 s
   (`evidence/week4/23-one-paper-alone.txt`): 20.2 s in the queue, 0.4 s until a new instance
   had started, 0.1 s of grading, 7.4 s until the page asked again. AWS
   [documents the first part](https://docs.aws.amazon.com/lambda/latest/dg/with-sqs.html): with
   a batching window, Lambda can leave a queue with very little traffic alone for up to 20 s,
   even if the window is shorter. The window of 1 s is there because more than 10 papers per
   batch [require one](https://docs.aws.amazon.com/lambda/latest/api/API_CreateEventSourceMapping.html),
   and batches of 10 could not keep up with 1,000 users (second run). In an exam the papers
   arrive together, so the batches stay. The 19 s above fit the same explanation.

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
