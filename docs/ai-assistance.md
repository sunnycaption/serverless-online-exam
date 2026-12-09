# AI assistance declaration

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

The assignment permits LLM/AI tools for reference, code generation and
debugging, and requires a clear statement of which parts were AI-assisted, with
the student able to explain every configuration and piece of code at the oral
examination. This document is that statement.

---

## 1. Tool used

**Claude (Anthropic)**, in a session on 2026-12-09, working from a written
specification of the project requirements.

## 2. What was AI-generated

Substantially all of the initial code, infrastructure and documentation in this
repository was drafted with AI assistance:

| Area | Files | Extent |
|---|---|---|
| Lambda source | `src/**` (~2,500 lines) | AI-written |
| Test suite | `tests/**` (280 tests) | AI-written |
| CloudFormation | `infra/template-week1.yaml` (41 resources) | AI-written |
| Scripts | `infra/*.sh`, `scripts/*`, `load-tests/*` | AI-written |
| Documentation | `docs/**`, `README.md` | AI-written |
| Docker | `Dockerfile`, `docker-compose.yml` | AI-written |

## 3. What was NOT AI-generated

Everything that required access to AWS or to the student's own machine, because
the AI session had no network access to AWS, no Docker daemon and no GitHub
credentials:

* every AWS deployment and every resource actually created;
* all credential handling;
* every screenshot and all evidence in `evidence/`;
* every measured load-test result and every figure in the "measured" sections;
* the actual cost figures read from Billing;
* the architecture diagram as drawn for submission;
* the demo video;
* the hours recorded in `WORKLOG.md`.

**Nothing in this repository claims a result that was not actually produced.**
Predicted and measured figures are labelled separately throughout. Where a
section is awaiting real data, it says so and is left blank rather than filled
with plausible numbers. `PROGRESS.md` uses explicit states (NOT STARTED, IN
PROGRESS, BLOCKED, COMPLETED, VERIFIED) and reserves VERIFIED for things
actually checked.

## 4. What the AI session verified, and how

Not everything was merely written. Within a Linux sandbox with no AWS access,
the following were actually executed:

| Check | Result |
|---|---|
| 280 unit and handler tests | passed |
| Hand-written JWT cross-validated against PyJWT, both directions | passed |
| Fisher-Yates uniformity, chi-square over 6,000 shuffles | passed |
| CloudFormation template validated against 11 rule classes | passed |
| Validator mutation-tested with 6 deliberate defects | all 6 detected |
| Five Lambda zips built and imported exactly as Lambda loads them | passed |
| `docker compose config` | valid |
| Capacity model and Erlang-B analysis | executed, agreed within expected error |
| Cost model | executed, with a self-check for linearity |
| PBKDF2 cost | measured, not assumed |
| Docker daemon started, all compose services run | 289 tests pass in a container |
| `deploy.sh` and `verify.sh` dry-run against a mock AWS CLI | both complete; 23 calls audited |

What could **not** be verified without AWS: that the template deploys, that the
API responds, that throttling behaves as predicted, that alarms fire and SNS
email arrives. Those are Week 1 and Week 2 work on the student's side.

Of the three original blockers, **Docker was resolved** (the daemon was started
and a base image assembled without a registry), **AWS was proven impossible**
rather than assumed (every endpoint returns `CONNECT tunnel failed, 403` from
the egress proxy, and package installs are refused by the same policy), and
**GitHub needs one action from the student** (connect GitHub in claude.ai
Settings → Connectors; the network is fine, the authorisation is not).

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

## 6. Preparing for the oral examination

Study order, with the things most likely to be asked:

1. **`src/common/jwt_auth.py`** — be able to explain all fifteen controls in
   `docs/security.md` section 1, especially why `alg` is pinned rather than read
   from the token, and why `hmac.compare_digest` rather than `==`.
2. **`src/common/shuffle.py`** — why `seed % n` is biased, and why the
   permutation is both derived from a secret *and* persisted.
3. **`src/grading/handler.py`** — the difference between a permanent and a
   transient failure, and why a duplicate delivery is acknowledged as success.
4. **`docs/load-test-plan.md` section 2** — why Erlang-B and not a queueing
   model, and why 45% utilisation already causes throttling.
5. **`infra/template-week1.yaml`** — why no IAM resources, why no VPC, why
   `INCLUDE` projections, and why `LoggingLevel` is deliberately absent.
6. **`docs/cost-estimation.md` section 4** — why monitoring is 93% of the bill.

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
* *What is the maximum concurrency and how do you know?* Two independent
  methods, Erlang-B and simulation, agreeing on 300 to 400.
