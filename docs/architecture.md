# System architecture

**Student:** Lê Thị Thanh Thúy
**Student ID:** 24110059
**Group:** Capstone
**Role:** Team Leader
**Project:** Serverless Online Multiple-Choice Exam Platform

---

## 1. What the system does

Students sit a multiple-choice exam in a browser. The paper is assembled on the
server, in a different order for every student. Answers are submitted once,
graded asynchronously, and results are published back to the student. Staff can
export the whole cohort's results as a CSV file.

The design target is the one the assignment sets: survive more than 200
concurrent simulated users with at most 10 concurrent Lambda instances, and
measure what happens when that cap binds.

## 2. Diagram

The rendered diagram is in `docs/diagrams/`: `architecture.svg` (source of
truth), `architecture.png` (for reports and slides) and `architecture.pdf`.
The Mermaid source below is kept so the diagram can be regenerated or edited.

```mermaid
flowchart TB
    subgraph client["Client"]
        B["Browser / Locust"]
    end

    subgraph edge["Edge"]
        AG["API Gateway REST<br/>stage limit 100 req/s, burst 200<br/>start, submit, results: 40 req/s, burst 5 each<br/>Lambda full: 429 SERVER_BUSY"]
    end

    subgraph compute["Lambda (LabRole, no VPC, no layers)"]
        FA["auth<br/>1769 MB, reserved 1"]
        FE["exams<br/>256 MB, reserved 1"]
        FS["submissions<br/>1024 MB, reserved 5"]
        FG["grading worker<br/>1024 MB, reserved 2"]
        FR["reports<br/>512 MB, reserved 1"]
    end

    subgraph data["Data"]
        TU[("users")]
        TE[("exams<br/>+ status-index")]
        TQ[("questions")]
        TS[("submissions<br/>+ userExam-index<br/>+ exam-index")]
        WEB[["S3 code bucket<br/>exam page, function zips<br/>private, AES256"]]
        S3[["S3 reports bucket<br/>private, AES256"]]
        SSM{{"SSM SecureString<br/>JWT signing key"}}
    end

    subgraph async["Asynchronous grading"]
        Q["SQS grading queue<br/>visibility 180s"]
        DLQ["SQS dead-letter queue<br/>maxReceiveCount 3"]
    end

    subgraph obs["Observability"]
        CW["CloudWatch<br/>logs, metrics, 12 alarms, dashboard"]
        SNS["SNS alerts topic"]
    end

    B -->|HTTPS| AG
    AG --> FA & FE & FS & FR
    AG -->|"GET /app, no Lambda"| WEB

    FA --> TU
    FA -.->|cold start| SSM
    FE --> TE & TQ & TU
    FS --> TE & TQ & TS & TU
    FS -->|SendMessage| Q
    Q -->|batch 100, ReportBatchItemFailures| FG
    Q -.->|after 3 failures| DLQ
    FG --> TS & TQ & TE
    FG -.->|permanent failure| SNS
    FR --> TS & TU & TE
    FR -->|PutObject + presigned URL| S3

    FA & FE & FS & FG & FR -.-> CW
    AG -.-> CW
    Q & DLQ -.-> CW
    CW -->|alarm| SNS
    SNS -->|email| B
```

## 3. Request flow, end to end

### Sitting an exam

1. `GET /app` returns the exam page, one HTML file that API Gateway reads from S3.
   `POST /auth/login` returns a signed JWT valid for one hour.
2. `POST /exams/{examId}/start` checks the exam is published and the attempt
   limit is not used up, then builds the paper. An attempt that ran out counts as
   used. The question order and the
   option order within each question are derived server-side from
   `HMAC-SHA256(secret, submissionId)`, so they are unique per attempt. Both
   permutations are stored on the submission record, and from then on the paper and
   the grading follow the stored ones.
3. The student answers. The page keeps the choices in the browser tab, so a reload
   loses nothing. Each answer is sent as a **displayed option position**,
   not an option index, because the client never learns the original indices.
4. `POST /exams/{examId}/submit` maps displayed positions back to original
   indices using the stored permutation, moves the submission from
   `in_progress` to `submitted` with a conditional update, and enqueues one SQS
   message. It returns `202 Accepted` immediately: grading is not on the
   request path. When the time is up the page submits by itself, at a random moment
   within ten seconds, because a whole class submitting in the same second would not
   fit into five instances.
5. The grading worker takes up to 100 submissions at a time from the queue, scores
   them against the answer key, and writes each result under
   `ConditionExpression: attribute_not_exists(gradedAt)`.
6. `GET /results/{submissionId}` returns `status: submitted` until the worker
   finishes, then the score and a review of every question, with the options in the
   order this student saw.

### Why grading is asynchronous

Grading is the one step whose cost grows with the size of the paper, and it is
the step a student does not need to wait for. Putting it behind a queue means:

* the submit request stays short and predictable, so a few instances serve far
  more students per second than they would if each request also graded;
* a grading failure is retried three times and then preserved in a dead-letter
  queue, instead of being lost inside a failed HTTP request;
* a burst of 500 simultaneous submissions becomes a queue that drains at the
  worker's pace rather than 500 requests competing for the same instances.

The cost is that results are eventually consistent from the student's point of
view, which is why `/results` is a poll with an explicit `status` field rather
than something that pretends to be synchronous. While papers keep coming, the wait is
about a second. A paper that arrives alone can wait up to 20 s for Lambda to look at the
quiet queue (`docs/load-test-plan.md`, section 7).

## 4. Design decisions and the alternatives rejected

| Decision | Alternative | Why this one |
|---|---|---|
| Self-implemented JWT (HS256, stdlib `hmac`) | Amazon Cognito | Required by the assignment. A side benefit is that the Lambda package needs no dependency, so it deploys as a 21 KB zip with no layer. |
| PBKDF2-HMAC-SHA256, 210,000 iterations | bcrypt | bcrypt is a C extension and would need a Lambda layer built for Amazon Linux 2023. PBKDF2 is in the standard library and meets the OWASP guidance. `src/common/passwords.py` supports both and uses bcrypt automatically if it is ever installed. |
| REST API | HTTP API | HTTP API is cheaper ($1.00 vs $3.50 per million) and can throttle single routes as well, but it cannot replace its own error responses. The REST API needs that to answer 429 when Lambda is full. The week 1 report gave throttling as the reason, which was wrong. Cost of the choice: `cost-estimation.md` section 5. |
| Page returned by API Gateway from a private bucket | S3 website, CloudFront, a sixth function | The page gets the address of the API, so no CORS, and opening it takes none of the 10 instances. An S3 website has no HTTPS and needs a public bucket. CloudFront would be one more service with an address of its own. A function would need an instance, and all ten are reserved. |
| Four DynamoDB tables | Single-table design | The access patterns are simple and mostly single-entity; `dynamodb-design.md` sets out the analysis. Four tables are also easier to explain one by one. |
| Plain CloudFormation | AWS SAM | SAM needs the SAM CLI and a packaging step. Plain CloudFormation deploys with the AWS CLI alone, which matters inside a time-limited Learner Lab session. |
| Email uniqueness via a guard item in a transaction | GSI on `email` | A GSI is eventually consistent, so a uniqueness check against one is a race. The guard item makes it atomic and gives login a strongly consistent single-key lookup. |
| Narrow GSI projections (`INCLUDE`) | `ProjectionType: ALL` | `ALL` would roughly double write cost, because every index mirrors the whole item. The submission record carries `questionOrder`, `optionOrders` and `review`, none of which any index query needs. |
| No VPC | Lambda in a private subnet | The functions only call AWS APIs over public endpoints. Putting them in a VPC would require a NAT Gateway, which costs about $32 per month and dwarfs the entire rest of the bill. |
| SSM SecureString for the signing key | CloudFormation `NoEcho` parameter | A `NoEcho` parameter still reaches the Lambda environment, where anyone with `lambda:GetFunctionConfiguration` can read it. The key is read from SSM at cold start and cached, and never appears in the template, the stack or git. |

## 5. Scaling behaviour, and the limit that binds

The Learner Lab allows "a maximum of 10 concurrent running Lambda execution
environment instances". The project reads that as 10 for the whole account and
divides them with `ReservedConcurrentExecutions`:

| Function | Instances | Why |
|---|---|---|
| submissions | 5 | start, submit and results: used by every student during the exam |
| grading | 2 | works through the queue at its own pace; SQS starts no more than 2 |
| auth, exams, reports | 1 each | used before and after the exam |

The single auth instance is the price of that split. A login takes 135 ms, so 200
students who log in within the same minute keep it busy 45% of the time, and about
as many first attempts are answered with `429 SERVER_BUSY` and have to be sent
again. The 1,050 accounts of the load test were created the same way: many attempts
were refused, no account was lost (`evidence/week3/after/07-seed-users.txt` and
`16-start-up.txt`).

Lambda does **not** queue behind reserved concurrency: a request that arrives when
all instances of the function are busy is refused at once. The system is therefore
a *loss* system, and the right model is Erlang-B, not a waiting queue.

This has a consequence that is easy to get wrong: refusals begin long before the
instances are busy all the time. Keeping them under 1% allows an average of 4.5
busy instances out of ten, and only 1.4 out of five. That is why the exam function
gets more memory than it needs: the shorter a request, the fewer instances are
busy.

A refused request must not look like a server error. API Gateway reports it as
`500` by default; the template turns it into `429 SERVER_BUSY` with `Retry-After`,
so a client knows that it can safely try again (`api-design.md`, section 4).

`load-tests/concurrency_model.py` computes both and simulates the load script. How
well it matches the measurements, and the measurements themselves, are in
`load-test-plan.md`, sections 3 and 7.

If the cap were lifted, the next limit would be the API Gateway stage throttle
(100 requests/s), and after that DynamoDB on-demand partition throughput.

## 6. Failure modes

| Failure | What happens | Where it is visible |
|---|---|---|
| Student double-clicks submit | First request wins the conditional update; the second gets `409 ALREADY_SUBMITTED`. Exactly one queue message. | `test_double_submit_is_rejected_and_grades_once` |
| Student reloads mid-exam | The page draws the same paper with the choices made so far. In another browser `/start` returns the same `submissionId` and the same question order, but the choices stay in the first one. | `test_reloading_keeps_the_paper_and_the_answers`, `test_reload_returns_the_same_paper` |
| Two starts arrive at the same moment, from two tabs or a double request | Both work out the same `submissionId`; a conditional write creates it once, and both get the same paper. | `test_two_starts_at_the_same_moment_are_one_attempt` |
| The connection breaks or the answer to a submit is lost | The page repeats the request every 2 to 5 seconds until it gets an answer. A repeated submit counts once. | `test_a_lost_connection_does_not_lose_the_paper`, `test_a_lost_reply_leads_to_the_score_too` |
| The token runs out during the exam | The page asks for the password and goes back to the same paper. The clock goes on. | `test_logging_in_again_returns_to_the_paper` |
| The answers are stored but SQS refuses the message | The next submit puts the paper into the queue again. | `test_a_paper_that_missed_the_queue_is_queued_by_the_next_submit` |
| SQS delivers a message twice | The second delivery sees `gradedAt` already set, logs it, and acknowledges. | `test_duplicate_delivery_is_idempotent` |
| One malformed message in a batch | Treated as a permanent failure, marked on the submission, SNS alert raised; the others are still graded. | `test_one_bad_message_does_not_fail_the_whole_batch` |
| DynamoDB throttles the grading write | Returned in `batchItemFailures`, redelivered, succeeds on retry. | `test_transient_failure_is_returned_for_redelivery` |
| Grading fails three times | Message moves to the DLQ; the `dlq-not-empty` alarm fires at a threshold of 1. | alarm `-dlq-not-empty` |
| Every instance of a function is busy | The request is refused with `429 SERVER_BUSY` and `Retry-After: 2`; nothing was executed, so sending it again is safe. | alarm `-submissions-throttled` |
| A function crashes or times out | The client gets the same `429 SERVER_BUSY`: API Gateway reports a crash and a full function as one type of error. | alarm `-lambda-errors`, for every function; `evidence/week3/after/alarm-fix/` |
| Worker cannot keep up | Queue backlog grows; the `grading-backlog` alarm fires when the oldest message passes 120 s. | alarm `-grading-backlog` |
| Password changed after a token was issued | `tokenVersion` no longer matches `tv`; the token is refused with `TOKEN_REVOKED`. | `test_token_is_revoked_when_token_version_changes` |
| Signing key rotated | Every existing token fails signature verification. Students log in again and go on with the same paper, because its orders are stored. | `test_a_new_signing_key_does_not_change_a_running_paper` |
| Exam time expires | The page submits by itself, also from a hidden tab. The server accepts a submission for another 60 seconds and flags it `late`; beyond that, `409 ATTEMPT_EXPIRED`, and the attempt is used up. | `test_a_tab_in_the_background_still_hands_in`, `test_expired_attempt_cannot_be_submitted` |
| The clock of the computer is wrong | The page goes by the time in the server's `Date` header. | `test_the_clock_is_the_one_of_the_server` |

## 7. What is deliberately not built

* No pages for staff. Exams are created with `scripts/create-exam.py`, results are
  exported through the API.
* No CORS preflight routes. The page has the same address as the API; see
  `api-design.md` section 5.
* No refresh tokens. A one-hour access token covers an exam sitting.
* No multi-region or backup strategy. Out of scope for a four-week project, and
  DynamoDB point-in-time recovery is left off to avoid the cost.
