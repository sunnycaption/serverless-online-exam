"""Request authentication and authorisation.

Called at the top of every protected route. A token that passes verify_token is
still checked against the stored user record, because a signed token alone does
not prove the account still exists, is still enabled, or has not had its
password changed since the token was minted.
"""
from common import config, jwt_auth
from common import aws
from common.errors import Forbidden, Unauthorized
from common.logging_utils import get_logger

logger = get_logger(__name__)


class Principal:
    __slots__ = ("user_id", "role", "email", "claims")

    def __init__(self, user_id, role, email, claims):
        self.user_id = user_id
        self.role = role
        self.email = email
        self.claims = claims

    @property
    def is_admin(self):
        return self.role == "admin"


def authenticate(event, load_user=True):
    headers = event.get("headers") or {}
    try:
        token = jwt_auth.extract_bearer(headers)
        claims = jwt_auth.verify_token(
            token,
            config.get_jwt_secret(),
            config.jwt_issuer(),
            config.jwt_audience(),
            leeway=config.jwt_leeway_seconds(),
        )
    except jwt_auth.TokenError as exc:
        # The specific reason goes to the log; the client gets the code only.
        logger.warning("auth rejected: %s" % exc, extra={"extra_fields": {"reason": exc.code}})
        raise Unauthorized("Authentication failed", code=exc.code)

    principal = Principal(claims["sub"], claims["role"], claims.get("email"), claims)
    if not load_user:
        return principal

    item = aws.table(config.table_users()).get_item(Key={"userId": principal.user_id}).get("Item")
    if not item:
        raise Unauthorized("Account no longer exists", code="ACCOUNT_MISSING")
    if item.get("status") == "disabled":
        raise Forbidden("Account is disabled", code="ACCOUNT_DISABLED")
    if int(item.get("tokenVersion", 0)) != int(claims["tv"]):
        # Password change or forced logout happened after this token was issued.
        raise Unauthorized("Token has been revoked", code="TOKEN_REVOKED")
    principal.role = item.get("role", principal.role)
    principal.email = item.get("email", principal.email)
    return principal


def require_admin(principal):
    if not principal.is_admin:
        raise Forbidden("Administrator role required", code="ADMIN_REQUIRED")
    return principal
