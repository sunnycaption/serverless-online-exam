# API design

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

Base URL: `https://{restApiId}.execute-api.{region}.amazonaws.com/{stage}`

---

## 1. Endpoints

| Method | Path | Auth | Lambda | Success |
|---|---|---|---|---|
| POST | `/auth/register` | public | auth | 201 |
| POST | `/auth/login` | public | auth | 200 |
| GET | `/exams` | student | exams | 200 |
| GET | `/exams/{examId}` | student | exams | 200 |
| POST | `/exams` | **admin** | exams | 201 |
| POST | `/exams/{examId}/questions` | **admin** | exams | 201 |
| POST | `/exams/{examId}/status` | **admin** | exams | 200 |
| POST | `/exams/{examId}/start` | student | submissions | 200 |
| POST | `/exams/{examId}/submit` | student | submissions | 202 |
| GET | `/results/{submissionId}` | owner or admin | submissions | 200 |
| POST | `/reports/exams/{examId}/export` | **admin** | reports | 200 |
| GET | `/reports/exams/{examId}/stats` | **admin** | reports | 200 |
| GET | `/app` | public | none | 200, the exam page as HTML |

Only the page and the two `/auth` routes are public. `infra/validate_template.py`
checks that the first twelve lines and the routes registered in the handlers match
exactly, in both directions, so a route can neither be exposed without an
implementation nor implemented without being reachable.

`/app` has no function. API Gateway reads the page from the private code bucket and
returns it, and the validator accepts no other target for this route. If S3 does not
return the page, the answer is a `502` with the code `PAGE_UNAVAILABLE`.

## 2. Conventions

**Authentication.** `Authorization: Bearer <jwt>`. The header name is matched
case-insensitively, because API Gateway does not normalise header casing.

**Errors.** Every error has the same shape, with a stable machine-readable code:

```json
{ "error": { "code": "VALIDATION_ERROR", "message": "Field 'email' has an invalid format" },
  "requestId": "c1a2..." }
```

`requestId` is the Lambda request id, so a student reporting a problem gives you
the exact CloudWatch log entry.

**Status codes.** 200 ok; 201 created; 202 accepted (submitted, grading queued);
400 validation; 401 authentication; 403 authorisation; 404 not found;
409 conflict (already submitted, expired, not published); 413 body too large;
429 rate limited or attempt limit; 500 internal.

A `409` is used wherever the request was well-formed and authorised but the
resource was in the wrong state. That distinction matters to the client: a 400
means "fix your request", a 409 means "the world is not as you assumed".

**Security headers** on every response, the page included: `X-Content-Type-Options: nosniff`,
`X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`,
`Strict-Transport-Security`.

`Cache-Control: no-store` is not decoration. Exam papers and results must never
be cached by a browser or an intermediary.

## 3. Request and response examples

### `POST /auth/register`

```json
{ "email": "thuy@example.com", "password": "Str0ng!pass",
  "fullName": "Lê Thị Thanh Thúy", "role": "student" }
```

`201`:

```json
{ "userId": "u_8f3c...", "email": "thuy@example.com",
  "fullName": "Lê Thị Thanh Thúy", "role": "student",
  "createdAt": "2026-12-09T03:14:07Z" }
```

Password rules: 8 to 128 characters, and at least three of lowercase,
uppercase, digit, symbol. Unknown fields are rejected, so a client cannot
smuggle in `tokenVersion` or `status`.

`409 EMAIL_TAKEN` if the address is already registered, including differing only
in case.

### `POST /auth/login`

`200`:

```json
{ "accessToken": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
  "tokenType": "Bearer", "expiresIn": 3600,
  "user": { "userId": "u_8f3c...", "email": "thuy@example.com",
            "fullName": "Lê Thị Thanh Thúy", "role": "student" } }
```

A wrong password and an unregistered address return an **identical**
`401 INVALID_CREDENTIALS`, and both spend the same CPU time hashing, so the
endpoint cannot be used to enumerate accounts. After 5 failures the account is
locked for 15 minutes and returns `429 ACCOUNT_LOCKED` with `retryAfterSeconds`.

### `POST /exams/{examId}/start`

No body. `200`:

```json
{ "submissionId": "sub_2b91...", "resumed": false,
  "startedAt": "2026-12-09T03:20:00Z", "expiresAt": "2026-12-09T03:50:00Z",
  "durationMinutes": 30,
  "questions": [
    { "questionId": "q_77ab...", "text": "Which AWS service runs code without servers?",
      "options": ["Amazon EC2", "AWS Lambda", "AWS Batch", "Amazon ECS"], "points": 2 }
  ] }
```

Three things to notice:

* there is no `answerIndex` anywhere, and the function that serves this never
  loads it from DynamoDB;
* `options` is in this attempt's own shuffled order, so option positions are not
  comparable between students;
* calling it again during the same attempt returns `resumed: true` with the same
  `submissionId` and the same ordering, so a browser refresh is safe. The same goes
  for two calls at the same moment. A question added to the exam later is not part
  of a paper that is already running.

`409 EXAM_NOT_PUBLISHED`, `409 NO_QUESTIONS`, `429 ATTEMPT_LIMIT_REACHED`.

An attempt counts from its start, also when its time runs out without a submit.
Otherwise opening the paper and waiting would bring a new one every time. Only an
attempt that could not be graded is given back. If the student has handed in a paper
before, the 429 names the newest one, so that a client can open its score:

```json
{ "error": { "code": "ATTEMPT_LIMIT_REACHED",
             "message": "Attempt limit reached for this exam",
             "details": { "maxAttempts": 1, "submissionId": "sub_2b91..." } } }
```

### `POST /exams/{examId}/submit`

```json
{ "submissionId": "sub_2b91...",
  "answers": { "q_77ab...": 1, "q_9c02...": 0, "q_4d81...": null } }
```

The value is the **displayed position** the student clicked, 0-based within the
options as they were served. `null` means unanswered and scores zero. The server
maps positions back to original indices with the stored permutation.

`submissionId` is optional and says which paper the answers belong to. Without it the
server takes the student's newest attempt. The page always sends it, because a tab
that slept past the end of one attempt must not hand in the next one with the old
answers. The server compares the owner of the attempt with the authenticated identity:
the id of another student's paper gets the same `409 NO_ACTIVE_ATTEMPT` as an unknown one.

`202`:

```json
{ "submissionId": "sub_2b91...", "status": "queued_for_grading",
  "answeredCount": 18, "ignoredAnswers": 0, "late": false,
  "resultUrl": "/results/sub_2b91..." }
```

`ignoredAnswers` counts answers for questions that were never served to this
attempt, or positions outside the served range. They are discarded rather than
treated as errors, so a buggy client cannot make a valid submission fail, but
the count is reported so the behaviour is visible.

`409 ALREADY_SUBMITTED`, `409 NO_ACTIVE_ATTEMPT`, `409 ATTEMPT_EXPIRED`.

Sending the same submit twice is safe. If the answers were stored but SQS did not take
the message, the second request is answered with `ALREADY_SUBMITTED` as well, and it puts
the paper into the queue again.

### `GET /results/{submissionId}`

Before grading finishes:

```json
{ "submissionId": "sub_2b91...", "examId": "ex_5a7f...", "status": "submitted",
  "startedAt": "...", "submittedAt": "...",
  "message": "Grading is still in progress. Poll this endpoint again." }
```

No score, no review, and above all no `correctIndex`: the answer key is not
disclosed before grading completes. After grading:

```json
{ "submissionId": "sub_2b91...", "status": "graded",
  "score": 85.0, "correctCount": 17, "questionCount": 20,
  "earnedPoints": 17, "totalPoints": 20, "passed": true,
  "gradedAt": "2026-12-09T03:50:12Z",
  "review": [ { "questionId": "q_77ab...", "status": "correct",
                "text": "Which AWS service runs code without servers?",
                "options": ["Amazon EC2", "AWS Lambda", "AWS Batch", "Amazon ECS"],
                "chosenIndex": 1, "correctIndex": 1,
                "points": 2, "maxPoints": 2, "explanation": "..." } ] }
```

`options`, `chosenIndex` and `correctIndex` follow the order in which this student saw
the options, not the order of the author.

`403 NOT_YOUR_SUBMISSION` for another student's result. 403 rather than 404 is
deliberate: the caller is authenticated and submission ids are opaque random
values, so there is nothing to enumerate, and the honest status is more useful.

### `POST /reports/exams/{examId}/export`

`200`:

```json
{ "examId": "ex_5a7f...", "rows": 212,
  "s3Bucket": "serverless-online-exam-dev-reports-123456789012",
  "s3Key": "reports/dev/ex_5a7f.../results-2026-12-09T04-10-00Z.csv",
  "downloadUrl": "https://...X-Amz-Expires=900",
  "expiresInSeconds": 900,
  "summary": { "graded": 212, "averageScore": 71.4, "passed": 168, "passRate": 79.25 } }
```

The bucket blocks all public access, so the file is handed over as a presigned
URL valid for 15 minutes rather than by making the object readable. The CSV is
written with a UTF-8 BOM so that Excel opens Vietnamese names correctly instead
of showing mojibake.

## 4. Throttling

Two limits refuse work, and both answer `429`:

| Who refuses | Limit | Body | Metric |
|---|---|---|---|
| API Gateway | request *rate*: the stage limit, and tighter limits on start, submit and results | `{"message":"Too Many Requests"}` | `4XXError` |
| Lambda | *simultaneous executions*: the function's reserved concurrency | `{"error":{"code":"SERVER_BUSY", ...}}` with `Retry-After: 2` | Lambda `Throttles` |

A client should treat both the same way: wait, then send the same request again.
Nothing was executed, so repeating it is safe. `429 ATTEMPT_LIMIT_REACHED` and
`429 ACCOUNT_LOCKED` are different: they come from the application, and retrying
does not help.

**Why `SERVER_BUSY` needs configuration.** Lambda refuses with its own 429, but API
Gateway reports a refused integration as `500 Internal server error`. The gateway
response `INTEGRATION_FAILURE` in the template turns it back into a 429. AWS does not
document which type applies. The first deployment used `API_CONFIGURATION_ERROR`, still
answered 500, and the reply itself named the right type
(`evidence/week3/after/wrong-response-type/04-burst.txt`).

**What that choice costs.** A function that crashes or times out has the same type. Its
callers used to get a 502 and now get `429 SERVER_BUSY`. A gateway response has one
fixed status per type and
[no conditions](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-gatewayResponse-definition.html),
so the API cannot tell the two apart. The alarm `-lambda-errors` does: it covers every
function and fires on the first unhandled error
(`evidence/week3/after/alarm-fix/04-crashed-function.txt`). It looks back five minutes, and
went back to OK ten minutes after the test (`05-alarm-history.txt`).
With a window of one minute it missed the crash test of 17:39 UTC, most likely because
that error reached CloudWatch after the minute had been judged. Errors that the code
catches are not affected, the function answers those itself.

**CloudWatch still says 5XX.** API Gateway counts a full Lambda in its `5XXError` metric
although the client receives a 429, so the alarm `-api-5xx` fires as well. To see what
clients really received, look at Locust's `_failures.csv` and at the replies in
`04-burst.txt`.

Any other error of API Gateway itself keeps its status and names its type in the same
format, for example `{"error":{"code":"INTEGRATION_TIMEOUT", ...}}` with a 504.

**Why the route limits are not enough.** AWS applies them on a best-effort basis.
In the 200-user run of 2026-12-23, 20 simultaneous requests passed a burst limit
of 3. They reduce the load on Lambda; the gateway response is what guarantees that
the client never sees overload as a server error.

`load-tests/fetch_cloudwatch.py` reads both metrics.

## 5. Known gaps

* **No CORS.** The page has the same address as the API, so its requests need none.
  A front end on another address would: API Gateway has no `OPTIONS` route, and a
  browser's preflight gets 403. It would take an `OPTIONS` operation per path with a
  MOCK integration returning `Access-Control-Allow-Origin`, `-Headers` and `-Methods`.
* **No refresh tokens.** A one-hour token outlives a 30-minute exam.
* **No pagination on `/exams`.** Capped at 100 via `?limit`, no cursor.
* **No request validation models in API Gateway.** All validation happens in
  Lambda. Moving the obvious shape checks into API Gateway request models would
  reject malformed bodies before a function is billed.
