"""Password hashing.

Default backend: PBKDF2-HMAC-SHA256 from hashlib (standard library).
Optional backend: bcrypt, used automatically when the library is importable.

Why PBKDF2 is the default here rather than bcrypt:
  * bcrypt is a C extension. Shipping it to Lambda means either a Lambda layer
    built against Amazon Linux 2023 or a container image. Both add moving parts
    to an AWS Learner Lab deployment, and the lab session is short-lived.
  * PBKDF2-HMAC-SHA256 is in the Python standard library, so the function zip
    stays dependency-free and deploys in seconds.
  * PBKDF2-HMAC-SHA256 at 210,000 iterations is the OWASP-recommended setting
    for this algorithm, so the security target is met.

Stored format is self-describing, so both backends can coexist and a future
migration can rehash on next successful login:

    pbkdf2_sha256$<iterations>$<salt_b64>$<derived_b64>
    bcrypt$<bcrypt_hash>

No plaintext password is ever stored, logged, or returned.
"""
import base64
import hashlib
import hmac
import os

ALGO_PBKDF2 = "pbkdf2_sha256"
ALGO_BCRYPT = "bcrypt"
DEFAULT_ITERATIONS = 210000
SALT_BYTES = 16
DERIVED_BYTES = 32
MIN_ITERATIONS = 100000

try:  # pragma: no cover - depends on the deployment package
    import bcrypt as _bcrypt
except ImportError:  # pragma: no cover
    _bcrypt = None


def _b64e(raw):
    return base64.b64encode(raw).decode("ascii")


def _b64d(text):
    return base64.b64decode(text.encode("ascii"))


def hash_password(password, iterations=None, prefer_bcrypt=False):
    if not isinstance(password, str) or not password:
        raise ValueError("password must be a non-empty string")
    encoded = password.encode("utf-8")

    if prefer_bcrypt and _bcrypt is not None:
        return "%s$%s" % (ALGO_BCRYPT, _bcrypt.hashpw(encoded, _bcrypt.gensalt(12)).decode("ascii"))

    iterations = int(iterations or DEFAULT_ITERATIONS)
    if iterations < MIN_ITERATIONS:
        raise ValueError("iterations must be at least %d" % MIN_ITERATIONS)
    salt = os.urandom(SALT_BYTES)
    derived = hashlib.pbkdf2_hmac("sha256", encoded, salt, iterations, dklen=DERIVED_BYTES)
    return "%s$%d$%s$%s" % (ALGO_PBKDF2, iterations, _b64e(salt), _b64e(derived))


def verify_password(password, stored):
    """Constant-time verification. Returns False instead of raising on bad input,
    so that a malformed stored hash can never be turned into an auth bypass."""
    if not isinstance(password, str) or not isinstance(stored, str) or "$" not in stored:
        return False
    algo, _, rest = stored.partition("$")

    if algo == ALGO_BCRYPT:
        if _bcrypt is None:
            return False
        try:
            return _bcrypt.checkpw(password.encode("utf-8"), rest.encode("ascii"))
        except (ValueError, TypeError):
            return False

    if algo != ALGO_PBKDF2:
        return False
    try:
        iterations_text, salt_text, derived_text = rest.split("$")
        iterations = int(iterations_text)
        salt = _b64d(salt_text)
        expected = _b64d(derived_text)
    except (ValueError, TypeError, base64.binascii.Error):
        return False
    if iterations < MIN_ITERATIONS or not salt or not expected:
        return False
    candidate = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, iterations, dklen=len(expected)
    )
    return hmac.compare_digest(candidate, expected)


def needs_rehash(stored, iterations=None):
    """True when a stored hash uses weaker settings than we now require."""
    target = int(iterations or DEFAULT_ITERATIONS)
    if not isinstance(stored, str) or not stored.startswith(ALGO_PBKDF2 + "$"):
        return False
    try:
        return int(stored.split("$")[1]) < target
    except (IndexError, ValueError):
        return True
