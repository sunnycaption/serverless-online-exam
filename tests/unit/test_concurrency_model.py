"""The capacity model has to reproduce what was measured before it may predict anything."""
import pytest

from conftest import load_script

model = load_script("load-tests/concurrency_model.py")
WEEK2 = model.MEASURED_RUNS[0]["settings"]
RAMP = model.MEASURED_RUNS[1]["settings"]  # 200 users on 2026-12-23


@pytest.mark.parametrize("run", model.MEASURED_RUNS, ids=lambda run: run["name"])
def test_request_count_is_within_five_percent(run):
    predicted = model.simulate(**run["settings"])["requests"]
    assert predicted == pytest.approx(model.measured(run)["requests"], rel=0.05)


def test_the_errors_of_the_200_user_ramp_are_explained():
    refused = [model.simulate(**dict(RAMP, seed=seed))["refused"] for seed in range(1, 6)]
    assert sum(refused) / 5 == pytest.approx(138, rel=0.10)


def test_warming_alone_does_not_remove_the_ramp_errors():
    """20 students arrive at the same moment and 10 instances exist, warm or not."""
    assert model.simulate(**dict(RAMP, warm=True))["refused"] >= 80


def test_ten_attempts_send_fewer_requests_than_one():
    """So "one attempt only" was not why week 2 stayed below the week 1 prediction."""
    one = model.simulate(**WEEK2)["requests"]
    ten = model.simulate(**dict(WEEK2, tokens=1050, max_attempts=10))["requests"]
    assert ten < one


def test_client_latency_matches_the_measured_percentiles():
    result = model.simulate(**RAMP)
    assert result["p50Ms"] == pytest.approx(160, rel=0.10)
    assert result["p95Ms"] == pytest.approx(210, rel=0.15)


def test_erlang_b_limits_quoted_in_the_template():
    assert model.max_load_for_target_blocking(5, 0.01) == pytest.approx(1.36, abs=0.01)
    assert model.max_load_for_target_blocking(10, 0.01) == pytest.approx(4.46, abs=0.01)
