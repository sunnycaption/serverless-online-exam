# Progress

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059
**Last updated:** 2026-12-09 (AI-assisted session, no AWS access)

States: `NOT STARTED` · `IN PROGRESS` · `BLOCKED` · `COMPLETED` (written and
reviewed) · `VERIFIED` (actually executed, with a result).

`COMPLETED` and `VERIFIED` are deliberately different. Code that has been
written is not the same as code that has been run, and neither is the same as
code that has been deployed.

---

## Summary

| Area | State |
|---|---|
| Environment audit (this sandbox) | VERIFIED |
| Environment setup (student's machine) | NOT STARTED |
| Project structure | VERIFIED |
| Lambda source code | VERIFIED (280 tests pass) |
| CloudFormation template | VERIFIED (validated offline, 41 resources) |
| Deployment packages | VERIFIED (built and import-tested as Lambda loads them) |
| Docker environment | COMPLETED (compose validated; daemon unavailable here) |
| GitHub repository | BLOCKED |
| AWS deployment | BLOCKED |
| Load test execution | BLOCKED (plan and tooling VERIFIED) |
| Cost estimate | VERIFIED (actual spend pending) |
| Documentation | COMPLETED |
| Evidence | NOT STARTED |

---

## Blocked, with reasons

These three are blocked by the environment of the AI session, not by anything
wrong with the project. Each needs the student's own machine and account.

### 1. GitHub — BLOCKED

`GH_TOKEN` is present but invalid: `gh auth status` reports
`The token in GH_TOKEN is invalid.` No repository could be read, created or
pushed to.

**Not attempted and not faked.** The repository exists only as a local git
repository in this session, delivered as an archive.

**To resolve:** unpack the archive, then
```bash
gh auth login              # or add a remote manually
git remote add origin git@github.com:<username>/serverless-online-exam.git
git push -u origin main
```

### 2. AWS deployment — BLOCKED

Three independent reasons:
* the AWS CLI is not installed in the sandbox and cannot be installed (no
  network access to package registries);
* the credentials present in the environment belong to the sandbox, not to the
  Learner Lab;
* outbound network access is restricted to an allowlist that excludes AWS
  service endpoints.

**To resolve:** `docs/deployment-guide.md` section 1.

### 3. Docker daemon — BLOCKED (partially)

Docker CLI 29.10.1 and Compose v5.8.1 are installed, but there is no daemon:
`dial unix /var/run/docker.sock: connect: no such file or directory`.

`docker compose config` was run and the file is valid. `docker compose build`
and `run` could not be executed.

**To resolve:** start Docker Desktop and run `docs/docker-guide.md` section 7.

---

## Detail

### Source code — VERIFIED

2,623 lines across 16 modules. 280 tests pass in about 4 seconds.

| Module | Lines | State | Evidence |
|---|---|---|---|
| `common/jwt_auth.py` | 233 | VERIFIED | 53 tests, cross-validated against PyJWT both ways |
| `common/passwords.py` | 105 | VERIFIED | 13 tests, including 8 malformed-hash cases |
| `common/validation.py` | 280 | VERIFIED | 84 tests |
| `common/shuffle.py` | 113 | VERIFIED | 16 tests, chi-square uniformity over 6,000 shuffles |
| `common/aws.py` | 150 | VERIFIED | dependency-free serializer round-trip tested |
| `common/auth_guard.py` | 66 | VERIFIED | via handler tests |
| `common/router.py` | 74 | VERIFIED | 9 tests |
| `common/responses.py`, `logging_utils.py`, `ids.py`, `config.py`, `errors.py` | 320 | VERIFIED | via handler tests |
| `auth/handler.py` | 180 | VERIFIED | 27 tests |
| `exams/handler.py` | 183 | VERIFIED | via the flow tests |
| `submissions/handler.py` | 345 | VERIFIED | 29 flow tests |
| `grading/handler.py` | 238 | VERIFIED | 21 tests |
| `reports/handler.py` | 201 | VERIFIED | 3 tests |

### Tests — VERIFIED

```
280 passed in 3.89s        (tests/unit)
14 skipped                 (tests/integration, needs a deployed stack)
```

Breakdown: JWT 53, validation 84, shuffle 16, passwords 13, auth handler 27,
exam flow 29, grading 21, router 9, deployment package 16, plus others.

### Infrastructure — VERIFIED offline, BLOCKED on deployment

`infra/template-week1.yaml`, 1,318 lines, 41 resources, 23 parameters,
15 outputs.

`infra/validate_template.py` checks eleven rule classes and passes. It was
**mutation-tested with six deliberate defects and detected all six**:
concurrency above 10, a renamed API route, a missing DynamoDB attribute
definition, a missing environment variable, an added IAM role, and a YAML
anchor.

Key constraints verified in the template: no IAM resources, no VPC, no layers,
every function on `LabRole`, reserved concurrency with `MaxValue: 10`,
`Project`/`Owner` tags on every taggable resource, `maxReceiveCount: 3`,
visibility timeout 6× the worker timeout, all four S3 public-access blocks.

### Deployment packages — VERIFIED

Five zips, 20.5 KB to 22.9 KB. Each was extracted and imported in an isolated
interpreter with only the package directory importable and boto3 stubbed, which
is how Lambda loads it. 16 tests assert importability, the absence of any
third-party dependency, and the absence of caches or test files.

### Capacity analysis — VERIFIED (model), BLOCKED (measurement)

Erlang-B and a discrete-event simulation agree on **300 to 400 concurrent
students** at a 1% throttle budget. Both ran; results in
`docs/load-test-plan.md` section 3 and `load-tests/results/model-prediction.json`.

Measurement against a real deployment is pending.

### Cost — VERIFIED (estimate), pending (actual)

Unit prices read from the AWS pricing pages and verified 2026-12-09. Marginal
cost per attempt $0.000043. The model has a self-check for linearity, which
caught a 16× error during development.

Actual spend must be read from Billing or the Learner Lab page at the end of the
round and recorded in `docs/cost-estimation.md` section 8.

### Documentation — COMPLETED

11 documents in `docs/`, plus `README.md`, `PROGRESS.md`, `WORKLOG.md`,
`SESSION_HANDOFF.md` and `evidence/README.md`.

### Evidence — NOT STARTED

Nothing can be captured without a deployment. The checklist is in
`evidence/README.md`. No screenshot has been fabricated.

---

## Bugs found and fixed in this session

1. Email regex accepted `a@example..com` — tightened, test added.
2. Double submit returned `NO_ACTIVE_ATTEMPT` instead of `ALREADY_SUBMITTED`.
3. Scoring read `optionOrders` from an eventually consistent GSI — changed to a
   strongly consistent base-table read; the fakes now model GSI projections.
4. YAML anchors in the template — CloudFormation rejects aliases; expanded, and
   the validator now refuses them.
5. A code comment claimed more Lambda memory was "cheaper" for CPU-bound work —
   measurement showed cost is constant; corrected.
6. Fixed costs leaked into the per-attempt cost figure, inflating it 16× —
   fixed, with a reconciliation check added.
7. **`role: "admin"` was accepted from any caller at registration** — an
   unauthenticated attacker could have read every answer key. Now gated by an
   SSM-held code, failing closed, six tests.

---

## Next steps, in order

1. Install the tools on your own machine — `docs/environment-setup.md`.
   Capture `evidence/week1/environment-audit.txt`.
2. Push to GitHub.
3. Start the Learner Lab, load credentials, run `bash infra/deploy.sh`.
   Capture the full output.
4. Run `bash infra/verify.sh`. Record any FAIL line here as BLOCKED with the
   reason; do not mark anything VERIFIED that did not pass.
5. Confirm the SNS email subscription.
6. Create the admin account and a published exam —
   `docs/deployment-guide.md` section 4.
7. Run `pytest tests/integration -v` with `API_BASE_URL` and
   `ADMIN_REGISTRATION_CODE` set.
8. Capture the Week 1 evidence in `evidence/README.md`.
9. Draw the architecture diagram from `docs/architecture.md`.
10. Fill in your hours in `WORKLOG.md`.
11. `bash infra/cleanup.sh` at the end of the session.

Then Week 2: seed users, run the load-test sweep, fill in
`docs/load-test-plan.md` section 7.

---

## Do not do these

* Do not mark anything VERIFIED without a result to show for it.
* Do not commit `.env`, `load-tests/tokens.json`, or any AWS credential.
* Do not add an IAM resource to the template; the lab will refuse it and the
  validator will reject it first.
* Do not add `LoggingLevel` to the API stage; it needs an account-level IAM role
  the lab does not permit, and the stack update will fail.
* Do not raise reserved concurrency above 10 — the assignment caps it and
  `MaxValue: 10` enforces it.
* Do not delete the reports bucket without checking whether its CSV files are
  needed as evidence.
* Do not run the 1,000-user load test without agreeing the cost first.
