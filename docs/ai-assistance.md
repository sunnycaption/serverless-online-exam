# AI assistance declaration

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

The assignment permits LLM/AI tools for reference, code generation and
debugging, and requires a clear statement of which parts were AI-assisted, with
the student able to explain every configuration and piece of code at the oral
examination. This document is that statement.

---

## 1. Tool used

**Claude (Anthropic).** In week 1, one session on 2026-12-09 without access to AWS,
working from a written specification of the project requirements. In weeks 2 and 3,
Claude Code on the student's computer, on 2026-12-17 and from 2026-12-23.

## 2. What the AI wrote

Substantially all of the code, infrastructure and documentation in this repository
was drafted by the AI:

| Area | Files |
|---|---|
| Lambda source | `src/**` |
| Test suite | `tests/**` |
| CloudFormation | `infra/template-week1.yaml` |
| Scripts, load tests, capacity and cost models | `infra/*.sh`, `scripts/*`, `load-tests/*` |
| Docker | `Dockerfile`, `docker-compose.yml` |
| Documentation and architecture diagram | `docs/**`, `README.md` |
| Weekly reports | `docs/bao-cao-tuan-*.md` and the Word files; the student edits and submits them |

## 3. Who did what on AWS (weeks 2 and 3)

| Work | Who |
|---|---|
| Signing in to AWS Academy, starting the lab, pasting the credentials | The student. The AI never typed or stored a credential. On 24 December the session had run out; the AI then pressed Start Lab itself, once, and went on in AWS CloudShell, which needs no pasted credentials. |
| Commands in the lab terminal and in CloudShell: deployment, checks, tests, load tests, reading CloudWatch and Cost Explorer; ending the lab session after the last run | The AI, through the student's browser and with the student's permission |
| Screenshots of the terminal | The AI |
| Confirming the SNS subscription, receiving the alarm e-mail and photographing it | The student |
| Analysing the results and finding the causes | The AI |
| Choosing between the possible solutions | The student: POST for the integrations in week 2; in week 3, repairing the cause of the 500s instead of only describing it |
| Settings that follow from the measurements: memory, instances per function, route limits, batch size | The AI, within the direction the student had chosen |
| Hours in `WORKLOG.md` | The student |

**Nothing in this repository claims a result that was not actually produced.**
Predicted and measured figures are labelled separately. Where a section is waiting
for real data, it says so.

## 4. What was verified in week 1, without AWS

In a Linux sandbox on 2026-12-09, the following were actually executed:

| Check | Result |
|---|---|
| Unit and handler tests | passed |
| Hand-written JWT cross-validated against PyJWT, both directions | passed |
| Fisher-Yates uniformity, chi-square over 6,000 shuffles | passed |
| CloudFormation template validated against 11 rule classes | passed |
| Validator mutation-tested with 6 deliberate defects | all 6 detected |
| Five Lambda zips built and imported exactly as Lambda loads them | passed |
| `docker compose config` | valid |
| Capacity model and Erlang-B analysis | executed, agreed within expected error |
| Cost model | executed, with a self-check for linearity |
| PBKDF2 cost | measured, not assumed |
| Docker daemon started, all compose services run | the whole test suite passes in a container |
| `deploy.sh` and `verify.sh` dry-run against a mock AWS CLI | both complete; 23 calls audited |

What needed AWS (the deployment, the API, throttling, alarms and the SNS e-mail) was
verified in weeks 2 and 3; the output is in `evidence/week2/` and `evidence/week3/`.

## 5. Bugs the AI found in its own work

Listed because they show where review added value, and because they are good
viva material:

1. **Email regex accepted `a@example..com`.** Caught by a unit test; the common
   copied-around pattern permits consecutive dots in the domain. Tightened to
   require proper domain labels.
2. **Double submit returned a misleading error.** A second sequential submit
   returned `NO_ACTIVE_ATTEMPT` instead of `ALREADY_SUBMITTED`. Both are safe
   409s, but the message was wrong, so the handler now distinguishes the
   sequential case from the concurrent one.
3. **Scoring read `optionOrders` from an eventually consistent GSI.** A stale
   index copy could have graded against the wrong option mapping. Changed to a
   strongly consistent `GetItem` on the base table, and the test fakes now model
   GSI projections so the bug class cannot return silently.
4. **YAML anchors in the CloudFormation template.** CloudFormation does not
   support YAML aliases; the template would have been rejected. Expanded into
   explicit blocks and the validator now refuses anchors.
5. **A wrong claim in a code comment.** The template said more Lambda memory was
   "faster and cheaper" for the password hash. Measurement showed GB-seconds is
   *constant* for CPU-bound work, so it is faster at the same cost. Corrected.
6. **Fixed costs leaked into the per-attempt cost figure**, inflating it 16×.
   Found by a reconciliation check, which is now part of the script.
7. **`role: "admin"` was accepted from any caller at registration.** Found while
   writing `docs/security.md` section 9. An unauthenticated attacker could have
   made themselves an administrator and read every answer key. Now gated by a
   code held in SSM, failing closed, with six tests.

8. **`deploy.sh` put the JWT signing key on a command line.** Found by auditing
   the argument vectors the script sends. `ps aux` would have shown the key to
   any other user of the machine. Now passed through a 0600 temp file.
9. **`docker-compose.yml` depended on the image's `WORKDIR`**, so three
   services started in `/` and every relative path failed. Found only by
   actually running compose, which needed the daemon brought up first.
10. **`verify.sh` printed the HTTP status `000000`** — `curl -w` emits `000` on
    failure and `|| echo "000"` added another. Plus a misaligned status column,
    in output that gets submitted as evidence.
11. **The offline base image populated only `/bin`**, breaking every
    `#!/usr/bin/env` shebang with a famously unhelpful error message.

Two of these are worth remembering for different reasons. **Item 7** was found
by writing the security documentation, not by testing: describing a system
carefully is itself a way of finding its holes. **Items 8 to 10** were found by
*running* things that had only been written — the daemon, the deploy script, the
verify script. Code that has never been executed should not be assumed correct,
which is exactly the distinction `PROGRESS.md` draws between COMPLETED and
VERIFIED.

The bugs that only showed up on AWS are in section 2 of the weekly reports. Three
conclusions the AI had drawn from the measurements were also wrong and were
corrected on 2026-12-23 from the raw data: that cold starts cause most of the 500s,
that grading takes 14.7 s, and that one attempt per student explains the low request
count. Three of its fixes were wrong as well, and only the next run on AWS showed it: the
429 was first attached to the wrong gateway response type, cutting the grading function
from five instances to two let the queue grow at 1,000 users, and the new alarm for
crashed functions looked at a single minute and missed a crash.
`docs/load-test-plan.md` sections 3 and 7 show the evidence.

## 6. Preparing for the oral examination

Study order, with the things most likely to be asked:

1. **`src/common/jwt_auth.py`** — be able to explain all fifteen controls in
   `docs/security.md` section 1, especially why `alg` is pinned rather than read
   from the token, and why `hmac.compare_digest` rather than `==`.
2. **`src/common/shuffle.py`** — why `seed % n` is biased, and why the
   permutation is both derived from a secret *and* persisted.
3. **`src/grading/handler.py`** — the difference between a permanent and a
   transient failure, and why a duplicate delivery is acknowledged as success.
4. **`docs/load-test-plan.md` sections 2, 3 and 7** — why Erlang-B and not a
   queueing model, why requests are refused long before the instances are busy all
   the time, and what was wrong with the first model.
5. **`infra/template-week1.yaml`** — why no IAM resources, why no VPC, why
   `INCLUDE` projections, and why `LoggingLevel` is deliberately absent.
6. **`docs/cost-estimation.md` section 4** — why monitoring costs more than use.

Questions to be ready for, with the answers in this repository:

* *Why not Cognito?* Required by the assignment; the side benefit is a
  dependency-free Lambda package.
* *Why PBKDF2 and not bcrypt, when the brief said bcrypt?* bcrypt is a C
  extension needing a layer. `passwords.py` supports both. The trade-off is in
  `architecture.md`.
* *Why four tables rather than single-table?* The access-pattern analysis in
  `dynamodb-design.md` section 1.
* *What happens if a student refreshes mid-exam?* The same paper, and here is
  the test that proves it.
* *How do you know the answer key never leaks?* The serving query excludes it by
  `ProjectionExpression`, so it is never loaded; and the test fakes honour
  projections, so the test is real.
* *Why does the API answer 429 and not 500 when it is full?* Lambda refuses the
  request and API Gateway hides that behind a 500. Section 4 of `api-design.md`.
* *How many users can it carry and how do you know?* The measured tables in section 7
  of `load-test-plan.md`, with the raw files in `evidence/week3/after/`.
