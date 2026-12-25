"""Server-side anti-cheating: deterministic Fisher-Yates shuffle.

Design goals, in order of importance:

  1. The order must come from the server. A client-side shuffle is cosmetic:
     the browser has already received every question, so the order carries no
     security value there.
  2. The order must be stable across page reloads, otherwise a student who
     refreshes sees a different paper and loses answers already entered.
  3. Two students sitting the same exam must get different orders, so that
     "question 7 is B" is useless information to pass along.
  4. The order must be reproducible by the grader without trusting the client,
     and auditable after the fact.

How those are met: the permutation is derived from
HMAC-SHA256(server_secret, submission_id || purpose) used as the seed of a
counter-mode HMAC DRBG, which feeds an unbiased Fisher-Yates shuffle. The
resulting permutation is ALSO persisted on the submission record, so grading
and audit never depend on the secret still being the same value.

Unbiasedness matters: the naive `seed % n` is biased towards low indices, which
over many submissions leaks a statistical hint about the original order.
"""
import hashlib
import hmac

_DRAW_BYTES = 4
_DRAW_SPACE = 1 << (8 * _DRAW_BYTES)


class HmacDrbg:
    """Deterministic byte stream: HMAC(seed, counter) blocks concatenated."""

    def __init__(self, seed):
        if not isinstance(seed, bytes) or len(seed) < 16:
            raise ValueError("seed must be at least 16 bytes")
        self._seed = seed
        self._counter = 0
        self._buffer = b""

    def _refill(self):
        block = hmac.new(self._seed, self._counter.to_bytes(8, "big"), hashlib.sha256).digest()
        self._counter += 1
        self._buffer += block

    def random_bytes(self, count):
        while len(self._buffer) < count:
            self._refill()
        out, self._buffer = self._buffer[:count], self._buffer[count:]
        return out

    def below(self, bound):
        """Uniform integer in [0, bound) by rejection sampling."""
        if bound <= 0:
            raise ValueError("bound must be positive")
        if bound == 1:
            return 0
        limit = (_DRAW_SPACE // bound) * bound  # largest multiple of bound that fits
        while True:
            draw = int.from_bytes(self.random_bytes(_DRAW_BYTES), "big")
            if draw < limit:
                return draw % bound


def derive_seed(secret, submission_id, purpose):
    """Per-submission, per-purpose seed. Distinct purposes never share a stream."""
    if not isinstance(secret, bytes):
        raise TypeError("secret must be bytes")
    message = ("%s|%s" % (submission_id, purpose)).encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).digest()


def fisher_yates(items, rng):
    """Return a shuffled copy. Modern inside-out Fisher-Yates, descending."""
    result = list(items)
    for i in range(len(result) - 1, 0, -1):
        j = rng.below(i + 1)
        result[i], result[j] = result[j], result[i]
    return result


def shuffled_question_order(question_ids, secret, submission_id):
    rng = HmacDrbg(derive_seed(secret, submission_id, "questions"))
    return fisher_yates(question_ids, rng)


def shuffled_option_map(question_id, option_count, secret, submission_id):
    """Permutation for one question's options.

    Returns the list `displayed`, where displayed[i] is the ORIGINAL index of
    the option shown to the student in position i. Grading maps a student's
    chosen position back with displayed[chosen_position].
    """
    rng = HmacDrbg(derive_seed(secret, submission_id, "options|%s" % question_id))
    return fisher_yates(list(range(option_count)), rng)


def apply_option_order(options, displayed):
    """Reorder an option list for presentation using a permutation."""
    return [options[original] for original in displayed]


def resolve_original_index(displayed, chosen_position):
    """Map a displayed position back to the original option index.

    Returns None when the position is out of range, so a crafted answer cannot
    raise and cannot be silently treated as index 0.
    """
    if not isinstance(chosen_position, int) or isinstance(chosen_position, bool):
        return None
    if chosen_position < 0 or chosen_position >= len(displayed):
        return None
    return displayed[chosen_position]


def displayed_position(displayed, original):
    """The way back: where the student saw an original option, or None."""
    return displayed.index(original) if original in displayed else None
