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
concurrent simulated users while every Lambda function is capped at 10
concurrent executions, and measure what happens when that cap binds.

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
        AG["API Gateway REST<br/>stage throttle 100 rps, burst 200<br/>regional endpoint"]
    end

    subgraph compute["Lambda (LabRole, no VPC, no layers)"]
        FA["auth<br/>512 MB, reserved 5"]
        FE["exams<br/>256 MB, reserved 5"]
        FS["submissions<br/>256 MB, reserved 10"]
        FG["grading worker<br/>256 MB, reserved 5"]
        FR["reports<br/>512 MB, reserved 2"]
    end

    subgraph data["Data"]
        TU[("users")]
        TE[("exams<br/>+ status-index")]
        TQ[("questions")]
        TS[("submissions<br/>+ userExam-index<br/>+ exam-index")]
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

    FA --> TU
    FA -.->|cold start| SSM
    FE --> TE & TQ & TU
    FS --> TE & TQ & TS & TU
    FS -->|SendMessage| Q
    Q -->|batch 10, ReportBatchItemFailures| FG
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

1. `POST /auth/login` returns a signed JWT valid for one hour.
2. `POST /exams/{examId}/start` checks the exam is published and the attempt
   limit is not used up, then builds the paper. The question order and the
   option order within each question are derived server-side from
   `HMAC-SHA256(secret, submissionId)`, so they are reproducible and unique per
   attempt. Both permutations are also stored on the submission record.
3. The student answers. Each answer is sent as a **displayed option position**,
   not an option index, because the client never learns the original indices.
4. `POST /exams/{examId}/submit` maps displayed positions back to original
   indices using the stored permutation, moves the submission from
   `in_progress` to `submitted` with a conditional update, and enqueues one SQS
   message. It returns `202 Accepted` immediately: grading is not on the
   request path.
5. The grading worker consumes the queue in batches of ten, scores against the
   answer key, and writes the result under
   `ConditionExpression: attribute_not_exists(gradedAt)`.
6. `GET /results/{submissionId}` returns `status: submitted` until the worker
   finishes, then the score and a per-question review.

### Why grading is asynchronous

Grading is the one step whose cost grows with the size of the paper, and it is
the step a student does not need to wait for. Putting it behind a queue means:

* the submit request stays short and predictable, so the reserved concurrency
  of 10 serves far more students per second than it would if each request also
  graded;
* a grading failure is retried three times and then preserved in a dead-letter
  queue, instead of being lost inside a failed HTTP request;
* a burst of 500 simultaneous submissions becomes a queue that drains at the
  worker's pace rather than 500 requests competing for the same ten slots.

The cost is that results are eventually consistent from the student's point of
view, which is why `/results` is a poll with an explicit `status` field rather
than something that pretends to be synchronous.

## 4. Design decisions and the alternatives rejected

| Decision | Alternative | Why this one |
|---|---|---|
| Self-implemented JWT (HS256, stdlib `hmac`) | Amazon Cognito | Required by the assignment. A side benefit is that the Lambda package needs no dependency, so it deploys as a 21 KB zip with no layer. |
| PBKDF2-HMAC-SHA256, 210,000 iterations | bcrypt | bcrypt is a C extension and would need a Lambda layer built for Amazon Linux 2023. PBKDF2 is in the standard library and meets the OWASP guidance. `src/common/passwords.py` supports both and uses bcrypt automatically if it is ever installed. |
| REST API | HTTP API | HTTP API is cheaper ($1.00 vs $3.50 per million), but request throttling is a REST stage feature and the assignment requires throttling. Documented as a cost trade-off in `cost-estimation.md`. |
| Four DynamoDB tables | Single-table design | The access patterns are simple and mostly single-entity; `dynamodb-design.md` sets out the analysis. Four tables are also far easier to defend line by line in an oral exam. |
| Plain CloudFormation | AWS SAM | SAM needs the SAM CLI and a packaging step. Plain CloudFormation deploys with the AWS CLI alone, which matters inside a time-limited Learner Lab session. |
| Email uniqueness via a guard item in a transaction | GSI on `email` | A GSI is eventually consistent, so a uniqueness check against one is a race. The guard item makes it atomic and gives login a strongly consistent single-key lookup. |
| Narrow GSI projections (`INCLUDE`) | `ProjectionType: ALL` | `ALL` would roughly double write cost, because every index mirrors the whole item. The submission record carries `questionOrder`, `optionOrders` and `review`, none of which any index query needs. |
| No VPC | Lambda in a private subnet | The functions only call AWS APIs over public endpoints. Putting them in a VPC would require a NAT Gateway, which costs about $32 per month and dwarfs the entire rest of the bill. |
| SSM SecureString for the signing key | CloudFormation `NoEcho` parameter | A `NoEcho` parameter still reaches the Lambda environment, where anyone with `lambda:GetFunctionConfiguration` can read it. The key is read from SSM at cold start and cached, and never appears in the template, the stack or git. |

## 5. Scaling behaviour, and the limit that binds

With `ReservedConcurrentExecutions: 10`, the submission function can run at most
ten instances at once. Lambda does **not** queue behind reserved concurrency: a
request that arrives when all ten are busy is rejected immediately with `429`.
The system is therefore a *loss* system, and the right model is Erlang-B, not a
waiting queue.

This has a consequence that is easy to get wrong: throttling begins long before
average utilisation reaches 100%. Keeping losses under 1% with ten instances
allows only about 4.5 Erlangs of offered load, which is roughly 45% utilisation.

`load-tests/concurrency_model.py` computes this and cross-checks it with a
discrete-event simulation. Both methods agree on roughly **300 to 400
simultaneous students** before throttling becomes material. Full numbers and
the method are in `load-test-plan.md`.

If the cap were lifted, the next limit would be the API Gateway stage throttle
(100 rps), and after that DynamoDB on-demand partition throughput. Neither is
reached at this scale.

## 6. Failure modes

| Failure | What happens | Where it is visible |
|---|---|---|
| Student double-clicks submit | First request wins the conditional update; the second gets `409 ALREADY_SUBMITTED`. Exactly one queue message. | `test_double_submit_is_rejected_and_grades_once` |
| Student reloads mid-exam | `/start` returns the same `submissionId` and the same question order. | `test_reload_returns_the_same_paper` |
| SQS delivers a message twice | The second delivery sees `gradedAt` already set, logs it, and acknowledges. | `test_duplicate_delivery_is_idempotent` |
| One malformed message in a batch of ten | Treated as a permanent failure, marked on the submission, SNS alert raised; the other nine still grade. | `test_one_bad_message_does_not_fail_the_whole_batch` |
| DynamoDB throttles the grading write | Returned in `batchItemFailures`, redelivered, succeeds on retry. | `test_transient_failure_is_returned_for_redelivery` |
| Grading fails three times | Message moves to the DLQ; the `dlq-not-empty` alarm fires at a threshold of 1. | alarm `-dlq-not-empty` |
| Worker cannot keep up | Queue backlog grows; the `grading-backlog` alarm fires when the oldest message passes 120 s. | alarm `-grading-backlog` |
| Password changed after a token was issued | `tokenVersion` no longer matches `tv`; the token is refused with `TOKEN_REVOKED`. | `test_token_is_revoked_when_token_version_changes` |
| Signing key rotated | Every existing token fails signature verification. Students re-login. Question orders stay correct because the permutations are stored, not only derived. | by design |
| Exam time expires | Submission inside a 60-second grace window is accepted and flagged `late`; beyond that, `409 ATTEMPT_EXPIRED`. | `test_expired_attempt_cannot_be_submitted` |

## 7. What is deliberately not built in Week 1

* No front-end. The API is exercised with curl, the integration tests and Locust.
* No CORS preflight routes. They are not needed by a non-browser client, and
  adding them means a MOCK integration per path. This is the first thing to add
  before a browser demo; see `api-design.md`.
* No refresh tokens. A one-hour access token covers an exam sitting.
* No admin UI; exams are created through the API.
* No multi-region or backup strategy. Out of scope for a four-week project, and
  DynamoDB point-in-time recovery is left off to avoid the cost.
