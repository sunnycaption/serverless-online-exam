"""Runtime configuration.

Every value comes from an environment variable set by CloudFormation, except the
JWT signing secret, which is read from SSM Parameter Store (SecureString) at cold
start so that it never appears in the CloudFormation template, in the stack
parameters, in git, or in the Lambda console.

For local unit tests the secret can be injected with the JWT_SECRET env var.
"""
import os

_secret_cache = None
_admin_code_cache = None


def env(name, default=None, required=False):
    value = os.environ.get(name, default)
    if required and not value:
        raise RuntimeError("Missing required environment variable: %s" % name)
    return value


def table_users():
    return env("USERS_TABLE", required=True)


def table_exams():
    return env("EXAMS_TABLE", required=True)


def table_questions():
    return env("QUESTIONS_TABLE", required=True)


def table_submissions():
    return env("SUBMISSIONS_TABLE", required=True)


def grading_queue_url():
    return env("GRADING_QUEUE_URL", required=True)


def reports_bucket():
    return env("REPORTS_BUCKET", required=True)


def alerts_topic_arn():
    return env("ALERTS_TOPIC_ARN", "")


def jwt_issuer():
    return env("JWT_ISSUER", "serverless-online-exam")


def jwt_audience():
    return env("JWT_AUDIENCE", "exam-api")


def jwt_ttl_seconds():
    return int(env("JWT_TTL_SECONDS", "3600"))


def jwt_leeway_seconds():
    """Clock skew tolerance. Kept small on purpose: Lambda clocks are NTP-synced."""
    return int(env("JWT_LEEWAY_SECONDS", "5"))


def pbkdf2_iterations():
    return int(env("PBKDF2_ITERATIONS", "210000"))


def stage():
    return env("STAGE", "dev")


def log_level():
    return env("LOG_LEVEL", "INFO").upper()


def max_body_bytes():
    return int(env("MAX_BODY_BYTES", "65536"))


def submission_ttl_days():
    return int(env("SUBMISSION_TTL_DAYS", "90"))


def get_jwt_secret():
    """Resolve the HMAC signing key once per Lambda execution environment.

    Order of resolution:
      1. JWT_SECRET env var (unit tests, local docker runs)
      2. SSM Parameter Store SecureString named by JWT_SECRET_PARAM
    """
    global _secret_cache
    if _secret_cache is not None:
        return _secret_cache

    direct = os.environ.get("JWT_SECRET")
    if direct:
        _secret_cache = direct.encode("utf-8")
        return _secret_cache

    param_name = os.environ.get("JWT_SECRET_PARAM")
    if not param_name:
        raise RuntimeError("Neither JWT_SECRET nor JWT_SECRET_PARAM is configured")

    from common import aws  # local import keeps boto3 out of the import path for pure tests

    resp = aws.ssm().get_parameter(Name=param_name, WithDecryption=True)
    value = resp["Parameter"]["Value"]
    if len(value) < 32:
        raise RuntimeError("JWT secret is shorter than 32 characters; refusing to start")
    _secret_cache = value.encode("utf-8")
    return _secret_cache


def get_admin_registration_code():
    """Shared code required to register an account with the admin role.

    Returns "" when no code is configured, which means admin self-registration
    is DISABLED. That is the secure default: without this gate, anyone who can
    reach POST /auth/register could create an administrator simply by sending
    role: "admin", which would hand them the whole question bank including the
    answer keys.

    Resolution order mirrors get_jwt_secret: the ADMIN_REGISTRATION_CODE env var
    for tests and local runs, otherwise an SSM SecureString named by
    ADMIN_CODE_PARAM.
    """
    global _admin_code_cache
    if _admin_code_cache is not None:
        return _admin_code_cache

    direct = os.environ.get("ADMIN_REGISTRATION_CODE")
    if direct:
        _admin_code_cache = direct
        return _admin_code_cache

    param_name = os.environ.get("ADMIN_CODE_PARAM")
    if not param_name:
        _admin_code_cache = ""
        return _admin_code_cache

    from common import aws

    try:
        response = aws.ssm().get_parameter(Name=param_name, WithDecryption=True)
        _admin_code_cache = response["Parameter"]["Value"]
    except Exception:  # noqa: BLE001 - a missing code must fail closed, not open
        _admin_code_cache = ""
    return _admin_code_cache


def reset_secret_cache():
    """Test helper."""
    global _secret_cache, _admin_code_cache
    _secret_cache = None
    _admin_code_cache = None
_admin_code_cache = None
