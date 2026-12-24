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

At the end of the session:

```bash
bash infra/cleanup.sh                  # asks for typed confirmation
```

## 2. What `deploy.sh` does, and why each step is there

1. **Preflight.** Checks the AWS CLI exists, refuses any region other than
   us-east-1 or us-west-2, and prints the Account ID, region and UTC time — the
   three things the assignment requires evidence to show.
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
   `handler.py` plus `common/`, about 21 KB.
7. **Creates the code bucket** (private, encrypted, tagged) if absent.
8. **Uploads each zip under a content-hash key.** This matters: uploading to a
   fixed key would leave CloudFormation seeing no change and the old code still
   running. The hash in the key is what makes an update actually update.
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
* the five zips go to distinct content-hash keys, each matching its
  `CodeKey*` override;
* a region outside us-east-1 / us-west-2 is refused *before* anything is
  created;
* no secret is ever passed on a command line;
* `verify.sh` runs all fourteen sections without a shell error.

The regression tests in `tests/unit/test_deploy_script.py` keep this true. They
need Linux and are skipped on Windows:

```bash
python3 -m pytest tests/unit/test_deploy_script.py -v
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
| CloudWatch dashboard | 1 | |

## 4. First-time setup after deploying

```bash
export API_BASE_URL="$(aws cloudformation describe-stacks \
  --stack-name serverless-online-exam-dev \
  --query "Stacks[0].Outputs[?OutputKey=='ApiBaseUrl'].OutputValue" --output text)"

# Admin accounts can read answer keys, so creating one needs the gate code.
CODE="$(aws ssm get-parameter --name /serverless-online-exam/dev/admin-code \
          --with-decryption --query Parameter.Value --output text)"

curl -s -X POST "$API_BASE_URL/auth/register" -H 'Content-Type: application/json' \
  -d "{\"email\":\"admin@example.com\",\"password\":\"Str0ng!pass\",
       \"fullName\":\"Le Thi Thanh Thuy\",\"role\":\"admin\",\"adminCode\":\"$CODE\"}"

TOKEN="$(curl -s -X POST "$API_BASE_URL/auth/login" -H 'Content-Type: application/json' \
  -d '{"email":"admin@example.com","password":"Str0ng!pass"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["accessToken"])')"

EXAM="$(curl -s -X POST "$API_BASE_URL/exams" -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"title":"Cloud Computing Midterm","durationMinutes":30,"passScore":50}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["exam"]["examId"])')"
echo "Exam: $EXAM"

curl -s -X POST "$API_BASE_URL/exams/$EXAM/questions" -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"questions":[
    {"text":"Which AWS service runs code without managing servers?",
     "options":["AWS Lambda","Amazon EC2","Amazon ECS","AWS Batch"],"answerIndex":0,"points":1},
    {"text":"Which service is a managed NoSQL key-value database?",
     "options":["Amazon RDS","Amazon DynamoDB","Amazon Redshift","Amazon Neptune"],
     "answerIndex":1,"points":1}]}'

curl -s -X POST "$API_BASE_URL/exams/$EXAM/status" -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' -d '{"status":"published"}'
```

Confirm the SNS subscription from your inbox, or no alarm email will arrive.

## 5. Demonstrating it works

```bash
# A student sits the exam
curl -s -X POST "$API_BASE_URL/auth/register" -H 'Content-Type: application/json' \
  -d '{"email":"student@example.com","password":"Str0ng!pass","fullName":"Test Student"}'
STOKEN="$(curl -s -X POST "$API_BASE_URL/auth/login" -H 'Content-Type: application/json' \
  -d '{"email":"student@example.com","password":"Str0ng!pass"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["accessToken"])')"

# Note: no answerIndex anywhere in this response
curl -s -X POST "$API_BASE_URL/exams/$EXAM/start" -H "Authorization: Bearer $STOKEN" | python3 -m json.tool
```

Three things worth showing in the demo video:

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
| `BucketAlreadyExists` | bucket names are globally unique | the name includes the account id, so this means a leftover from a previous stack; it is `Retain` on purpose |
| `User is not authorized to perform iam:CreateRole` | should be impossible | the template creates no roles; if you see this, something was added — run `infra/validate_template.py` |
| `CloudWatch Logs role ARN must be set in account settings` | API Gateway execution logging enabled | the template deliberately omits `LoggingLevel`; do not add it in the lab |
| `Reserved concurrency exceeds account limit` | reservations leave under 100 unreserved | lower the reserved values |
| API returns 403 `Missing Authentication Token` | the path does not exist on the stage | run `aws apigateway create-deployment`, or re-run `deploy.sh` |
| Lambda 500 on every request, log says `JWT_SECRET_PARAM` | SSM parameter missing or unreadable | re-run `deploy.sh`; it checks read-back |
| `aws cloudformation deploy` hangs | waiting on a resource | watch `describe-stack-events` in another terminal |

## 8. Cleanup

The assignment requires resources to be stopped or deleted after each session.

```bash
bash infra/cleanup.sh        # requires typing the stack name
```

Deleted: tables and all rows, queues, functions, API, alarms, dashboard, log
groups.

**Kept on purpose:** the reports bucket (`DeletionPolicy: Retain`, so exported
results survive a teardown), the code bucket, and the two SSM parameters.
Delete them by hand if you want them gone:

```bash
aws s3 rm "s3://serverless-online-exam-dev-reports-$(aws sts get-caller-identity --query Account --output text)" --recursive
aws ssm delete-parameter --name /serverless-online-exam/dev/jwt-secret
aws ssm delete-parameter --name /serverless-online-exam/dev/admin-code
```

Record the final cost in `docs/cost-estimation.md` section 8 before deleting
anything, because Cost Explorer attributes cost to resources that existed.
