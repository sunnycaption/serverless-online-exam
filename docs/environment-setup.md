# Environment setup

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

---

## 1. Audit before installing anything

```bash
bash scripts/check-env.sh
```

It reports every tool, its version, whether the Docker daemon is actually
reachable, and whether AWS credentials work. Save the output to
`evidence/week1/environment-audit.txt` — it is the environment-verification
evidence the assignment asks for.

Do not reinstall a tool that is already working.

## 2. What is required, and what is not

| Tool | Needed for | Required? |
|---|---|---|
| Git | version control | yes |
| Python 3.10+ (on the Learner Lab: `python3.11`, its `python3` is 3.7) | tests, tooling, the Lambda code | yes |
| AWS CLI **v2** | everything on AWS | yes |
| `zip` | `infra/package.sh` | yes |
| `curl` | `infra/verify.sh` | yes |
| Docker Desktop | reproducible test environment | recommended |
| VS Code | editing | recommended |
| **AWS SAM CLI** | — | **no** |
| Node.js | — | no |

SAM CLI is deliberately not required. The project deploys with plain
CloudFormation through the AWS CLI, which is one less thing to install and one
less thing to go wrong inside a time-limited lab session.

## 3. Install

### Windows

```powershell
winget install --id Git.Git -e
winget install --id Python.Python.3.12 -e
winget install --id Amazon.AWSCLI -e
winget install --id Docker.DockerDesktop -e
winget install --id Microsoft.VisualStudioCode -e
```

Close and reopen the terminal so `PATH` updates. Then:

```powershell
git --version; python --version; aws --version; docker --version
```

Windows needs **Git Bash** or **WSL** for the shell scripts in `infra/` and
`scripts/`. Git Bash comes with Git; right-click in the repository folder and
choose "Git Bash Here".

### macOS

```bash
brew install git python@3.12 awscli
brew install --cask docker visual-studio-code
```

Then start Docker Desktop from Applications. Installing it does not start it.

### Ubuntu / WSL

```bash
sudo apt update && sudo apt install -y git python3 python3-pip python3-venv zip curl unzip
curl "https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip" -o awscliv2.zip
unzip -q awscliv2.zip && sudo ./aws/install && rm -rf aws awscliv2.zip
```

`apt install awscli` installs version 1. The assignment requires v2, so use the
official installer above.

## 4. Python environment

```bash
cd serverless-online-exam
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
```

`requirements.txt` is intentionally empty of packages. The Lambda functions use
only the standard library plus the boto3 that the runtime already provides, so
the deployment zip needs no `pip install` step, no layer and no container image.
Everything in `requirements-dev.txt` is for testing and tooling and is never
deployed.

Verify:

```bash
python3 -m pytest tests/unit -q          # no test may fail
python3 infra/validate_template.py       # expect "All checks passed"
```

If both pass, the environment is working. That is the check worth capturing as
evidence, not the version numbers.

## 5. Docker

```bash
docker --version
docker compose version
docker info                 # this is the one that matters
```

`docker info` failing while `docker --version` succeeds means the CLI is
installed but the **daemon is not running**. Start Docker Desktop and wait for
the whale icon to settle. Having the CLI is not the same as having Docker.

```bash
docker compose build
docker compose run --rm tests
```

See `docs/docker-guide.md`.

## 6. AWS Learner Lab credentials

1. Open the Learner Lab and click **Start Lab**. Wait for the dot to turn green.
2. Click **AWS Details**, then **Show** next to **AWS CLI**.
3. Copy the whole block beginning `[default]`.

```bash
source scripts/set-aws-creds.sh      # paste, then Ctrl-D
```

```powershell
. .\scripts\set-aws-creds.ps1        # paste, then an empty line
```

The leading `source` / `.` matters. Running the script normally starts a child
process, and the credentials vanish with it.

Verify:

```bash
aws sts get-caller-identity
```

### Things worth knowing before they waste an hour

* Credentials are **temporary** and are reissued every lab session. Expect to
  re-run this each sitting.
* A session lasts a few hours and then stops resources. Plan work in chunks.
* Only **us-east-1** and **us-west-2** are permitted by the assignment.
* `iam:CreateRole` is denied. Everything uses the existing `LabRole`, which is
  why the CloudFormation template creates no IAM resources at all.
* `iam:GetRole` may also be denied, so `deploy.sh` falls back to constructing
  the conventional `LabRole` ARN. That is expected, not an error.
* **Never** paste credentials into a file, a chat window, or a commit.
  `.gitignore` already excludes `.env` and `aws-creds.*`.

## 7. Repository and Git

```bash
git clone <your-repository-url> serverless-online-exam
cd serverless-online-exam
git status
git log --oneline -5
```

Before the first commit, set your identity:

```bash
git config user.name "Le Thi Thanh Thuy"
git config user.email "<your-github-email>"
```

Check nothing secret is staged:

```bash
git diff --cached --name-only
grep -rIn --exclude-dir=.git -E "ASIA[A-Z0-9]{16}|aws_secret_access_key" . || echo "no credentials found"
```

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `aws: command not found` | not on PATH | reopen the terminal; on Windows reinstall with winget |
| `aws --version` shows 1.x | CLI v1 from apt | install v2 with the official installer |
| `InvalidClientTokenId` | credentials expired | restart the lab, re-run `set-aws-creds` |
| `ExpiredToken` | session ended | same |
| `docker info` fails | daemon not running | start Docker Desktop |
| `permission denied` on `/var/run/docker.sock` | user not in the docker group | `sudo usermod -aG docker $USER`, then log out and back in |
| `./infra/deploy.sh: Permission denied` | not executable | `bash infra/deploy.sh` |
| `$'\r': command not found` | CRLF line endings | `git config core.autocrlf input`, re-clone, or `dos2unix infra/*.sh` |
| `ModuleNotFoundError: common` | `src` not on the path | run pytest from the repository root |
| `AccessDenied` on `iam:CreateRole` | lab restriction | expected; the template creates no roles |
