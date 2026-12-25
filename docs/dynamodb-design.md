# DynamoDB data model

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

---

## 1. Access patterns first

The table design follows from the queries the application actually makes.
Listing them first is what justifies the choice; working the other way round is
how single-table designs end up with indexes nobody queries.

| # | Access pattern | Frequency | Served by |
|---|---|---|---|
| A1 | Authenticate a request: fetch a user by `userId` | Every protected request | `users` GetItem on the key |
| A2 | Log in: find a user by email address | Once per exam sitting | `users` GetItem on `EMAIL#<address>` guard item |
| A3 | Register: create a user, rejecting duplicate emails atomically | Rare | `users` TransactWriteItems, two conditional puts |
| A4 | List exams with a given status, newest first | Moderate | `exams` GSI `status-index` |
| A5 | Fetch one exam's metadata | Every `/start` | `exams` GetItem |
| A6 | Fetch every question for an exam, without the answer key | Every `/start`, and once per graded result | `questions` Query on `examId` + `ProjectionExpression` |
| A7 | Fetch every question for an exam, with the answer key | Once per exam and grading batch | `questions` Query on `examId` |
| A8 | Find this student's attempts at this exam | Every `/start` and `/submit` | `submissions` GSI `userExam-index` |
| A9 | Fetch one submission in full, consistently | Every `/submit`, `/results`, grading, and a `/start` that goes on with a running attempt | `submissions` GetItem, `ConsistentRead` |
| A10 | List every finished submission for an exam | CSV export, stats | `submissions` GSI `exam-index` |
| A11 | Resolve names and emails for an export | CSV export | `users` BatchGetItem, up to 100 keys per call |

Note what is absent: no pattern needs a join across entities in one query, and
no pattern needs to scan. That is the observation that decides the next section.

## 2. Four tables, not one

A single-table design is the right default when the application needs to fetch
heterogeneous related items in one query. Nothing in the table above does. The
closest case is the CSV export, which needs submissions plus student names, and
that is solved with one `BatchGetItem` of up to 100 keys.

Against that, four tables give:

* different key shapes where the entities genuinely differ: `questions` is
  naturally `examId` + `questionId`, which makes "fetch a whole paper" one
  `Query` with no overloaded attribute names;
* independent TTL. Only `submissions` expires, and TTL is a table-level setting;
* far simpler `ProjectionExpression` work, which is what keeps the answer key
  out of the student-facing code path;
* a model that can be explained attribute by attribute.

The honest cost: adding a cross-entity access pattern later would mean either a
new index or a second round trip. Given the scope is fixed at four weeks, that
trade is worth taking. There is one place where the single-table idea is
actually used, inside `users`: the `EMAIL#<address>` guard item lives in the
same table as the user record precisely so that the two can be written in one
transaction.

## 3. Tables

### 3.1 `users`

| Attribute | Type | Notes |
|---|---|---|
| `userId` (PK) | S | `u_<uuid4hex>`, or `EMAIL#<address>` for a guard item |
| `email` | S | lowercased on write |
| `fullName` | S | |
| `role` | S | `student` or `admin` |
| `passwordHash` | S | `pbkdf2_sha256$<iterations>$<salt>$<hash>` |
| `status` | S | `active` or `disabled` |
| `tokenVersion` | N | bumped to revoke every outstanding token |
| `failedAttempts`, `lockedUntil` | N | lockout after 5 failures for 15 minutes |
| `createdAt`, `lastLoginAt` | S | ISO-8601 UTC |

**No GSI.** Login would normally use a GSI on `email`, but a GSI is eventually
consistent, so a "does this email exist?" check against one can let two
concurrent registrations both succeed. Instead, registration writes two items
in a single `TransactWriteItems`, each with
`ConditionExpression: attribute_not_exists(userId)`:

```
{ "userId": "EMAIL#thuy@example.com", "targetUserId": "u_abc...", ... }
{ "userId": "u_abc...", "email": "thuy@example.com", ... }
```

Either both land or neither does. Login then does two strongly consistent
`GetItem` calls — guard, then user — which is 2 RRU and no index to keep in step.

### 3.2 `exams`

PK `examId`. GSI `status-index`: PK `status`, SK `createdAt`, projection `ALL`.

`ALL` is acceptable here because exam items are small (no questions are stored
on them) and there are few of them, so mirroring costs little. `questionCount`
is maintained with an atomic `SET questionCount = if_not_exists(questionCount, :zero) + :n`,
so concurrent question uploads cannot lose a count.

### 3.3 `questions`

PK `examId`, SK `questionId`. No GSI.

`answerIndex` lives here and is read by exactly one code path, the grading
worker. The `/start` path queries with

```
ProjectionExpression = "questionId, #t, #o, points, #p"
```

so the answer key is never loaded into that function's memory at all. This is
defence in depth: no later logging or serialisation mistake in the student-facing
path can disclose it. `tests/unit/test_exam_flow.py::test_start_never_returns_the_answer_key`
asserts it, and the in-memory fake honours `ProjectionExpression` so the test is
meaningful.

### 3.4 `submissions`

PK `submissionId`. TTL on `ttl`, 90 days.

| Attribute | Type | Notes |
|---|---|---|
| `submissionId` (PK) | S | `sub_` and 32 hex digits: an HMAC of student, exam and `attemptNo` with the signing key |
| `examId`, `userId` | S | |
| `userExamKey` | S | `<userId>#<examId>`, the `userExam-index` partition key |
| `status` | S | `in_progress`, `submitted`, `graded`, `failed` |
| `attemptNo` | N | counts from 1 for each student and exam |
| `startedAt`, `expiresAt`, `submittedAt`, `gradedAt` | S | ISO-8601 UTC |
| `questionOrder` | L | the served order, persisted for audit and grading |
| `optionOrders` | M | `questionId` to permutation of original indices |
| `answers` | M | `questionId` to **original** option index |
| `score`, `earnedPoints`, `totalPoints`, `correctCount`, `questionCount` | N | |
| `passed`, `late` | BOOL | |
| `review` | L | per-question outcome, written at grading |
| `ttl` | N | epoch seconds |

#### `userExam-index`

PK `userExamKey`, SK `startedAt`, projection `INCLUDE [status, expiresAt, attemptNo]`.

Narrow on purpose. It answers "has this student got a live attempt?" and nothing
more. Code that needs `optionOrders` or `questionOrder` then does a strongly
consistent `GetItem` on the base table. That matters for correctness as much as
cost: scoring a paper from an eventually consistent index copy could read a
stale permutation and grade against the wrong option mapping.

The index follows the table with a short delay, so it cannot stop two starts at the
same moment. The key does: both requests work out the same `submissionId`, and
`attribute_not_exists(submissionId)` lets only one of them create it. The other gets
the paper that is already there.

#### `exam-index`

PK `examId`, SK `submittedAt`, projection `INCLUDE` of the twelve CSV columns.

This index is **sparse**: `submittedAt` only exists once a paper is submitted, so
attempts still in progress are simply not in the index. The CSV export therefore
needs no `FilterExpression`, and cannot accidentally leak a live attempt. The
test `test_csv_export_excludes_attempts_still_in_progress` relies on exactly
that property.

`review`, `questionOrder` and `optionOrders` are excluded from both indexes.
They are the largest attributes on the item, and no index query reads them.

## 4. Capacity and cost

On-demand billing throughout: an exam platform is idle most of the term and then
busy for an hour, which is the pattern on-demand exists for. Note that the
DynamoDB free tier covers *provisioned* capacity, so on-demand request units are
billed from the first request.

Measured per attempt (derivation in `scripts/cost_model.py`):

* **17 write request units** — 1 login counter, 3 start, 5 submit, 8 grading
* **22 read request units** — 5 auth checks, 2 login, 4 start, 2 submit, 7 result polls, 2 grading

The projection choice is visible in that write figure. With `ProjectionType: ALL`
on both submission indexes, each index would mirror the full item, including
`review` and `questionOrder`; the grading write alone would rise from about 8 WRU
to roughly 18. At 1,000 students that is the difference between $0.011 and about
$0.023 per exam — trivial in absolute terms, but the reasoning is the same one
that matters at real scale, and it is a question worth being able to answer.

## 5. Things to improve beyond Week 1

* `questionCount` on the exam and the real number of question items can drift if
  a question is deleted directly. A DynamoDB Stream maintaining the counter
  would fix it.
* Point-in-time recovery is off to save cost. For anything real, turn it on.
* `review` makes the submission item grow to roughly 5 KB. Above a few hundred
  questions it would be worth moving to S3 and keeping a pointer.
