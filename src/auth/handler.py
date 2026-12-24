"""Auth function: POST /auth/register and POST /auth/login.

Email uniqueness is enforced atomically with TransactWriteItems: the user item
and an EMAIL#<address> guard item are written together under
attribute_not_exists, so two concurrent registrations for the same address
cannot both succeed. A Global Secondary Index was deliberately not used for
this: GSIs are eventually consistent, so a uniqueness check against one is a
race, and the guard item also gives login a strongly consistent single-key
lookup instead of an index query.
"""
import hashlib
import hmac

from common import aws, config, ids, jwt_auth, passwords, validation
from common.errors import Conflict, Forbidden, InternalError, TooManyRequests, Unauthorized
from common.logging_utils import get_logger, log_event
from common.responses import created, ok
from common.router import Router

logger = get_logger("auth")
aws.preload(config.get_jwt_secret, aws.ddb_client)

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_SECONDS = 900
# A fixed hash used to burn the same CPU time on a missing account as on a real
# one, so response latency does not reveal which addresses are registered.
_DUMMY_HASH = None


def _dummy_verify(password):
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = passwords.hash_password(
            "not-a-real-password-" + hashlib.sha256(b"decoy").hexdigest(),
            iterations=config.pbkdf2_iterations(),
        )
    passwords.verify_password(password, _DUMMY_HASH)


def register(event, context):
    body = validation.parse_body(event.get("body"), config.max_body_bytes())
    data = validation.validate_register(body)

    # Creating an administrator is gated. Without this, anyone able to reach
    # this public endpoint could grant themselves the admin role just by asking
    # for it, and admins can read the question bank with its answer keys.
    # Fails closed: when no code is configured, admin registration is refused.
    if data["role"] == "admin":
        expected = config.get_admin_registration_code()
        provided = data.get("adminCode") or ""
        if not expected:
            log_event(logger, "admin registration refused: no code configured")
            raise Forbidden(
                "Administrator registration is disabled on this deployment",
                code="ADMIN_REGISTRATION_DISABLED",
            )
        # Constant-time comparison, so the code cannot be guessed byte by byte.
        if not hmac.compare_digest(provided, expected):
            log_event(logger, "admin registration refused: wrong code")
            raise Forbidden("Invalid administrator registration code",
                            code="ADMIN_CODE_INVALID")

    user_id = ids.new_id("u_")
    created_at = ids.now_iso()
    users_table = config.table_users()

    user_item = {
        "userId": user_id,
        "email": data["email"],
        "fullName": data["fullName"],
        "role": data["role"],
        "passwordHash": passwords.hash_password(
            data["password"], iterations=config.pbkdf2_iterations()
        ),
        "status": "active",
        "tokenVersion": 0,
        "failedAttempts": 0,
        "lockedUntil": 0,
        "createdAt": created_at,
    }
    guard_item = {
        "userId": ids.email_key(data["email"]),
        "recordType": "emailGuard",
        "targetUserId": user_id,
        "createdAt": created_at,
    }

    client = aws.ddb_client()
    try:
        client.transact_write_items(
            TransactItems=[
                {
                    "Put": {
                        "TableName": users_table,
                        "Item": aws.serialize(guard_item),
                        "ConditionExpression": "attribute_not_exists(userId)",
                    }
                },
                {
                    "Put": {
                        "TableName": users_table,
                        "Item": aws.serialize(user_item),
                        "ConditionExpression": "attribute_not_exists(userId)",
                    }
                },
            ]
        )
    except Exception as exc:  # noqa: BLE001 - narrowed immediately below
        if aws.is_transaction_conflict(exc):
            raise Conflict("That email address is already registered", code="EMAIL_TAKEN")
        logger.exception("register transaction failed")
        raise InternalError("Could not create the account")

    log_event(logger, "user registered", userId=user_id, role=data["role"])
    return created(
        {
            "userId": user_id,
            "email": data["email"],
            "fullName": data["fullName"],
            "role": data["role"],
            "createdAt": created_at,
        }
    )


def login(event, context):
    body = validation.parse_body(event.get("body"), config.max_body_bytes())
    data = validation.validate_login(body)
    table = aws.table(config.table_users())
    generic = Unauthorized("Invalid email or password", code="INVALID_CREDENTIALS")

    guard = table.get_item(
        Key={"userId": ids.email_key(data["email"])}, ConsistentRead=True
    ).get("Item")
    if not guard or not guard.get("targetUserId"):
        _dummy_verify(data["password"])
        log_event(logger, "login failed: unknown account", reason="NO_ACCOUNT")
        raise generic

    user = table.get_item(Key={"userId": guard["targetUserId"]}, ConsistentRead=True).get("Item")
    if not user:
        _dummy_verify(data["password"])
        raise generic

    now = ids.now_epoch()
    if int(user.get("lockedUntil", 0)) > now:
        raise TooManyRequests(
            "Too many failed attempts. Try again later.",
            code="ACCOUNT_LOCKED",
            details={"retryAfterSeconds": int(user["lockedUntil"]) - now},
        )
    if user.get("status") == "disabled":
        raise generic

    if not passwords.verify_password(data["password"], user.get("passwordHash", "")):
        attempts = int(user.get("failedAttempts", 0)) + 1
        update = {"failedAttempts": attempts}
        if attempts >= MAX_FAILED_ATTEMPTS:
            update["lockedUntil"] = now + LOCKOUT_SECONDS
            update["failedAttempts"] = 0
        table.update_item(
            Key={"userId": user["userId"]},
            UpdateExpression="SET failedAttempts = :a, lockedUntil = :l",
            ExpressionAttributeValues={
                ":a": update["failedAttempts"],
                ":l": update.get("lockedUntil", int(user.get("lockedUntil", 0))),
            },
        )
        log_event(logger, "login failed: bad password", userId=user["userId"], attempts=attempts)
        raise generic

    updates = ["failedAttempts = :zero", "lockedUntil = :zero", "lastLoginAt = :now"]
    values = {":zero": 0, ":now": ids.now_iso()}
    if passwords.needs_rehash(user.get("passwordHash", ""), config.pbkdf2_iterations()):
        updates.append("passwordHash = :hash")
        values[":hash"] = passwords.hash_password(
            data["password"], iterations=config.pbkdf2_iterations()
        )
    table.update_item(
        Key={"userId": user["userId"]},
        UpdateExpression="SET " + ", ".join(updates),
        ExpressionAttributeValues=values,
    )

    ttl = config.jwt_ttl_seconds()
    token, claims = jwt_auth.create_token(
        subject=user["userId"],
        role=user.get("role", "student"),
        secret=config.get_jwt_secret(),
        ttl_seconds=ttl,
        issuer=config.jwt_issuer(),
        audience=config.jwt_audience(),
        token_version=int(user.get("tokenVersion", 0)),
        email=user.get("email"),
    )
    log_event(logger, "login ok", userId=user["userId"], role=user.get("role"), jti=claims["jti"])
    return ok(
        {
            "accessToken": token,
            "tokenType": "Bearer",
            "expiresIn": ttl,
            "user": {
                "userId": user["userId"],
                "email": user.get("email"),
                "fullName": user.get("fullName"),
                "role": user.get("role", "student"),
            },
        }
    )


_router = Router().add("POST", "/auth/register", register).add("POST", "/auth/login", login)


def lambda_handler(event, context):
    return _router.dispatch(event, context)
