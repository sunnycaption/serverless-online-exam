# Session handoff

> A record of 9 December 2026, kept as it was written. The system has been deployed
> and measured since; the current state is in `PROGRESS.md`.

**Written:** 2026-12-09, at the end of an AI-assisted session. Docker was
brought up and verified, and the code was pushed to GitHub, both during the
session. AWS remains blocked, with the proof recorded below.
**Repository:** https://github.com/sunnycaption/serverless-online-exam
**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

Read this first if you are resuming work, whether you are the student or a later
AI session.

---

## 1. Where things stand in one paragraph

The entire Week 1 codebase, infrastructure template, test suite and
documentation are written and verified **offline**: 289 tests pass, the
CloudFormation template passes an 11-rule validator that was itself
mutation-tested, and the five Lambda deployment packages have been built and
proven importable exactly as Lambda loads them. **Nothing has been deployed to
AWS**, because the egress proxy blocks every AWS endpoint. The code **is** on
GitHub and the Docker environment **has** been verified. The next action is to
deploy from the student's own machine against the Learner Lab.

## 2. Repository

* **Remote:** `origin` → https://github.com/sunnycaption/serverless-online-exam
  (pushed, 16 commits, branch `main`)
* **Branch:** `main`
* **Commits:** see `git log`. Local only; nothing pushed.
* **Suggested name:** `serverless-online-exam` (no MSSV in the name, per the
  project's own naming rule).

History note: the commits were rewritten once, to remove a
`Co-Authored-By: Claude` trailer and to replace a placeholder author email with
the GitHub noreply address, then force-pushed. Any clone taken before
2026-12-09 15:00 is stale; resynchronise with:

```bash
git fetch origin && git reset --hard origin/main
```

## 3. Project structure

```
src/        2,623 lines, 16 modules. common/ is copied into every function zip.
infra/      template-week1.yaml (41 resources), deploy/verify/cleanup/package,
            validate_template.py
scripts/    set-aws-creds.{sh,ps1}, check-env.sh, cost_model.py
tests/      unit/ 289 tests, integration/ 14 (need a live stack), fakes.py,
            harness/ mock AWS CLI
load-tests/ locustfile, seed_users, concurrency_model, analyze_results,
            fetch_cloudwatch
docs/       12 documents, diagrams/ (architecture in SVG, PNG and PDF)
evidence/   empty; checklist in evidence/README.md
```

## 4. Environment status

| Thing | State in the AI session | What you need to do |
|---|---|---|
| Python 3.13 | available | 3.10+ on your machine is fine |
| pytest, PyJWT, PyYAML, requests | available | `pip install -r requirements-dev.txt` |
| boto3, locust, bcrypt | **not installed**, no network | install them; none is needed by Lambda |
| AWS CLI | **not installed**, cannot be | install v2 |
| Docker | **daemon started and verified**; 289 tests ran in a container | start Docker Desktop |
| Docker registry | **403 from the proxy**; base image assembled with `scripts/build-offline-base-image.sh` | normal `docker compose build` works for you |
| GitHub (`gh` 2.89.0) | installed, **no account linked to claude.ai** | connect GitHub in claude.ai → Settings → Connectors |
| AWS credentials | sandbox only, not the lab | `source scripts/set-aws-creds.sh` |

## 5. AWS authentication

**No credentials are stored anywhere in this repository**, and none were used.
`.gitignore` excludes `.env`, `aws-creds.*` and `load-tests/tokens.json`.

Get credentials from the Learner Lab each session: **AWS Details → AWS CLI →
Show**, then `source scripts/set-aws-creds.sh` (Bash) or
`. .\scripts\set-aws-creds.ps1` (PowerShell). The leading `source` or `.`
matters.

## 6. AWS resources created so far

**None.** Nothing exists in any AWS account from this session.

After `infra/deploy.sh` the stack `serverless-online-exam-dev` will hold 41
resources; `docs/deployment-guide.md` section 3 lists them.

## 7. Files that matter most

| File | Why |
|---|---|
| `PROGRESS.md` | the authoritative state of every item |
| `infra/template-week1.yaml` | the whole infrastructure |
| `infra/deploy.sh` | the deployment path; read it before running it |
| `infra/validate_template.py` | run this before every deploy |
| `src/common/jwt_auth.py` | the security centrepiece; most likely to be examined |
| `src/common/shuffle.py` | anti-cheating |
| `src/grading/handler.py` | idempotency and failure handling |
| `tests/fakes.py` | why the tests are meaningful offline |
| `docs/load-test-plan.md` | the capacity argument, and where measurements go |
| `docs/cost-estimation.md` | prices verified 2026-12-09 |
| `docs/ai-assistance.md` | the declaration, and the viva study list |

## 8. Known issues and gaps

1. **No CORS.** A browser preflight gets 403. Fix in `docs/api-design.md`
   section 5. Not needed for curl, the tests or Locust.
2. **`LabRole` is over-privileged.** Forced by the lab. Discussed in
   `docs/security.md` section 8, including what least privilege would look like.
3. **The admin registration code is a shared bearer secret.** Better than the
   open door it replaced, weaker than per-admin invitations.
4. **No refresh tokens.** A one-hour token outlives a 30-minute exam.
5. **`questionCount` can drift** if a question is deleted directly in DynamoDB.
6. **Measured figures are missing everywhere**, by design. Sections awaiting
   data are blank.

## 9. Things that were tried and did not work

* **`pip install boto3`** — DNS resolution fails; no package registry access.
  Worked around by making the code lazily import boto3 and writing a
  dependency-free DynamoDB serializer, so the modules are testable without it.
* **`docker info`** — no daemon socket at first. **Resolved**: `dockerd`,
  `containerd` and `runc` were installed, so the daemon was started by hand.
* **`docker pull`** — `registry-1.docker.io` and `public.ecr.aws` both return
  403 from the egress proxy. Worked around by assembling a base image from the
  host filesystem with `docker import`; see
  `scripts/build-offline-base-image.sh`.
* **AWS endpoints** — every one returns `curl: (56) CONNECT tunnel failed,
  response 403`, while `github.com` responds, which proves it is a policy
  denial and not a broken proxy. Not retried, as the proxy documentation
  directs. Worked around for the scripts only, by dry-running them against
  `tests/harness/mock_aws.py`.
* **`gh auth status`** — reported `GH_TOKEN` invalid throughout, yet
  `gh api user` worked once the account was connected, so do not trust
  `auth status` here. **Resolved**: the account was connected in claude.ai, the
  repository created by hand (the App cannot create one: `403 Resource not
  accessible by integration`), and the Claude GitHub App installed on it. Only
  after all three did `git push` succeed.
* **`git push`** — a `fatal: expected 'acknowledgments'` line followed by
  `push negotiation failed; proceeding anyway` looks like a failure but is not.
  The line that matters is `* [new branch] main -> main`.
* **YAML anchors in the CloudFormation template** — they parse locally but
  CloudFormation rejects aliases outright. Expanded into explicit blocks; the
  validator now refuses anchors so this cannot recur.
* **`python3 -I` for the package import test** — `-I` implies `-P`, which stops
  Python prepending the script directory to `sys.path`, so the handler was not
  importable. Changed to `-E -s`.

## 10. Exact next actions

```bash
# 1. Unpack and check
cd serverless-online-exam
bash scripts/check-env.sh | tee evidence/week1/environment-audit.txt
python3 -m pytest tests/unit -q              # expect 289 passed
python3 infra/validate_template.py           # expect All checks passed
python3 scripts/check-docs-consistency.py    # docs vs reality

# 1b. Docker (normal path, since you have a network)
docker compose build
docker compose run --rm tests                # expect 289 passed
# If your network blocks Docker Hub:
#   bash scripts/build-offline-base-image.sh

# 2. GitHub — already done; just resynchronise if you have an old clone
git fetch origin && git reset --hard origin/main

# 3. Deploy
source scripts/set-aws-creds.sh
export AWS_REGION=us-east-1 OWNER_TAG=24110059 ALERT_EMAIL=you@example.com
bash infra/deploy.sh 2>&1 | tee evidence/week1/deploy-output.txt
bash infra/verify.sh  2>&1 | tee evidence/week1/verify-output.txt

# 4. Confirm the SNS email subscription from your inbox

# 5. Seed and test
export API_BASE_URL="$(aws cloudformation describe-stacks \
  --stack-name serverless-online-exam-dev \
  --query "Stacks[0].Outputs[?OutputKey=='ApiBaseUrl'].OutputValue" --output text)"
export ADMIN_REGISTRATION_CODE="$(aws ssm get-parameter \
  --name /serverless-online-exam/dev/admin-code --with-decryption \
  --query Parameter.Value --output text)"
pytest tests/integration -v | tee evidence/week1/integration-tests.txt

# 6. Capture evidence per evidence/README.md, then
bash infra/cleanup.sh
```

## 11. Do not do these

* Do not mark anything VERIFIED in `PROGRESS.md` without a result to show.
* Do not commit credentials, `.env`, or `load-tests/tokens.json`.
* Do not add an IAM resource to the template.
* Do not add `LoggingLevel` to the API stage.
* Do not raise reserved concurrency above 10.
* Do not delete the reports bucket before checking whether its CSVs are evidence.
* Do not run the 1,000-user load test without agreeing the cost (~$0.10 per run).
* Do not delete the repository, the branch, or commit history.
* Do not change the repository from private to public without deciding to.

---

## Prompt to continue in a new AI session

> I am continuing the Capstone project "Serverless Online Multiple-Choice Exam
> Platform" (student Lê Thị Thanh Thúy, 24110059, Team Leader). The repository
> is attached. Read `SESSION_HANDOFF.md` and `PROGRESS.md` first; they are
> accurate.
>
> State: all Week 1 code, the CloudFormation template, 289 passing tests and the
> documentation are complete and verified offline. The code is on GitHub and the
> Docker environment is verified. Nothing is deployed to AWS; `PROGRESS.md`
> records why, with proof.
>
> I now have [describe what you have: AWS Learner Lab credentials / Docker
> running / GitHub access / deployment output / load-test results].
>
> Please continue from step N of `PROGRESS.md` "Next steps". Keep the same
> conventions: distinguish COMPLETED from VERIFIED, never record a result that
> was not actually produced, leave sections awaiting measurement blank rather
> than filling them with plausible numbers, and label AI-assisted work in
> `WORKLOG.md` without inventing my hours.
