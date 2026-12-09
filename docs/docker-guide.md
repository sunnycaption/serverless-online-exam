# Docker guide

**Student:** Lê Thị Thanh Thúy — **Student ID:** 24110059

---

## 1. What Docker is for here, and what it is not

The container does **not** run the exam platform. The platform is serverless: it
runs on AWS Lambda. Being clear about this matters, because "containerise the
app" is the wrong mental model for a serverless project and it is the kind of
thing an examiner will probe.

The container exists so that the **test suite, the template validator and the
load generator** run on a pinned Python and a pinned set of libraries, on any
machine, with one command. It is a reproducible toolbox, not a runtime.

The image uses `python:3.12-slim-bookworm` to match the `python3.12` Lambda
runtime in the CloudFormation template, so a test passing in the container says
something meaningful about what will run in AWS.

## 2. Why there is no LocalStack

A reasonable reviewer will ask. The decision was deliberate, not an omission.

The risky parts of this system are:

* IAM permissions (`LabRole` and what it can reach),
* Lambda **reserved concurrency** and the throttling it produces,
* API Gateway **stage throttling**,
* DynamoDB **conditional writes** under genuine concurrency,
* SQS **visibility timeouts**, redrive, and at-least-once delivery.

A local emulator reproduces none of these faithfully. It would give confidence
about exactly the things that are not in doubt (does my code call `put_item`
correctly?) while saying nothing about the things that are. It would also add a
large dependency, a second set of version skew, and a new failure mode.

What is used instead:

* **`tests/fakes.py`** — in-memory DynamoDB, SQS, S3, SNS and SSM that interpret
  the real `UpdateExpression`, `ConditionExpression`, `ProjectionExpression` and
  GSI projections. 280 tests run offline in about 4 seconds. They model index
  projections, so reading an attribute a real GSI does not project fails the
  test rather than passing locally and breaking in AWS.
* **`tests/integration/test_live_api.py`** — the same flows against the real
  deployed stack, where IAM, throttling and queues are genuine.

The split is deliberate: fakes for logic, real AWS for infrastructure
behaviour, and nothing in between pretending to be both.

## 3. Services

```bash
docker compose config --services     # tests, package, validate
docker compose config --profiles     # load, tools
```

| Service | Profile | Purpose |
|---|---|---|
| `tests` | default | run the offline suite |
| `package` | default | build the five Lambda zips |
| `validate` | default | run the CloudFormation validator |
| `locust` | `load` | Locust web UI on port 8089 |
| `loadtest` | `load` | headless load test writing CSV |
| `shell` | `tools` | interactive shell with AWS credentials passed through |

## 4. Commands

```bash
docker compose build                        # build the image
docker compose run --rm tests               # run the test suite
docker compose run --rm validate            # validate the template
docker compose run --rm package             # build the zips into ./build
docker compose run --rm tests pytest tests/unit/test_jwt_auth.py -v
docker compose run --rm tests pytest tests/unit -q --cov=src --cov-report=term-missing
```

Interactive shell, with host credentials passed in as environment variables
rather than baked into the image:

```bash
source scripts/set-aws-creds.sh
docker compose --profile tools run --rm shell
```

Load testing:

```bash
export API_BASE_URL=https://abc123.execute-api.us-east-1.amazonaws.com/dev
docker compose --profile load up locust         # then open http://localhost:8089
USERS=500 docker compose --profile load run --rm loadtest
```

Housekeeping:

```bash
docker compose ps
docker compose logs -f locust
docker compose down
docker compose down --rmi local --volumes        # also remove the image
docker image prune -f
```

## 5. Image design choices

| Choice | Reason |
|---|---|
| `python:3.12-slim-bookworm` | matches the Lambda runtime; slim keeps the image small |
| `requirements*.txt` copied before the source | editing source does not invalidate the cached pip layer |
| `--no-install-recommends` and apt lists deleted in the same layer | a layer is immutable, so deleting in a later layer would not shrink the image |
| Non-root `appuser` (uid 1000) | nothing here needs root, and the repository is bind-mounted |
| `PYTHONDONTWRITEBYTECODE=1` | no `.pyc` files written into the mounted repository |
| `HEALTHCHECK` importing the application | proves the image can actually load the code |
| `.dockerignore` excludes `.env`, `aws-creds.*`, `*.pem` | **a secret copied into a layer stays in that layer even if deleted later** |

## 5a. When the network blocks Docker Hub

University and corporate networks often block `registry-1.docker.io`, and so
did the sandbox this project was developed in: both Docker Hub and
`public.ecr.aws` answered `403`. That makes `docker compose build` impossible,
because it cannot pull `python:3.12-slim-bookworm`.

There is a way round it that needs no registry at all:

```bash
bash scripts/build-offline-base-image.sh
```

It assembles a root filesystem from the Python already installed on the machine
— interpreter, standard library, the packages the suite needs, a small set of
shell utilities, and every shared library resolved with `ldd` — then imports it
with `docker import` and tags it `serverless-online-exam-dev:latest`, the name
the compose file expects. The result is about 152 MB and takes under a minute.

Afterwards the compose services work normally:

```bash
docker compose run --rm tests        # 289 passed
docker compose run --rm validate
docker compose run --rm package
```

**State the limitation if you use this in a report:** the image is assembled
from the host, so it does *not* verify the Dockerfile's `apt` and `pip` layers.
It verifies the compose wiring and that the suite passes in a container. Use
`docker compose build` wherever the network allows it.

Starting a daemon by hand, if Docker Desktop is not an option on Linux:

```bash
sudo dockerd --host=unix:///var/run/docker.sock --storage-driver=overlay2 &
docker info
```

## 6. Troubleshooting

| Symptom | Fix |
|---|---|
| `Cannot connect to the Docker daemon` | start Docker Desktop; `docker --version` working does not mean the daemon is up |
| `permission denied` on `/var/run/docker.sock` | `sudo usermod -aG docker $USER`, log out and back in |
| `docker compose up` says `locust` is not a service | it is behind a profile: `docker compose --profile load up locust` |
| Tests pass on the host but fail in the container | usually `PYTHONPATH`; the image sets `/app/src` |
| Port 8089 already in use | `docker compose down`, or change the mapping |
| Image build fails at `pip install` | no network in the build; check Docker's DNS or proxy settings, or use `scripts/build-offline-base-image.sh` (section 5a) |
| `docker pull` returns 403 or times out | the network blocks the registry; see section 5a |
| Container starts in `/` and relative paths fail | an image without `WORKDIR`; the compose file now sets `working_dir` explicitly, so update your copy |
| Files created by the container are root-owned | the image runs as uid 1000; if your host uid differs, `sudo chown -R $USER .` |

## 7. Verification evidence

```bash
docker --version
docker compose version
docker compose config --quiet && echo "compose file valid"
docker compose build
docker compose run --rm tests
docker compose run --rm validate
docker images | grep serverless-online-exam
```

Save that transcript to `evidence/week1/docker-verification.txt`. The meaningful
line is the test suite passing inside the container, not the version numbers.
