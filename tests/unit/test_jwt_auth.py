"""JWT hardening tests.

The scratch implementation is cross-validated against PyJWT, which is a dev
dependency only: a token this code produces must be accepted by an independent
library, and a token PyJWT produces must be accepted by this code. That is what
makes "self-implemented" defensible rather than merely untested.
"""
import json
import time

import pytest

from common import jwt_auth

SECRET = b"a-test-secret-that-is-definitely-long-enough"
ISSUER = "serverless-online-exam"
AUDIENCE = "exam-api"


def mint(**overrides):
    params = {
        "subject": "u_123",
        "role": "student",
        "secret": SECRET,
        "ttl_seconds": 3600,
        "issuer": ISSUER,
        "audience": AUDIENCE,
        "token_version": 0,
    }
    params.update(overrides)
    return jwt_auth.create_token(**params)


def test_round_trip_returns_expected_claims():
    token, payload = mint(email="thuy@example.com")
    claims = jwt_auth.verify_token(token, SECRET, ISSUER, AUDIENCE)
    assert claims["sub"] == "u_123"
    assert claims["role"] == "student"
    assert claims["email"] == "thuy@example.com"
    assert claims["exp"] == claims["iat"] + 3600
    assert claims["jti"] == payload["jti"]
    assert len(token.split(".")) == 3


def test_token_has_three_base64url_segments_without_padding():
    token, _ = mint()
    for segment in token.split("."):
        assert "=" not in segment
        assert "+" not in segment and "/" not in segment


def test_pyjwt_accepts_our_token():
    import jwt as pyjwt

    token, _ = mint()
    decoded = pyjwt.decode(token, SECRET, algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE)
    assert decoded["sub"] == "u_123"


def test_we_accept_pyjwt_token():
    import jwt as pyjwt

    now = int(time.time())
    token = pyjwt.encode(
        {
            "sub": "u_999",
            "role": "admin",
            "tv": 3,
            "iss": ISSUER,
            "aud": AUDIENCE,
            "iat": now,
            "nbf": now,
            "exp": now + 600,
            "jti": "abc",
        },
        SECRET,
        algorithm="HS256",
    )
    claims = jwt_auth.verify_token(token, SECRET, ISSUER, AUDIENCE)
    assert claims["sub"] == "u_999" and claims["role"] == "admin" and claims["tv"] == 3


# --- tamper detection -------------------------------------------------------


def test_rejects_payload_tampering_privilege_escalation():
    """The headline attack: flip role student -> admin and re-encode."""
    token, _ = mint(role="student")
    header, payload, signature = token.split(".")
    claims = json.loads(jwt_auth.b64url_decode(payload))
    claims["role"] = "admin"
    forged = jwt_auth.b64url_encode(json.dumps(claims, separators=(",", ":")).encode())
    with pytest.raises(jwt_auth.TokenTampered):
        jwt_auth.verify_token("%s.%s.%s" % (header, forged, signature), SECRET, ISSUER, AUDIENCE)


def test_rejects_alg_none_attack():
    header = jwt_auth.b64url_encode(json.dumps({"alg": "none", "typ": "JWT"}).encode())
    payload = jwt_auth.b64url_encode(
        json.dumps({"sub": "u_1", "role": "admin", "tv": 0, "iss": ISSUER,
                    "aud": AUDIENCE, "iat": 0, "nbf": 0, "exp": 9999999999}).encode()
    )
    with pytest.raises(jwt_auth.TokenTampered):
        jwt_auth.verify_token("%s.%s." % (header, payload), SECRET, ISSUER, AUDIENCE)


def test_rejects_algorithm_substitution():
    token, _ = mint()
    _, payload, signature = token.split(".")
    for algorithm in ("RS256", "HS512", "hs256", "HS256 "):
        header = jwt_auth.b64url_encode(json.dumps({"alg": algorithm, "typ": "JWT"}).encode())
        with pytest.raises(jwt_auth.TokenError):
            jwt_auth.verify_token("%s.%s.%s" % (header, payload, signature), SECRET, ISSUER, AUDIENCE)


def test_rejects_signature_from_another_key():
    token, _ = mint()
    with pytest.raises(jwt_auth.TokenTampered):
        jwt_auth.verify_token(token, b"a-different-secret-also-long-enough-here", ISSUER, AUDIENCE)


def test_rejects_stripped_signature():
    token, _ = mint()
    header, payload, _ = token.split(".")
    with pytest.raises(jwt_auth.TokenError):
        jwt_auth.verify_token("%s.%s." % (header, payload), SECRET, ISSUER, AUDIENCE)


def test_rejects_bitflip_in_signature():
    token, _ = mint()
    header, payload, signature = token.split(".")
    flipped = ("B" if signature[0] != "B" else "C") + signature[1:]
    with pytest.raises(jwt_auth.TokenTampered):
        jwt_auth.verify_token("%s.%s.%s" % (header, payload, flipped), SECRET, ISSUER, AUDIENCE)


@pytest.mark.parametrize(
    "token",
    ["", "a", "a.b", "a.b.c.d", "....", "a.b.c", "!!!.???.***", "a.b.c=", "ä.b.c"],
)
def test_rejects_malformed_tokens(token):
    with pytest.raises(jwt_auth.TokenError):
        jwt_auth.verify_token(token, SECRET, ISSUER, AUDIENCE)


def test_rejects_oversized_token():
    with pytest.raises(jwt_auth.TokenMalformed):
        jwt_auth.verify_token("a." * 3000 + "b.c", SECRET, ISSUER, AUDIENCE)


def test_rejects_non_string_token():
    for value in (None, 123, b"bytes", {"a": 1}):
        with pytest.raises(jwt_auth.TokenMalformed):
            jwt_auth.verify_token(value, SECRET, ISSUER, AUDIENCE)


# --- lifetime ---------------------------------------------------------------


def test_expired_token_is_rejected():
    issued = int(time.time()) - 7200
    token, _ = mint(ttl_seconds=3600, now=issued)
    with pytest.raises(jwt_auth.TokenExpired):
        jwt_auth.verify_token(token, SECRET, ISSUER, AUDIENCE)


def test_token_valid_just_before_expiry_and_invalid_just_after():
    now = 1_700_000_000
    token, _ = mint(ttl_seconds=60, now=now)
    assert jwt_auth.verify_token(token, SECRET, ISSUER, AUDIENCE, now=now + 59)["sub"] == "u_123"
    with pytest.raises(jwt_auth.TokenExpired):
        jwt_auth.verify_token(token, SECRET, ISSUER, AUDIENCE, now=now + 60)


def test_leeway_tolerates_small_clock_skew():
    now = 1_700_000_000
    token, _ = mint(ttl_seconds=10, now=now)
    with pytest.raises(jwt_auth.TokenExpired):
        jwt_auth.verify_token(token, SECRET, ISSUER, AUDIENCE, now=now + 12, leeway=0)
    assert jwt_auth.verify_token(token, SECRET, ISSUER, AUDIENCE, now=now + 12, leeway=5)


def test_not_yet_valid_token_is_rejected():
    future = int(time.time()) + 600
    token, _ = mint(now=future)
    with pytest.raises((jwt_auth.TokenNotYetValid, jwt_auth.TokenClaimInvalid)):
        jwt_auth.verify_token(token, SECRET, ISSUER, AUDIENCE)


# --- claim checks -----------------------------------------------------------


def test_rejects_wrong_issuer_and_audience():
    token, _ = mint()
    with pytest.raises(jwt_auth.TokenClaimInvalid):
        jwt_auth.verify_token(token, SECRET, "someone-else", AUDIENCE)
    with pytest.raises(jwt_auth.TokenClaimInvalid):
        jwt_auth.verify_token(token, SECRET, ISSUER, "another-api")


def _signed(claims, header=None):
    header = header or {"alg": "HS256", "typ": "JWT"}
    h = jwt_auth.b64url_encode(json.dumps(header, separators=(",", ":")).encode())
    p = jwt_auth.b64url_encode(json.dumps(claims, separators=(",", ":")).encode())
    s = jwt_auth.b64url_encode(jwt_auth._sign(("%s.%s" % (h, p)).encode(), SECRET))
    return "%s.%s.%s" % (h, p, s)


def _base_claims(**overrides):
    now = int(time.time())
    claims = {"sub": "u_1", "role": "student", "tv": 0, "iss": ISSUER,
              "aud": AUDIENCE, "iat": now, "nbf": now, "exp": now + 600}
    claims.update(overrides)
    return claims


@pytest.mark.parametrize(
    "overrides",
    [
        {"role": "superuser"},
        {"role": None},
        {"sub": ""},
        {"sub": 42},
        {"tv": "0"},
        {"tv": True},
        {"exp": "soon"},
        {"exp": 1.5},
    ],
)
def test_rejects_bad_claims_even_when_correctly_signed(overrides):
    claims = _base_claims(**overrides)
    for name in ("role", "sub"):
        if overrides.get(name, "present") is None:
            claims.pop(name, None)
    with pytest.raises(jwt_auth.TokenError):
        jwt_auth.verify_token(_signed(claims), SECRET, ISSUER, AUDIENCE)


def test_rejects_exp_before_iat():
    """exp <= iat cannot be reached without the token also being expired or
    carrying a future iat, so either rejection is correct; what matters is that
    such a token is never accepted. The exp <= iat check in verify_token is a
    second line of defence for the case where a clock jumps backwards."""
    now = int(time.time())
    with pytest.raises(jwt_auth.TokenError):
        jwt_auth.verify_token(
            _signed(_base_claims(iat=now, nbf=now, exp=now - 1)), SECRET, ISSUER, AUDIENCE
        )
    with pytest.raises(jwt_auth.TokenError):
        jwt_auth.verify_token(
            _signed(_base_claims(iat=now + 300, nbf=now, exp=now + 100)),
            SECRET, ISSUER, AUDIENCE, now=now,
        )


def test_rejects_crit_header():
    with pytest.raises(jwt_auth.TokenMalformed):
        jwt_auth.verify_token(
            _signed(_base_claims(), header={"alg": "HS256", "typ": "JWT", "crit": ["x"]}),
            SECRET, ISSUER, AUDIENCE,
        )


def test_rejects_non_object_payload():
    h = jwt_auth.b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    p = jwt_auth.b64url_encode(json.dumps(["not", "an", "object"]).encode())
    s = jwt_auth.b64url_encode(jwt_auth._sign(("%s.%s" % (h, p)).encode(), SECRET))
    with pytest.raises(jwt_auth.TokenMalformed):
        jwt_auth.verify_token("%s.%s.%s" % (h, p, s), SECRET, ISSUER, AUDIENCE)


# --- minting guards ---------------------------------------------------------


def test_refuses_to_mint_with_a_weak_key():
    with pytest.raises(ValueError):
        mint(secret=b"too-short")


def test_refuses_to_mint_with_a_string_key():
    with pytest.raises(TypeError):
        mint(secret="a-string-secret-long-enough-to-pass-length")


@pytest.mark.parametrize("ttl", [0, -1, 86401])
def test_refuses_absurd_ttl(ttl):
    with pytest.raises(ValueError):
        mint(ttl_seconds=ttl)


def test_refuses_unknown_role():
    with pytest.raises(ValueError):
        mint(role="root")


# --- bearer extraction ------------------------------------------------------


@pytest.mark.parametrize("header_name", ["Authorization", "authorization", "AUTHORIZATION"])
def test_extract_bearer_is_case_insensitive(header_name):
    assert jwt_auth.extract_bearer({header_name: "Bearer abc.def.ghi"}) == "abc.def.ghi"


@pytest.mark.parametrize(
    "headers",
    [{}, None, {"Authorization": ""}, {"Authorization": "abc"}, {"Authorization": "Basic abc"},
     {"Authorization": "Bearer"}, {"Authorization": "Bearer a b"}],
)
def test_extract_bearer_rejects_bad_headers(headers):
    with pytest.raises(jwt_auth.TokenMalformed):
        jwt_auth.extract_bearer(headers)
