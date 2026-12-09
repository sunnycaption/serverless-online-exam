# Progress

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059
**Last updated:** 2026-12-09 (AI-assisted session; Docker verified, code pushed to GitHub, AWS still unreachable)
**Repository:** https://github.com/sunnycaption/serverless-online-exam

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
| Lambda source code | VERIFIED (289 tests pass) |
| CloudFormation template | VERIFIED (validated offline, 41 resources) |
| Deployment packages | VERIFIED (built and import-tested as Lambda loads them) |
| Docker environment | **VERIFIED** (daemon started, all compose services run, 289 tests pass in a container) |
| Deployment scripts | **VERIFIED** (logic, against a mock AWS CLI) |
| GitHub repository | **DONE** — 16 commits pushed, see below |
| AWS deployment | BLOCKED — proven unreachable, see below |
| Load test execution | BLOCKED (plan and tooling VERIFIED) |
| Cost estimate | VERIFIED (actual spend pending) |
| Architecture diagram | **DONE** — exported to SVG, PNG and PDF |
| Documentation | COMPLETED |
| Evidence | PARTIAL — offline transcripts captured; AWS screenshots pending |

---

## Status of the three original blockers

Two are resolved. One is proven impossible from this environment and needs the
student's own machine.

### 1. GitHub — RESOLVED

The repository is live at **https://github.com/sunnycaption/serverless-online-exam**
with all 16 commits.

Resolving it needed three separate permissions, recorded here because the error
messages did not make the sequence obvious:

1. **Connect GitHub in claude.ai** (Customize → Connectors). Until then the
   platform reported "no GitHub account linked", and `GH_TOKEN` held the literal
   string `proxy-injected` rather than a token.
2. **Create the repository by hand.** The Claude GitHub App cannot create one:
   `POST /user/repos` returns `403 Resource not accessible by integration`.
3. **Install the Claude GitHub App on that repository.** Connecting the account
   is not sufficient; without this the push itself still failed with `403`.

Two defects in the repository were found and fixed while pushing:

* Every commit carried a `Co-Authored-By: Claude` trailer, so GitHub listed an
  extra contributor on individual coursework. Removed from all 16 commits.
* The author email was `thuy.capstone@example.local`, a placeholder invented
  during `git init`. It belonged to no account, so no commit linked to the
  student's GitHub profile. Rewritten to the GitHub noreply address
  `228666844+sunnycaption@users.noreply.github.com`, which links correctly
  without exposing a personal address.

Both needed a history rewrite and a force-push. Verified afterwards through the
GitHub API: 16 commits present, the contributors list contains only
`sunnycaption`, and no commit mentions Claude.

Removing the commit trailer does **not** remove the AI declaration:
`docs/ai-assistance.md` and section 6 of the Vietnamese report are unchanged,
because the assignment requires that declaration.


### 2. AWS deployment — BLOCKED, proven not assumed

This is the one remaining blocker.

Tested directly rather than inferred. Every AWS endpoint is refused by the
egress proxy at the CONNECT stage:

```
sts.us-east-1.amazonaws.com             curl: (56) CONNECT tunnel failed, response 403
cloudformation.us-east-1.amazonaws.com  CONNECT tunnel failed, response 403
dynamodb.us-east-1.amazonaws.com        CONNECT tunnel failed, response 403
github.com                              400   <- control: the proxy itself works
```

Installing the AWS CLI is equally blocked: pip through the proxy returns
`403 Forbidden (agent proxy: no rule or network setting allows this host)`.

This is a policy denial, not a misconfiguration, so **credentials would not
help** and there is nothing to work around. It is also why no one should ever
paste Learner Lab credentials into a chat: they would be exposed for nothing.

**What was done instead.** `deploy.sh` and `verify.sh` had never been executed,
and a single bad argument in either costs a whole lab session to find. Both were
run end to end against `tests/harness/mock_aws.py`, a stand-in CLI that answers
every call and records its exact argument vector. This verified ordering,
argument construction, the LabRole-denied fallback, content-hash S3 keys, the
complete 13-parameter override set against the template's declared parameters,
and that the scripts reach the end and exit 0. Three real bugs were found and
fixed (see below). Nine regression tests now cover it.

Evidence: `evidence/week1/deploy-dryrun-mock-aws.txt`,
`evidence/week1/verify-dryrun-mock-aws.txt`.

**To resolve for real:** `docs/deployment-guide.md` section 1, on your machine.

### 3. Docker — RESOLVED

Was blocked; now working. `dockerd`, `containerd` and `runc` turned out to be
installed, so the daemon was started directly:

```
Server Version: 29.10.1 | Storage Driver: overlay2 | API listen on /var/run/docker.sock
```

Pulling an image is still impossible (`registry-1.docker.io` and
`public.ecr.aws` both return 403 from the proxy), so instead
`scripts/build-offline-base-image.sh` assembles a 152 MB base image from the
host's own Python with `docker import` — no registry, no pip, no network.

With that image in place, **every compose service was run for real**:

| Service | Result |
|---|---|
| `validate` | All checks passed, 41 resources |
| `package` | five Lambda zips built inside the container |
| `tests` | **289 passed** |

This found a genuine bug in `docker-compose.yml`: `tests`, `package` and
`validate` relied on the image's `WORKDIR` instead of setting `working_dir`, so
every relative path failed when the image was built any other way. Fixed.

**What is still not verified:** the Dockerfile's own `apt` and `pip` layers,
which need a network. On your machine `docker compose build` covers those.

Evidence: `evidence/week1/docker-verification.txt`.

---

## Detail

### Source code — VERIFIED

2,623 lines across 16 modules. 289 tests pass in about 4 seconds.

| Module | Lines | State | Evidence |
|---|---|---|---|
| `common/jwt_auth.py` | 233 | VERIFIED | 53 tests, cross-validated against PyJWT both ways |
| `common/passwords.py` | 105 | VERIFIED | 19 tests, including 8 malformed-hash cases |
| `common/validation.py` | 281 | VERIFIED | 84 tests |
| `common/shuffle.py` | 113 | VERIFIED | 21 tests, chi-square uniformity over 6,000 shuffles |
| `common/aws.py` | 160 | VERIFIED | dependency-free serializer round-trip tested |
| `common/auth_guard.py` | 66 | VERIFIED | via handler tests |
| `common/router.py` | 74 | VERIFIED | 12 tests |
| `common/responses.py`, `logging_utils.py`, `ids.py`, `config.py`, `errors.py` | ~320 | VERIFIED | via handler tests |
| `auth/handler.py` | 215 | VERIFIED | 27 tests |
| `exams/handler.py` | 183 | VERIFIED | via the flow tests |
| `submissions/handler.py` | 362 | VERIFIED | 29 flow tests |
| `grading/handler.py` | 238 | VERIFIED | 19 tests |
| `reports/handler.py` | 201 | VERIFIED | via the flow tests |

Line counts come from `wc -l` and the test counts from
`pytest --collect-only`; `scripts/check-docs-consistency.py` re-checks them.

### Tests — VERIFIED

```
289 passed                 (tests/unit)
14 deselected/skipped      (tests/integration, needs a deployed stack)
```

Exact breakdown, counted with `pytest --collect-only`:

| Test file | Tests |
|---|---|
| `test_validation.py` | 84 |
| `test_jwt_auth.py` | 53 |
| `test_exam_flow.py` | 29 |
| `test_auth_handler.py` | 27 |
| `test_shuffle.py` | 21 |
| `test_grading_worker.py` | 19 |
| `test_passwords.py` | 19 |
| `test_deployment_package.py` | 16 |
| `test_router_and_responses.py` | 12 |
| `test_deploy_script.py` | 9 |
| **Total** | **289** |

Also run **inside a Docker container**, where all 289 pass as well.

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

12 documents in `docs/`, plus `README.md`, `PROGRESS.md`, `WORKLOG.md`,
`SESSION_HANDOFF.md` and `evidence/README.md`.

The architecture diagram is exported to `docs/diagrams/architecture.svg`,
`.png` and `.pdf`, so it no longer exists only as Mermaid source.

### Evidence — PARTIAL

Six transcripts captured in `evidence/week1/`: the environment audit, the test
suite, template validation, Docker verification, and the two script dry-runs.

Everything that needs AWS is still outstanding, and the checklist is in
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
8. **`deploy.sh` passed the JWT signing key as `--value` on the command line** —
   command-line arguments are readable through `/proc` and show up in `ps aux`
   for the life of the call, so on a shared lab machine the key was exposed to
   any other user. Both secrets now go through a 0600 temp file with
   `--cli-input-json`, unlinked immediately and on any early exit. A regression
   test asserts no call ever passes `--value`.
9. **`docker-compose.yml` relied on the image's `WORKDIR`** — `tests`,
   `package` and `validate` started in `/` and every relative path failed.
   `working_dir: /app` is now explicit on all four repo-mounting services.
10. **`verify.sh` printed the nonsense HTTP status `000000`** — `curl -w
    '%{http_code}'` already emits `000` on failure, and the `|| echo "000"`
    appended a second one. Also fixed a misaligned status column, which matters
    because this output is submitted as evidence.
11. **The offline base image placed binaries only under `/bin`** — on Ubuntu
    `/bin` is a symlink to `/usr/bin`, so a `#!/usr/bin/env` shebang failed with
    the opaque `cannot execute: required file not found`. Both paths are now
    populated.

---

## Next steps, in order

1. Install the tools on your own machine — `docs/environment-setup.md`.
   Capture `evidence/week1/environment-audit.txt`.
2. ~~Push to GitHub~~ — done, see above.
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
