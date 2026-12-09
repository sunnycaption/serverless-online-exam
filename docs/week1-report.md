# Week 1 report

```
Student:    Lê Thị Thanh Thúy
Student ID: 24110059
Group:      Capstone
Role:       Team Leader
Project:    Serverless Online Multiple-Choice Exam Platform
Week:       1 of 4 — study the services, design the architecture, draw the
            diagram, set up the foundation, apply tags
```

---

## 1. Objectives and outcome

| Week 1 objective | Outcome |
|---|---|
| Study the services | Done. Choices and rejected alternatives in `docs/architecture.md` section 4 |
| Design the architecture | Done. `docs/architecture.md` |
| Draw the diagram | **Done.** Exported to `docs/diagrams/architecture.svg`, `.png` and `.pdf` |
| Set up the foundation | Template complete and validated; **deployment pending** |
| Apply tags | `Project` and `Owner` on every taggable resource, enforced by the validator |

Two Week 1 extras that were not required but turned out to matter: the capacity
analysis (which changed the headline answer about concurrency) and a security
review (which found a real vulnerability).

## 2. What was built

| Component | Detail |
|---|---|
| Lambda source | 2,623 lines, 16 modules, 5 functions, zero runtime dependencies |
| Test suite | 289 offline tests; 14 more against a live stack |
| CloudFormation | 41 resources, 23 parameters, 15 outputs, plain CFN (no SAM) |
| Scripts | package, deploy, verify, cleanup, credentials, environment audit |
| Load-test tooling | locustfile, seeding, CSV analyser, CloudWatch fetcher, capacity model |
| Cost model | verified unit prices, per-attempt inventory derived from the code |
| Documentation | 12 documents |

## 3. Verified offline

| Check | Result |
|---|---|
| Unit and handler tests | **289 passed** in ~4 s |
| JWT cross-validated against PyJWT, both directions | passed |
| Fisher-Yates uniformity, chi-square over 6,000 shuffles | passed |
| Template validated, 11 rule classes | passed |
| Validator mutation-tested with 6 deliberate defects | **6 of 6 detected** |
| Five Lambda zips built and imported as Lambda loads them | passed |
| `docker compose config` | valid |
| Capacity model and Erlang-B | executed, in agreement |
| Cost model | executed, with a linearity self-check |
| PBKDF2 cost | measured: ~32 ms per full core at 210,000 iterations |
| Docker daemon started; all compose services run | **289 tests pass inside a container** |
| `deploy.sh` and `verify.sh` dry-run against a mock AWS CLI | both complete, 23 calls audited |

## 4. Three findings worth reporting

### 4.1 Maximum sustainable concurrency is about half what the obvious calculation says

Lambda reserved concurrency **rejects** rather than queues, so the system is a
loss system and Erlang-B applies, not a waiting-queue model. Throttling
therefore begins at roughly **45% average utilisation**, not near 100%.

* Naive Little's law: 156 req/s, ~680 users. An upper bound, unreachable.
* Erlang-B at a 1% throttle budget: 69.7 req/s, **304 users**.
* Discrete-event simulation: under 1% up to **400 users**.

Reporting the Little's law figure would have overstated capacity by about 2×.

### 4.2 Monitoring costs 93% of the bill

At 1,000 students: twelve CloudWatch alarms are $1.20 a month, while all the
compute, storage and requests together are 4.3 cents. Marginal cost per exam
attempt is **$0.000043**.

The conclusion is not to delete alarms — they satisfy advanced requirement 2 —
but that for a workload this small, cost optimisation belongs on fixed overhead
rather than the request path.

### 4.3 Eleven bugs, and where they came from

Seven were found by writing and testing. Four more appeared only once things
that had merely been *written* were actually *run*: bringing up the Docker
daemon exposed a compose file that depended on one specific image's `WORKDIR`,
and dry-running the deployment scripts exposed the JWT signing key being passed
as `--value` on a command line, where `ps aux` would show it to any other user
of the machine.

That split is the practical argument for the COMPLETED versus VERIFIED
distinction used throughout `PROGRESS.md`.

### 4.4 A real vulnerability, found by writing the documentation

`POST /auth/register` accepted `role: "admin"` from any unauthenticated caller.
Since an admin can read the question bank **including every answer key**, this
was a direct path to the answers for every exam.

It was found while writing the residual-risks table in `docs/security.md`, not
by testing. Now gated by a code held in an SSM SecureString, compared in
constant time, **failing closed** when unconfigured, with six tests.

## 5. Not done, and why

| Item | State | Reason |
|---|---|---|
| AWS deployment | BLOCKED | Proven, not assumed: every AWS endpoint returns `CONNECT tunnel failed, 403` from the egress proxy, and installing the CLI is refused by the same policy. Credentials would not have helped |
| GitHub push | **DONE** | https://github.com/sunnycaption/serverless-online-exam — 16 commits |
| Docker image build (Dockerfile layers) | partially BLOCKED | Daemon started and all compose services verified, but the registry is blocked, so the `apt`/`pip` layers are unverified |
| Load-test measurement | BLOCKED | needs a deployed stack |
| Actual cost | pending | needs real usage |
| Evidence | NOT STARTED | needs a deployment |

Each is an environment limitation of the AI session, not an incomplete design.
`PROGRESS.md` records the exact error for each.

## 6. Time

Estimated student effort to complete Week 1 from this starting point:

| Task | Hours |
|---|---|
| Install tools on your own machine | 1.5–2 |
| Read and understand the code well enough to defend it | 3–4 |
| Deploy to the Learner Lab, including fixing permission problems | 2–3 |
| Verify and capture evidence | 1–1.5 |
| Draw the architecture diagram | 1–1.5 |
| Write up the worklog and this report | 1 |
| **Total** | **10–13** |

Against a minimum of 8 hours per week. The largest item cannot be shortened: the
assignment requires being able to explain every configuration and every piece of
code at the oral examination, and pre-written code saves typing, not
understanding.

A practical note: a Learner Lab session runs a few hours and then stops
resources, and credentials are reissued each time. Split the deployment and
evidence work across two or three sittings rather than attempting it in one.

## 7. Risks going into Week 2

| Risk | Mitigation |
|---|---|
| Lab permissions block something unforeseen | The template creates no IAM resources and the validator enforces that; `docs/deployment-guide.md` section 7 lists the known failures and fixes |
| Lab session expires mid-deployment | `deploy.sh` is idempotent; re-run it |
| Load test measures the client, not AWS | `docs/load-test-plan.md` section 8 explains the signature and the check |
| Load test cost | Modelled at ~$0.17 for the full sweep; agree before running |
| Measurement contradicts the prediction | That is a useful result, not a failure. Section 4 of the load-test plan says what to do: refine the model with measured durations and explain the gap |

## 8. Week 2 plan

1. Deploy and verify; capture all Week 1 evidence.
2. Exercise each component individually and record it.
3. Seed load-test users and run the first 200-user test.
4. Begin filling in `docs/load-test-plan.md` section 7 with measured figures.
5. Re-run the capacity model with measured durations and compare.

## 9. Attachments for submission

- [x] Architecture diagram exported as an image — `docs/diagrams/architecture.png`
- [ ] `evidence/week1/` complete per `evidence/README.md` (offline transcripts done, AWS screenshots pending)
- [x] GitHub repository URL — https://github.com/sunnycaption/serverless-online-exam
- [ ] `WORKLOG.md` with real hours
- [ ] This report
