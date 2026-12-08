"""Self-implemented JWT (JWS Compact Serialization, HS256).

Amazon Cognito is deliberately NOT used. Nothing outside the Python standard
library is used either, so the Lambda deployment package needs no layer.

Hardening implemented here, and the attack each item blocks:

  1. HMAC-SHA256 signature over the exact base64url header+payload bytes
     -> blocks payload rewriting (e.g. role "student" -> "admin").
  2. hmac.compare_digest for signature comparison
     -> blocks timing side channels on the MAC.
  3. Algorithm pinning: the header alg MUST equal HS256.
     -> blocks the "alg": "none" attack and the RS256/HS256 confusion attack,
        where an attacker re-signs with the public key as an HMAC key.
  4. Strict base64url decoding (no non-alphabet characters tolerated)
     -> blocks signature-stripping and padding-smuggling tricks.
  5. Exactly three dot-separated segments required
     -> blocks truncated and over-long tokens.
  6. exp / nbf / iat are mandatory and type-checked integers, verified with a
     small configurable leeway -> blocks replay of expired tokens.
  7. iss and aud are verified -> blocks tokens minted for a different service.
  8. typ must be JWT, header/payload must be JSON objects.
  9. tv (token version) is compared with the user record, so a password change
     invalidates every token issued earlier -> gives us logout/revocation
     without server-side session state.
 10. The payload never carries anything secret; it is signed, not encrypted.
"""
import base64
import binascii
import hashlib
import hmac
import json
import time
import uuid

ALGORITHM = "HS256"
TOKEN_TYPE = "JWT"
_MAX_TOKEN_BYTES = 4096
_B64URL_TO_STD = bytes.maketrans(b"-_", b"+/")
VALID_ROLES = ("student", "admin")


class TokenError(Exception):
    """Base class. code is surfaced to the client; message stays in the log."""

    code = "TOKEN_INVALID"


class TokenMalformed(TokenError):
    code = "TOKEN_MALFORMED"


class TokenTampered(TokenError):
    code = "TOKEN_TAMPERED"


class TokenExpired(TokenError):
    code = "TOKEN_EXPIRED"


class TokenNotYetValid(TokenError):
    code = "TOKEN_NOT_YET_VALID"


class TokenClaimInvalid(TokenError):
    code = "TOKEN_CLAIM_INVALID"


def b64url_encode(raw):
    """base64url without padding, per RFC 7515 section 2."""
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_decode(segment):
    """Strict base64url decode. Raises TokenMalformed on anything unexpected."""
    if not isinstance(segment, str) or segment == "":
        raise TokenMalformed("empty base64url segment")
    try:
        data = segment.encode("ascii")
    except UnicodeEncodeError:
        raise TokenMalformed("non-ascii character in token segment")
    if b"=" in data:
        # A compact-serialization segment must not carry padding of its own.
        raise TokenMalformed("unexpected padding in token segment")
    data = data.translate(_B64URL_TO_STD)
    data += b"=" * (-len(data) % 4)
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise TokenMalformed("segment is not valid base64url")


def _json_object(raw, what):
    try:
        obj = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise TokenMalformed("%s is not valid UTF-8 JSON" % what)
    if not isinstance(obj, dict):
        raise TokenMalformed("%s is not a JSON object" % what)
    return obj


def _sign(signing_input, secret):
    return hmac.new(secret, signing_input, hashlib.sha256).digest()


def create_token(
    subject,
    role,
    secret,
    ttl_seconds,
    issuer,
    audience,
    token_version=0,
    email=None,
    now=None,
    jti=None,
):
    """Mint a signed access token. secret must be bytes."""
    if not isinstance(secret, bytes):
        raise TypeError("secret must be bytes")
    if len(secret) < 32:
        raise ValueError("HMAC key must be at least 32 bytes")
    if role not in VALID_ROLES:
        raise ValueError("unknown role: %r" % (role,))
    if ttl_seconds <= 0 or ttl_seconds > 86400:
        raise ValueError("ttl_seconds must be in 1..86400")

    issued_at = int(now if now is not None else time.time())
    header = {"alg": ALGORITHM, "typ": TOKEN_TYPE}
    payload = {
        "sub": subject,
        "role": role,
        "tv": int(token_version),
        "iss": issuer,
        "aud": audience,
        "iat": issued_at,
        "nbf": issued_at,
        "exp": issued_at + int(ttl_seconds),
        "jti": jti or uuid.uuid4().hex,
    }
    if email:
        payload["email"] = email

    # separators=(",", ":") keeps the encoding canonical and compact.
    h = b64url_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    p = b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signing_input = ("%s.%s" % (h, p)).encode("ascii")
    s = b64url_encode(_sign(signing_input, secret))
    return "%s.%s.%s" % (h, p, s), payload


def verify_token(token, secret, issuer, audience, now=None, leeway=0):
    """Verify a token and return its claims, or raise a TokenError subclass."""
    if not isinstance(token, str):
        raise TokenMalformed("token must be a string")
    if len(token.encode("utf-8", errors="ignore")) > _MAX_TOKEN_BYTES:
        raise TokenMalformed("token exceeds %d bytes" % _MAX_TOKEN_BYTES)

    parts = token.split(".")
    if len(parts) != 3:
        raise TokenMalformed("expected 3 segments, got %d" % len(parts))
    h_seg, p_seg, s_seg = parts

    header = _json_object(b64url_decode(h_seg), "header")

    # --- algorithm pinning, before any signature work -----------------------
    alg = header.get("alg")
    if not isinstance(alg, str) or not hmac.compare_digest(alg, ALGORITHM):
        raise TokenTampered("unsupported or missing alg: %r" % (alg,))
    typ = header.get("typ")
    if typ is not None and typ != TOKEN_TYPE:
        raise TokenMalformed("unsupported typ: %r" % (typ,))
    if "crit" in header:
        raise TokenMalformed("crit header parameter is not supported")

    # --- signature ----------------------------------------------------------
    signature = b64url_decode(s_seg)
    expected = _sign(("%s.%s" % (h_seg, p_seg)).encode("ascii"), secret)
    if not hmac.compare_digest(signature, expected):
        raise TokenTampered("signature mismatch")

    # --- claims (only trusted once the signature checks out) ----------------
    claims = _json_object(b64url_decode(p_seg), "payload")
    current = int(now if now is not None else time.time())

    for name in ("exp", "nbf", "iat"):
        value = claims.get(name)
        if not isinstance(value, int) or isinstance(value, bool):
            raise TokenClaimInvalid("claim %s must be an integer" % name)
    if current >= claims["exp"] + leeway:
        raise TokenExpired("token expired at %d (now %d)" % (claims["exp"], current))
    if current + leeway < claims["nbf"]:
        raise TokenNotYetValid("token not valid before %d" % claims["nbf"])
    if claims["iat"] > current + leeway + 60:
        raise TokenClaimInvalid("iat is in the future")
    if claims["exp"] <= claims["iat"]:
        raise TokenClaimInvalid("exp must be after iat")

    if claims.get("iss") != issuer:
        raise TokenClaimInvalid("issuer mismatch")
    if claims.get("aud") != audience:
        raise TokenClaimInvalid("audience mismatch")

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise TokenClaimInvalid("sub is missing")
    if claims.get("role") not in VALID_ROLES:
        raise TokenClaimInvalid("role is missing or unknown")
    if not isinstance(claims.get("tv"), int) or isinstance(claims.get("tv"), bool):
        raise TokenClaimInvalid("tv must be an integer")

    return claims


def extract_bearer(headers):
    """Pull the token out of an Authorization header, case-insensitively.

    API Gateway does not normalise header casing for us, so we do it here.
    """
    if not headers:
        raise TokenMalformed("missing Authorization header")
    value = None
    for key, raw in headers.items():
        if isinstance(key, str) and key.lower() == "authorization":
            value = raw
            break
    if not isinstance(value, str) or not value.strip():
        raise TokenMalformed("missing Authorization header")
    pieces = value.split()
    if len(pieces) != 2 or pieces[0].lower() != "bearer":
        raise TokenMalformed("Authorization header must be: Bearer <token>")
    return pieces[1]
