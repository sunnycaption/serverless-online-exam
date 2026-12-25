# Security design

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

Covers the assignment's advanced requirement 3: harden the self-implemented JWT
authentication (signed tokens, expiry, tamper detection) and validate input on
every API endpoint.

---

## 1. Authentication: the JWT implementation

Implemented from scratch in `src/common/jwt_auth.py` using only `hmac`,
`hashlib`, `base64` and `json`. Amazon Cognito is not used, as required.

### Token format

Standard JWS compact serialisation, `HS256`:

```
base64url(header) . base64url(payload) . base64url(HMAC-SHA256(header.payload, key))
```

Claims: `sub`, `role`, `tv`, `iss`, `aud`, `iat`, `nbf`, `exp`, `jti`, and
`email` for convenience. The payload is **signed, not encrypted** — anyone
holding a token can read its claims. Nothing secret is placed there.

### Attacks considered, and the control for each

| # | Attack | Control | Test |
|---|---|---|---|
| 1 | Edit the payload to change `role` to `admin` | HMAC over the exact base64url bytes of header and payload | `test_rejects_payload_tampering_privilege_escalation` |
| 2 | Set `"alg": "none"` and drop the signature | `alg` must equal `HS256`, checked before any signature work | `test_rejects_alg_none_attack` |
| 3 | Algorithm confusion: claim `RS256` and sign with the public key as an HMAC key | Algorithm is pinned, not read from the token | `test_rejects_algorithm_substitution` |
| 4 | Flip bits in the signature | `hmac.compare_digest`, constant time | `test_rejects_bitflip_in_signature` |
| 5 | Time the comparison to forge a signature byte by byte | `hmac.compare_digest` | by construction |
| 6 | Replay an expired token | `exp` mandatory, type-checked integer, small leeway | `test_expired_token_is_rejected` |
| 7 | Mint a token with a far-future `iat` | `iat` must not exceed now plus leeway plus 60 s | `test_rejects_bad_claims_even_when_correctly_signed` |
| 8 | Reuse a token issued for another service | `iss` and `aud` verified | `test_rejects_wrong_issuer_and_audience` |
| 9 | Smuggle padding or non-base64 characters | Strict decode: no `=` in a segment, `validate=True` | `test_rejects_malformed_tokens` |
| 10 | Send a 2- or 4-segment token | Exactly three segments required | `test_rejects_malformed_tokens` |
| 11 | Send a megabyte token to burn CPU | Rejected above 4,096 bytes before parsing | `test_rejects_oversized_token` |
| 12 | Use a token after the password changed | `tv` compared with the stored `tokenVersion` | `test_token_is_revoked_when_token_version_changes` |
| 13 | Use a token after the account was deleted or disabled | User record loaded and checked on every request | `test_deleted_account_cannot_use_an_otherwise_valid_token` |
| 14 | Exploit an unexpected `crit` header | `crit` is rejected outright | `test_rejects_crit_header` |
| 15 | Send a JSON array as the payload | Header and payload must be JSON objects | `test_rejects_non_object_payload` |

53 tests cover this one module. Two of them matter more than the rest: the
implementation is **cross-validated against PyJWT in both directions**, so a
token this code mints is accepted by an independent library and vice versa.
A hand-rolled crypto primitive that no second implementation agrees with is not
trustworthy, however many of its own tests pass.

### Key management

The signing key is a 64-character random value from `secrets.token_urlsafe(48)`,
stored as an **SSM Parameter Store SecureString**. The functions read it once per
execution environment and cache it.

It is deliberately not a CloudFormation parameter, even a `NoEcho` one: a
`NoEcho` parameter still ends up in the Lambda environment, readable by anyone
with `lambda:GetFunctionConfiguration`. It never appears in the template, the
stack, the console, or git. `deploy.sh` reads it back with decryption before
deploying, so a permission problem surfaces then rather than inside Lambda.

Minting refuses a key shorter than 32 bytes, and refuses a `str` rather than
`bytes`, which prevents the classic mistake of signing with the literal text of
a key.

### How the key reaches SSM

`deploy.sh` generates the key and writes it with
`aws ssm put-parameter --cli-input-json file://<temp>`, where the temp file is
`chmod 600` and unlinked immediately and on any early exit.

It deliberately does **not** use `--value`. An earlier version did, and a
dry-run audit of the script's argument vectors caught it: command-line
arguments are readable through `/proc` and appear in `ps aux` for as long as the
call runs, so on a shared university lab machine the signing key was exposed to
every other user of that machine. A regression test now asserts that no AWS call
in `deploy.sh` ever passes `--value`.

### Rotation

Replace the SSM value and the next cold start picks it up. Every existing token
stops verifying, so students re-login. Question orders are unaffected: the
permutations are **stored** on the submission record as well as being derivable,
so grading after a rotation still maps answers correctly. This is one of the two
reasons the orders are persisted rather than only derived.

## 2. Passwords

`src/common/passwords.py`.

* PBKDF2-HMAC-SHA256, **210,000 iterations**, 16-byte random salt per password,
  32-byte derived key. OWASP's recommended setting for this algorithm.
* Stored as `pbkdf2_sha256$<iterations>$<salt_b64>$<hash_b64>`, self-describing
  so the cost can be raised later and hashes upgraded on next successful login
  (`needs_rehash`, exercised by `test_login_rehashes_when_cost_increases`).
* `hmac.compare_digest` for verification.
* A malformed or corrupt stored hash returns `False` rather than raising, so a
  bad record can never become an authentication bypass. Eight malformed shapes
  are tested.
* bcrypt is supported and used automatically if importable. It is not the default
  because it is a C extension, which would mean a Lambda layer; the trade-off is
  recorded in `architecture.md`. One concrete advantage of PBKDF2 here: bcrypt
  silently truncates at 72 bytes, so a 100-character password and its 72-character
  prefix would be interchangeable. `test_long_password_is_accepted_in_full`
  asserts they are not.

Measured cost: a registration or login takes 135 ms on Lambda with 1,769 MB, one full
vCPU (2026-12-23, `evidence/week3/after/16-start-up.txt`). With 512 MB it took 392 ms.
The function has that much memory because a single instance serves every login.

### Account protection

* Five consecutive failures lock the account for 15 minutes (`429`).
* A successful login clears the counter.
* Unknown address and wrong password return byte-identical responses, and the
  unknown-address path performs a decoy hash so the timing matches.

## 3. Input validation

`src/common/validation.py`, applied on **every** endpoint. The policy is strict
by default:

* the body must be a JSON **object** — not an array, string or number;
* **unknown fields are rejected**, not ignored. This is the mass-assignment
  guard: a client cannot slip `role: admin` or `tokenVersion: 99` into a
  registration;
* every string has a maximum length, so nothing unbounded reaches DynamoDB;
* body size is checked in **bytes before parsing**, so a multi-byte payload
  cannot slip past a byte budget (`413` above 64 KB);
* numbers are range-checked, and **booleans are rejected where an integer is
  expected**. In Python `True == 1` and `isinstance(True, int)` is `True`, so a
  naive integer check accepts `true` as a valid option index. Several tests pin
  this;
* control characters are rejected in free text;
* path parameters are validated against `^[A-Za-z0-9_-]{1,64}$`, which rejects
  `../etc/passwd`, `ex;DROP`, `ex'--` and spaces.

There is no SQL anywhere, so SQL injection is not a risk. The equivalent risk is
DynamoDB expression injection, and it is structurally impossible here: every
expression is a literal string in the source, and all values are passed through
`ExpressionAttributeValues`. No user input is ever concatenated into an
expression.

A validation error names the offending field but never echoes the submitted
value, so a bad password cannot end up in a log or an error body.

## 4. Authorisation

Two roles, `student` and `admin`. Admin-only routes call `require_admin`.

Three properties worth stating explicitly, each with a test:

1. **Every protected route rejects an absent token.** The test loops over all six
   protected routes rather than checking one, so a new route added without
   `authenticate` would fail the suite.
2. **A student cannot read another student's result.** Ownership is checked
   against the authenticated `userId`.
3. **A student can only submit their own attempt.** The page says which paper its
   answers belong to, and the server compares the owner of that attempt with the
   authenticated `userId`. The id of somebody else's paper gets the same answer as an
   unknown one.

### 4.1 The administrator registration gate

An administrator can read the question bank **including every answer key**, so
creating one is the most valuable privilege in the system.

Writing section 9 of this document exposed that `POST /auth/register` accepted
`role: "admin"` from anybody. An unauthenticated attacker could have granted
themselves the admin role with one request and then read the answers to every
exam. That is now closed:

* creating an admin account requires `adminCode`, compared with
  `hmac.compare_digest` against a value held in an SSM SecureString;
* **it fails closed.** If no code is configured, admin registration is refused
  with `ADMIN_REGISTRATION_DISABLED` rather than allowed. A deployment that
  forgets to set it is safe, not wide open;
* `deploy.sh` generates the code and stores it; it never appears in the
  template, the stack, the repository, or any response body;
* student registration is unaffected and needs no code.

Six tests cover it, including the fail-closed path and a check that the code is
never echoed back or persisted. The live integration suite asserts that an
unauthenticated caller cannot self-assign the admin role.

`scripts/create-exam.py` and `load-tests/seed_users.py` take the code from the
environment and register an administrator with a random address and password for each
run. Both are forgotten when the script ends. The first version used a fixed password,
which anybody could have read in this repository.

A residual weakness worth stating: a shared code is a bearer secret. Anyone who
learns it can create admins until it is rotated. A stronger design would have an
existing admin issue single-use invitations. For a four-week project with one
admin account, the gate plus rotation is a reasonable stopping point.

## 5. Anti-cheating

`src/common/shuffle.py`, with the reasoning in `architecture.md`.

* Order is derived server-side from `HMAC-SHA256(secret, submissionId || purpose)`,
  used as the seed of a counter-mode HMAC DRBG feeding Fisher-Yates.
* **Unbiased.** The naive `seed % n` favours low indices, which over many
  submissions leaks a statistical hint about the original order. Rejection
  sampling removes the bias, and a chi-square test over 6,000 shuffles asserts
  uniformity.
* **Stable per attempt**, so a refresh returns the same paper.
* **Different per attempt**, so "question 7 is B" is useless between students.
  50 submissions produce 50 distinct orders in the test.
* **Every started attempt counts**, also one whose time ran out, so nobody can
  collect papers by opening the exam and waiting. Two starts at the same moment are
  one attempt with one paper.
* **Separate streams per purpose**, so the question order and each question's
  option order never share a byte stream.
* Correct answers are never sent before grading, and the serving function does
  not even load them.
* An out-of-range option position resolves to `None`, not `0`, so a crafted
  answer cannot be silently scored as option A.

What this does **not** defend against:
two students sitting side by side can still read each other's screens, and
nothing here prevents a student having a second browser or an open textbook.
Server-side shuffling raises the cost of sharing answers; it is not proctoring.
A graded paper also shows the correct answers at once, while others may still be
sitting the same exam.

## 6. Data protection

| Resource | Protection |
|---|---|
| DynamoDB tables | SSE enabled, AWS-owned key |
| S3 reports bucket | all four public-access blocks on, AES256 default encryption, versioning, a bucket policy denying any non-TLS request, 30-day lifecycle expiry |
| S3 code bucket (function code, exam page) | all four public-access blocks on, AES256; the page leaves it only through API Gateway |
| SQS queues | `SqsManagedSseEnabled` |
| SSM parameter | SecureString |
| In transit | HTTPS only; API Gateway does not serve plain HTTP |
| CSV download | presigned URL, 15 minutes, never a public object |
| Submission records | TTL 90 days |

`infra/verify.sh` proves the bucket is private rather than asserting it: it
performs an anonymous HTTP GET and requires a 403.

## 7. Logging

Structured JSON. Passwords, hashes, tokens and secrets are never logged;
`logging_utils.redact` masks any field whose name contains `password`, `token`,
`secret`, `jwt` or `authorization`.

Authentication failures log the *reason code* server-side while the client gets
only a generic message, so operators can diagnose without the API leaking which
specific check failed.

Unhandled exceptions return a flat `"Internal server error"`. A test asserts that
a raised exception containing a fake connection string with a password does not
appear anywhere in the response body.

## 8. IAM

The Learner Lab forbids creating IAM roles, so every function runs the
pre-existing `LabRole`. This is **more permissive than it should be** and is the
single biggest gap in this design. Stated plainly rather than glossed over:
`LabRole` grants broad access across many services, so the grading worker could
in principle read any table, not only the three it needs. API Gateway uses the same
role to read the exam page.

Outside the lab, each function would get its own role limited to its own
resources and actions: for example, the submissions function would hold
`dynamodb:GetItem` and `dynamodb:Query` on exactly the four table ARNs plus
their indexes, `dynamodb:PutItem` and `dynamodb:UpdateItem` on `submissions`
only, and `sqs:SendMessage` on the one queue ARN — and notably **not**
`dynamodb:Scan` or any `s3:*`. API Gateway would get `s3:GetObject` on the one
object that is the page. `infra/validate_template.py` enforces that no
IAM resource is ever added to the template, so this constraint cannot be
violated by accident.

## 9. Residual risks

| Risk | Status |
|---|---|
| `LabRole` is over-privileged | Accepted; forced by the lab. Documented above. |
| Correct answers are visible to whoever has finished, while others still write | Accepted. Showing the review only after an exam is closed would solve it |
| A script inside the page could read the token | Accepted, see section 10 for what keeps scripts out |
| No WAF or bot protection | Out of scope; stage throttling is the only rate control |
| No audit trail beyond CloudWatch Logs | 7-day retention by default, for cost |
| No MFA for admins | Out of scope |
| Admin role is self-assignable at registration | **Fixed.** Found while writing this document: `role: "admin"` was accepted from any caller. Now gated by a registration code (section 4.1). Still not ideal — a shared code is weaker than an admin-only invite flow — but no longer an open door. |
| Presigned URLs are bearer capabilities | Anyone with the link can download for 15 minutes |
| Secret briefly exists in a temp file during deployment | Accepted. `chmod 600`, unlinked immediately. The alternative, `--value`, is worse: it exposes the secret in `ps aux` to every user on the machine |

## 10. The exam page

`web/index.html` is one file without a framework. The tests are in
`tests/unit/test_web_page.py` and, in a real Chrome, `tests/browser/test_exam_page.py`.

* **Text stays text.** Questions, options, explanations and names are written by people.
  The page puts them in as text, never as HTML, so markup in a question is shown and
  not carried out (`test_markup_in_a_question_stays_text`).
* **Nothing else runs.** The Content Security Policy in the page allows one script and one
  style sheet, both by their SHA-256, and requests to its own address. A test compares the
  hashes with the file (`test_the_browser_runs_only_this_script`).
* **The token is in `sessionStorage`.** It survives a reload and is gone when the tab is
  closed. A script inside the page could read it, which is why the two points above matter.
  An `HttpOnly` cookie would be out of reach for scripts, but the API would then need
  protection against forged requests from other sites.
* **One tab, two people.** When somebody else logs in, the paper, the choices and the score
  of the one before are dropped (`test_the_next_person_does_not_see_the_paper`).
* **The page decides nothing.** The deadline, the owner of a paper and the score are checked
  or computed on the server. The clock in the page is there to be looked at.
* **Errors of S3 stay inside.** S3 names the bucket and the key in its errors. API Gateway
  replaces them with a fixed text.
