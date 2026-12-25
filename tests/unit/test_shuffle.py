import collections

import pytest

from common import shuffle

SECRET = b"anti-cheat-secret-key-long-enough-for-hmac"


def test_permutation_is_a_permutation():
    items = ["q%02d" % i for i in range(25)]
    out = shuffle.shuffled_question_order(items, SECRET, "sub_1")
    assert sorted(out) == sorted(items)
    assert len(out) == len(items)


def test_same_submission_always_gets_the_same_order():
    """Reload safety: a student who refreshes must see the same paper."""
    items = ["q%02d" % i for i in range(30)]
    first = shuffle.shuffled_question_order(items, SECRET, "sub_42")
    for _ in range(5):
        assert shuffle.shuffled_question_order(items, SECRET, "sub_42") == first


def test_different_submissions_get_different_orders():
    items = ["q%02d" % i for i in range(30)]
    orders = {
        tuple(shuffle.shuffled_question_order(items, SECRET, "sub_%d" % i)) for i in range(50)
    }
    assert len(orders) == 50


def test_order_depends_on_the_secret():
    items = ["q%02d" % i for i in range(20)]
    with_secret = shuffle.shuffled_question_order(items, SECRET, "sub_1")
    other = shuffle.shuffled_question_order(items, b"a-completely-different-secret-value-x", "sub_1")
    assert with_secret != other


def test_shuffle_actually_moves_things():
    items = list(range(40))
    moved = 0
    for i in range(20):
        out = shuffle.shuffled_question_order(items, SECRET, "sub_%d" % i)
        if out != items:
            moved += 1
    assert moved == 20


def test_distribution_is_close_to_uniform():
    """Rejection sampling exists so that position 0 is not biased. Over 6,000
    shuffles of 6 items, each item should land in each slot about 1,000 times."""
    trials = 6000
    counts = collections.Counter()
    for i in range(trials):
        order = shuffle.shuffled_question_order(list("ABCDEF"), SECRET, "s_%d" % i)
        for position, item in enumerate(order):
            counts[(item, position)] += 1
    expected = trials / 6.0
    chi_square = sum(
        (counts[(item, position)] - expected) ** 2 / expected
        for item in "ABCDEF"
        for position in range(6)
    )
    # 25 degrees of freedom; the 0.999 critical value is about 52.6.
    assert chi_square < 52.6, "shuffle looks biased: chi-square %.1f" % chi_square


def test_below_rejects_bad_bounds():
    rng = shuffle.HmacDrbg(b"0" * 32)
    with pytest.raises(ValueError):
        rng.below(0)
    assert rng.below(1) == 0


def test_drbg_requires_a_real_seed():
    with pytest.raises(ValueError):
        shuffle.HmacDrbg(b"short")
    with pytest.raises(ValueError):
        shuffle.HmacDrbg("not bytes")


def test_drbg_stream_is_deterministic_and_long():
    a = shuffle.HmacDrbg(b"x" * 32)
    b = shuffle.HmacDrbg(b"x" * 32)
    assert a.random_bytes(500) == b.random_bytes(500)


# --- option permutations ----------------------------------------------------


def test_option_map_round_trip():
    options = ["Hanoi", "Hue", "Da Nang", "Can Tho"]
    displayed = shuffle.shuffled_option_map("q_1", len(options), SECRET, "sub_7")
    shown = shuffle.apply_option_order(options, displayed)
    assert sorted(shown) == sorted(options)
    # Whatever the student clicks, we must recover the original index.
    for position, label in enumerate(shown):
        original = shuffle.resolve_original_index(displayed, position)
        assert options[original] == label


def test_option_maps_differ_per_question_and_per_submission():
    a = shuffle.shuffled_option_map("q_1", 4, SECRET, "sub_1")
    b = shuffle.shuffled_option_map("q_2", 4, SECRET, "sub_1")
    c = shuffle.shuffled_option_map("q_1", 4, SECRET, "sub_2")
    assert len({tuple(a), tuple(b), tuple(c)}) == 3


@pytest.mark.parametrize("position", [-1, 4, 99, None, True, "0", 1.0])
def test_out_of_range_choice_resolves_to_none_not_zero(position):
    """A crafted answer must not be silently scored as option 0."""
    displayed = [2, 0, 3, 1]
    assert shuffle.resolve_original_index(displayed, position) is None


def test_valid_positions_resolve():
    displayed = [2, 0, 3, 1]
    assert [shuffle.resolve_original_index(displayed, i) for i in range(4)] == [2, 0, 3, 1]


def test_displayed_position_is_the_way_back():
    displayed = [2, 0, 3, 1]
    for position in range(4):
        original = shuffle.resolve_original_index(displayed, position)
        assert shuffle.displayed_position(displayed, original) == position
    # Left blank, or an option that is not on the paper.
    assert shuffle.displayed_position(displayed, None) is None
    assert shuffle.displayed_position(displayed, 7) is None


def test_derive_seed_requires_bytes():
    with pytest.raises(TypeError):
        shuffle.derive_seed("string-secret", "sub_1", "questions")


def test_seeds_are_separated_by_purpose():
    assert shuffle.derive_seed(SECRET, "sub_1", "questions") != shuffle.derive_seed(
        SECRET, "sub_1", "options|q_1"
    )
