# Deployment guide

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

---

## 1. One-page version

```bash
source scripts/set-aws-creds.sh        # paste Learner Lab credentials, Ctrl-D
export AWS_REGION=us-east-1
export OWNER_TAG=24110059
export ALERT_EMAIL=your.email@example.com    # optional but needed for SNS evidence

bash infra/deploy.sh                   # builds, uploads, deploys, redeploys the stage
bash infra/verify.sh                   # 40+ checks against the live stack

export API_BASE_URL="$(aws cloudformation describe-stacks \
  --stack-name serverless-online-exam-dev \
  --query "Stacks[0].Outputs[?OutputKey=='ApiBaseUrl'].OutputValue" --output text)"
pytest tests/integration -v
```

Section 4 puts an exam into it. At the end of the session:

```bash
bash infra/cleanup.sh                  # asks for typed confirmation, see section 8
```

`scripts/run-week4.sh` does all of this from AWS CloudShell in the lab, without pasted
credentials: it deletes the old system, builds a new one, tests it, opens a sample exam and
writes every step to `evidence/week4/`.

## 2. What `deploy.sh` does, and why each step is there

1. **Preflight.** Checks the AWS CLI exists, refuses any region other than
   us-east-1 or us-west-2, and prints the Account ID, region and UTC time — the
   three things the assignment requires evidence to show. It also stops when the reports
   bucket of a deleted stack is still there, because a new stack cannot take it over.
2. **Locates `LabRole`.** Tries `iam:GetRole`; if denied (normal in the lab),
   falls back to `arn:aws:iam::<account>:role/LabRole`.
3. **Validates the template** with `infra/validate_template.py`. It catches
   things `aws cloudformation validate-template` does not: IAM resources,
   concurrency above 10, missing tags, DynamoDB attribute mismatches, missing
   environment variables, and API routes that no handler implements. Validating
   before uploading anything is much cheaper than a failed stack.
4. **Creates the JWT signing key** as an SSM SecureString if absent, then
   **reads it back with decryption**. Failing here costs seconds; failing inside
   Lambda after the stack is up costs a debugging session.
5. **Creates the admin registration code**, also an SSM SecureString, and prints
   the command to read it.
6. **Builds five zips** with `infra/package.sh`. No `pip install`: each zip is
   `handler.py` plus `common/`, 21 to 24 KB.
7. **Creates the code bucket** (private, encrypted, tagged) if absent. After a clean-up
   S3 may not have released the name yet; then the script tries again for up to five
   minutes.
8. **Uploads each zip and the exam page under a content-hash key.** This matters:
   uploading to a fixed key would leave CloudFormation seeing no change and the old code
   still running. The hash in the key is what makes an update actually update.
9. **Deploys the stack.** The template goes through the code bucket, because AWS
   takes no more than 51,200 bytes of template directly. No `--capabilities` flag
   is needed, because the template creates no IAM resources.
10. **Explicitly redeploys the API stage.** `AWS::ApiGateway::Deployment` is an
    immutable snapshot: editing the OpenAPI body updates the `RestApi` but does
    **not** replace the Deployment, so the stage would keep serving the old
    routes. An explicit `create-deployment` after every update is the simplest
    reliable fix.
11. **Prints the outputs** and the next commands.

## 2a. The scripts have been dry-run, not just written

`deploy.sh` makes about 20 AWS calls in a specific order, and `verify.sh` runs about
40 checks. A single malformed argument in either costs a whole lab session to
discover, so both were executed end to end against
`tests/harness/mock_aws.py`, a stand-in CLI that answers every call and records
its exact argument vector.

What that confirmed:

* `deploy.sh` completes and exits 0, including the path where the lab denies
  `iam:GetRole` and the conventional `LabRole` ARN has to be assumed;
* all parameter overrides match parameters the template actually declares,
  and every template parameter without a `Default` is supplied;
* the ordering is safe: identity, then validate, then upload, then deploy, then
  redeploy the stage, with the signing key proven readable before anything
  depends on it;
* the five zips and the page go to distinct content-hash keys, each matching its
  `CodeKey*` override;
* a region outside us-east-1 / us-west-2 is refused *before* anything is
  created;
* no secret is ever passed on a command line;
* `verify.sh` runs all fourteen sections without a shell error.

`cleanup.sh` and `run-week4.sh` were run in the same way. The regression tests keep this
true. Those of `deploy.sh` and `run-week4.sh` need Linux and are skipped on Windows:

```bash
python3 -m pytest tests/unit/test_deploy_script.py tests/unit/test_cleanup_script.py \
  tests/unit/test_run_week4.py -v
```

This says nothing about whether **AWS** accepts the calls — only a real
deployment shows that. It does mean the script's own bugs are already out.

## 3. What gets created

41 CloudFormation resources:

| Type | Count | Notes |
|---|---|---|
| DynamoDB tables | 4 | on-demand, SSE, 3 GSIs in total, TTL on submissions |
| Lambda functions | 5 | `LabRole`, no VPC, no layers, reserved concurrency on each |
| CloudWatch log groups | 5 | 7-day retention, declared so retention is controlled |
| API Gateway | 3 | RestApi, Deployment, Stage with throttling |
| Lambda permissions | 4 | resource policies, not IAM roles |
| SQS queues | 2 | grading + DLQ, `maxReceiveCount: 3` |
| Event source mapping | 1 | batches of up to 100, `ReportBatchItemFailures` |
| S3 bucket + policy | 2 | private, AES256, TLS-only, lifecycle |
| SNS topic (+ subscription) | 1–2 | subscription only if `ALERT_EMAIL` is set |
| CloudWatch alarms | 12 | all wired to SNS |
| CloudWatch dashboard | 1 | not created with `DASHBOARD=off` |

## 4. First-time setup after deploying

```bash
export API_BASE_URL="$(aws cloudformation describe-stacks \
  --stack-name serverless-online-exam-dev \
  --query "Stacks[0].Outputs[?OutputKey=='ApiBaseUrl'].OutputValue" --output text)"

# Admin accounts can read answer keys, so creating one needs the gate code.
export ADMIN_REGISTRATION_CODE="$(aws ssm get-parameter \
  --name /serverless-online-exam/dev/admin-code --with-decryption \
  --query Parameter.Value --output text)"

python3 scripts/create-exam.py scripts/sample-exam.json      # needs: pip install requests
echo "$API_BASE_URL/app"                                     # the page for students
```

The script registers an administrator with a random password, creates the exam in the file
and opens it to students. For other questions write a file like the sample. With
`--close-others` every other open exam is closed.

Confirm the SNS subscription from your inbox, or no alarm email will arrive.

## 5. Demonstrating it works

Open the page, create an account and sit the exam. A second account gets the same
questions in another order. The same with curl, to see the raw answers:

```bash
EXAM=ex_...      # printed by create-exam.py

# A student sits the exam
curl -s -X POST "$API_BASE_URL/auth/register" -H 'Content-Type: application/json' \
  -d '{"email":"student@example.com","password":"Str0ng!pass","fullName":"Test Student"}'
STOKEN="$(curl -s -X POST "$API_BASE_URL/auth/login" -H 'Content-Type: application/json' \
  -d '{"email":"student@example.com","password":"Str0ng!pass"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["accessToken"])')"

# Note: no answerIndex anywhere in this response
curl -s -X POST "$API_BASE_URL/exams/$EXAM/start" -H "Authorization: Bearer $STOKEN" | python3 -m json.tool
```

Three more checks:

```bash
# 1. The answer key is never served to a student
curl -s -X POST "$API_BASE_URL/exams/$EXAM/start" -H "Authorization: Bearer $STOKEN" \
  | grep -c answerIndex        # expect 0

# 2. A tampered token is rejected
curl -s -o /dev/null -w '%{http_code}\n' "$API_BASE_URL/exams" \
  -H "Authorization: Bearer ${STOKEN%????}AAAA"      # expect 401

# 3. Admin role cannot be self-assigned
curl -s -o /dev/null -w '%{http_code}\n' -X POST "$API_BASE_URL/auth/register" \
  -H 'Content-Type: application/json' \
  -d '{"email":"attacker@example.com","password":"Str0ng!pass","fullName":"A","role":"admin"}'
                                                      # expect 403
```

## 6. Updating a deployed stack

Re-run `bash infra/deploy.sh`. It rebuilds, re-hashes, re-uploads and
re-deploys. Changing only Python code still produces new content hashes, so the
functions update.

## 7. Known failure modes

| Error | Cause | Fix |
|---|---|---|
| `ExpiredToken` / `InvalidClientTokenId` | lab credentials expired | restart the lab, `source scripts/set-aws-creds.sh` |
| `ROLLBACK_COMPLETE` on first create | a resource failed; a stack in this state cannot be updated | `aws cloudformation delete-stack`, fix, redeploy |
| `AlreadyExists` on a log group | a previous stack was deleted but Lambda recreated its log group | `bash infra/cleanup.sh` removes them, or delete manually |
| `s3://…-reports-… is left over from a deleted stack` | the reports bucket is `Retain` on purpose and has a fixed name | copy the results you need, then `bash infra/cleanup.sh --all` and deploy again |
| `the name is not free again yet` | S3 has not released the name of the code bucket after `cleanup.sh --all` | nothing to do, `deploy.sh` tries again for up to five minutes |
| `/app` answers `502 PAGE_UNAVAILABLE` | API Gateway could not read the page from S3 | re-run `deploy.sh`; `bash scripts/run-week4.sh labrole` shows whether API Gateway may use `LabRole` |
| `User is not authorized to perform iam:CreateRole` | should be impossible | the template creates no roles; if you see this, something was added — run `infra/validate_template.py` |
| `CloudWatch Logs role ARN must be set in account settings` | API Gateway execution logging enabled | the template deliberately omits `LoggingLevel`; do not add it in the lab |
| `Reserved concurrency exceeds account limit` | reservations leave under 100 unreserved | lower the reserved values |
| API returns 403 `Missing Authentication Token` | the path does not exist on the stage | run `aws apigateway create-deployment`, or re-run `deploy.sh` |
| Lambda 500 on every request, log says `JWT_SECRET_PARAM` | SSM parameter missing or unreadable | re-run `deploy.sh`; it checks read-back |
| `aws cloudformation deploy` hangs | waiting on a resource | watch `describe-stack-events` in another terminal |

## 8. Cleanup

The assignment requires resources to be stopped or deleted after each session.

```bash
bash infra/cleanup.sh          # requires typing the stack name
bash infra/cleanup.sh --all    # the same, and nothing is kept
```

Deleted: tables and all rows, queues, functions, API, alarms, dashboard, log
groups.

**Kept without `--all`:** the reports bucket (`DeletionPolicy: Retain`, so exported
results survive a teardown), the code bucket, and the two SSM parameters. A new stack
cannot take over the reports bucket, so `--all` has to come before the next deployment.

**With `--all`** both buckets go with every stored version, and so do the parameters. The
script then asks AWS for twelve kinds of resources, one line for each. It ends with an
error if anything is left, or if a service does not answer. It can be started again after
an interruption.

Cost Explorer is about a day behind, so the last bill has to be read a day later
(`docs/cost-estimation.md` section 8).
