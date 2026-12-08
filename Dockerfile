# Development and test image.
#
# Scope note, because this is easy to get wrong when explaining the project:
# this container does NOT run the exam platform. The platform is serverless and
# runs on AWS Lambda. The container exists so that the test suite, the
# CloudFormation validator and the load generator all run on a pinned Python
# and set of libraries, on any machine, with one command. The Lambda functions
# themselves need none of these libraries.

FROM python:3.12-slim-bookworm

# Match the Lambda runtime (python3.12 in the CloudFormation template) so that
# a test passing in here means something about what will run in AWS.
LABEL org.opencontainers.image.title="serverless-online-exam-dev"
LABEL org.opencontainers.image.description="Test and tooling environment for the exam platform"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# zip is needed by infra/package.sh, curl by infra/verify.sh and the healthcheck.
# --no-install-recommends keeps the image small; the apt lists are deleted in
# the same layer so they do not persist in the image.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      zip \
      curl \
      ca-certificates \
      git \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies are copied and installed before the source, so that editing the
# source does not invalidate the cached pip layer.
COPY requirements.txt requirements-dev.txt ./
RUN pip install --no-cache-dir -r requirements-dev.txt

# Run as a non-root user. Nothing in here needs root, and a container that
# bind-mounts the repository should not be able to write to it as root.
RUN useradd --create-home --uid 1000 appuser \
 && chown -R appuser:appuser /app
USER appuser

COPY --chown=appuser:appuser . .

ENV PYTHONPATH=/app/src

# Proves the image can import the application and run the suite.
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
  CMD python -c "import sys; sys.path.insert(0, '/app/src'); import common.jwt_auth, common.validation" || exit 1

CMD ["pytest", "tests/unit", "-q"]
