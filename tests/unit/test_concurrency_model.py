"""The capacity model has to reproduce what was measured before it may predict anything."""
import pytest

from conftest import load_script
from test_validate_template import load_template

model = load_script("load-tests/concurrency_model.py")
WEEK2 = model.MEASURED_RUNS[0]["settings"]
RAMP = model.MEASURED_RUNS[1]["settings"]  # 200 users on 2026-12-23
# Left out: week 2, where most requests were quick "no attempt left" answers, and 2026-12-28,
# whose load came from CloudShell next to the API and not from the lab's terminal.
SAME_LATENCY = model.MEASURED_RUNS[1:-1]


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


@pytest.mark.parametrize("run", SAME_LATENCY, ids=lambda run: run["name"])
def test_client_latency_matches_the_measured_percentiles(run):
    result, real = model.simulate(**run["settings"]), model.measured(run)
    assert result["p50Ms"] == pytest.approx(real["p50Ms"], rel=0.10)
    assert result["p95Ms"] == pytest.approx(real["p95Ms"], rel=0.15)


def test_the_first_request_of_every_user_also_opens_a_connection():
    """5 in 100 requests of the 1,024 MB run were such first ones, so they set the p95:
    142 ms was predicted without them, 200 to 210 ms were measured."""
    fast = dict(RAMP, slots=5, service_scale=0.31, first_request=0.74, warm=True)
    assert model.simulate(**fast)["p95Ms"] == pytest.approx(210, rel=0.10)


def test_route_limits_turn_away_the_rush_but_not_a_steady_exam():
    """1,000 students send 18 requests/s to each route. The first limit of 20 was meant for
    requests of 78 ms and would refuse one in five, although Lambda now needs only 24 ms."""
    settings = load_template()["Resources"]["ApiStage"]["Properties"]["MethodSettings"]
    limits = {route: next((entry["ThrottlingRateLimit"], entry["ThrottlingBurstLimit"])
                          for entry in settings if route in entry["ResourcePath"])
              for route in ("start", "submit", "results")}
    assert limits == model.LIMITS_NOW
    run = model.simulate(1000, 100, 1050, 10, 5, route_limits=limits, service_scale=0.31,
                         first_request=0.74, warm=True, resend_submit=True)
    assert run["routeLimited"] < 0.12 * run["requests"]


def test_erlang_b_limits_quoted_in_the_template():
    assert model.max_load_for_target_blocking(5, 0.01) == pytest.approx(1.36, abs=0.01)
    assert model.max_load_for_target_blocking(10, 0.01) == pytest.approx(4.46, abs=0.01)
