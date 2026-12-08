import time

import pytest

from common import passwords


def test_hash_and_verify():
    stored = passwords.hash_password("Str0ng!Passphrase", iterations=100000)
    assert stored.startswith("pbkdf2_sha256$100000$")
    assert passwords.verify_password("Str0ng!Passphrase", stored)
    assert not passwords.verify_password("Str0ng!Passphras", stored)
    assert not passwords.verify_password("", stored)


def test_plaintext_never_appears_in_the_stored_value():
    stored = passwords.hash_password("CorrectHorseBattery9!", iterations=100000)
    assert "CorrectHorseBattery9!" not in stored


def test_salt_is_random_so_equal_passwords_hash_differently():
    first = passwords.hash_password("SamePassword1!", iterations=100000)
    second = passwords.hash_password("SamePassword1!", iterations=100000)
    assert first != second
    assert passwords.verify_password("SamePassword1!", first)
    assert passwords.verify_password("SamePassword1!", second)


def test_production_default_meets_owasp_guidance():
    assert passwords.DEFAULT_ITERATIONS >= 210000


def test_rejects_weak_iteration_counts():
    with pytest.raises(ValueError):
        passwords.hash_password("whatever1!", iterations=1000)


@pytest.mark.parametrize(
    "stored",
    ["", "garbage", "pbkdf2_sha256$", "pbkdf2_sha256$100$x$y", "md5$abc",
     "pbkdf2_sha256$100000$!!!$???", "pbkdf2_sha256$notanumber$aaaa$bbbb", "bcrypt$notahash"],
)
def test_malformed_stored_hash_is_never_an_auth_bypass(stored):
    """A corrupt record must fail closed: no exception, no accidental True."""
    assert passwords.verify_password("anything", stored) is False


def test_non_string_input_is_rejected_without_raising():
    assert passwords.verify_password(None, "pbkdf2_sha256$100000$aaaa$bbbb") is False
    assert passwords.verify_password("x", None) is False


def test_empty_password_cannot_be_hashed():
    with pytest.raises(ValueError):
        passwords.hash_password("")


def test_needs_rehash_detects_upgraded_cost():
    weak = passwords.hash_password("Str0ng!Passphrase", iterations=100000)
    assert passwords.needs_rehash(weak, iterations=210000)
    assert not passwords.needs_rehash(weak, iterations=100000)
    assert not passwords.needs_rehash("bcrypt$whatever", iterations=210000)


def test_long_password_is_accepted_in_full():
    """bcrypt silently truncates at 72 bytes; PBKDF2 does not. A 100-character
    password and its 72-character prefix must not be interchangeable."""
    long_password = "A1!" + "x" * 97
    stored = passwords.hash_password(long_password, iterations=100000)
    assert passwords.verify_password(long_password, stored)
    assert not passwords.verify_password(long_password[:72], stored)


def test_unicode_password_round_trips():
    stored = passwords.hash_password("Mật-Khẩu-Mạnh-2026!", iterations=100000)
    assert passwords.verify_password("Mật-Khẩu-Mạnh-2026!", stored)


def test_cost_is_measured_not_assumed():
    """Record the real cost of the production setting; this is the number used
    in docs/cost-estimation.md for the login endpoint's billed duration."""
    start = time.perf_counter()
    passwords.hash_password("Benchmark1!", iterations=passwords.DEFAULT_ITERATIONS)
    elapsed_ms = (time.perf_counter() - start) * 1000
    # Generous bound: this asserts the setting is not accidentally absurd,
    # it is not a performance test.
    assert 5 < elapsed_ms < 5000, "unexpected PBKDF2 cost: %.1f ms" % elapsed_ms
