"""The load test tools report what they claim to report."""
import base64
import importlib.util
import json
import pathlib
import subprocess
import sys
import time

import pytest

from conftest import load_script as load

ROOT = pathlib.Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evidence" / "week3" / "load"


@pytest.mark.skipif(not importlib.util.find_spec("locust"), reason="locust is not installed")
def test_grading_time_comes_from_the_server_clock():
    """The old figure was the script's own 5-15 s pause before it first asked."""
    # In a subprocess, because importing locust patches the interpreter.
    code = (
        "import sys; sys.path.insert(0, 'load-tests'); import locustfile as l;"
        "print(l.grading_seconds({'submittedAt': '2026-12-24T10:00:00Z',"
        " 'gradedAt': '2026-12-24T10:00:07Z'}))"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=str(ROOT), capture_output=True, text=True)
    assert done.stdout.strip() == "7.0", done.stderr[-500:]


def test_seeding_retries_when_auth_is_busy(monkeypatch):
    seed_users = load("load-tests/seed_users.py")
    monkeypatch.setattr(seed_users.time, "sleep", lambda seconds: None)
    replies = [429, 429, 201, 429, 200]  # register refused twice, login once

    class Reply:
        def __init__(self, status):
            self.status_code, self.text = status, ""

        def json(self):
            return {"accessToken": "a.b.c"}

    class Session:
        def post(self, url, json, timeout):
            return Reply(replies.pop(0))

        def close(self):
            pass

    monkeypatch.setattr(seed_users.requests, "Session", Session)
    record, error = seed_users.create_one("https://api.test", 1, "pw", "tag")
    assert error is None and record["token"] == "a.b.c"
    assert replies == []


@pytest.mark.parametrize("users, refused", [(200, 138), (500, 146), (1000, 322)])
def test_analysis_ties_client_errors_to_lambda_throttles(users, refused):
    """The cross-check the teacher can repeat without AWS."""
    analyze = load("load-tests/analyze_results.py")
    csv = next(EVIDENCE.glob("u%d-*_stats.csv" % users))
    run = analyze.analyse_run(str(csv)[: -len("_stats.csv")])
    assert (run["http500"], run["lambdaFull"]) == (refused, 0)
    assert (run["lambdaThrottles"], run["api5xx"]) == (refused, refused)


def test_a_window_ends_before_the_minute_it_stops_in(tmp_path, monkeypatch):
    """CloudWatch returns whole minutes. Read again later, the last one also held the
    warm-up requests of the next load level."""
    fetch = load("load-tests/fetch_cloudwatch.py")
    ends = set()

    class Client:
        def get_metric_statistics(self, EndTime, **_):
            ends.add(EndTime.isoformat())
            return {"Datapoints": []}

    monkeypatch.setattr(fetch.boto3, "client", lambda *_, **__: Client())
    earlier = tmp_path / "u200-cloudwatch.json"
    earlier.write_text(json.dumps({"window": {"start": "2026-12-23T16:53:00+00:00",
                                              "end": "2026-12-23T17:00:29.500000+00:00"}}))
    monkeypatch.setattr(sys, "argv", ["fetch_cloudwatch.py", "--window-of", str(earlier)])
    fetch.main()
    assert ends == {"2026-12-23T17:00:00+00:00"}


def test_two_runs_at_the_same_level_stay_apart():
    analyze = load("load-tests/analyze_results.py")
    assert analyze.run_name("u200-cold-20261224T130000Z") == (200, "200 cold")
    assert analyze.run_name("u200-20261223T123615Z") == (200, "200")


def test_cost_uses_the_memory_of_the_run():
    """Runs recorded at 256 MB must not be repriced after the function was resized."""
    cost = load("scripts/measured_cost.py")
    usage = {"q_sent": 1, "api_Count": 0, "grad_Invocations": 0, "grad_DurationTotal": 0,
             "sub_Invocations": 0, "sub_DurationTotal": 1000}
    metrics = {name: {"sum": value} for name, value in usage.items()}
    _, before = cost.run_cost({"metrics": metrics})
    _, after = cost.run_cost({"metrics": metrics, "memoryMb": {"sub": 1024, "grad": 256}})
    assert after["Lambda"] == pytest.approx(4 * before["Lambda"])
    assert before["Lambda"] == pytest.approx(0.25 * 0.0000166667)


@pytest.mark.parametrize("minutes_left, starts", [(5, False), (30, True)])
def test_a_run_never_starts_with_tokens_that_expire_in_it(tmp_path, monkeypatch, minutes_left, starts):
    """Tokens live for one hour. A run started too late would only measure 401s."""
    seed_users = load("load-tests/seed_users.py")
    claims = json.dumps({"exp": time.time() + 60 * minutes_left}).encode()
    token = "h.%s.s" % base64.urlsafe_b64encode(claims).decode().rstrip("=")
    seed = tmp_path / "tokens.json"
    seed.write_text(json.dumps({"examId": "old", "tokens": [{"token": token}]}), encoding="utf-8")
    monkeypatch.setattr(seed_users, "TOKENS_PATH", str(seed))
    monkeypatch.setattr(seed_users, "admin_session", lambda *args: None)
    monkeypatch.setattr(seed_users, "publish_exam", lambda *args: "new")
    monkeypatch.setattr(sys, "argv", ["seed_users.py", "--base-url", "https://api.test",
                                      "--admin-code", "x", "--reuse-tokens"])
    if starts:
        seed_users.main()
    else:
        with pytest.raises(SystemExit, match="expire"):
            seed_users.main()
    assert json.loads(seed.read_text(encoding="utf-8"))["examId"] == ("new" if starts else "old")


def test_idle_cost_matches_the_bill():
    """Cost Explorer showed 0.135485153 USD a day while nobody used the system
    (evidence/week3/12-billing.txt). The first model had left the dashboard out."""
    cost = load("scripts/cost_model.py")
    lines, _ = cost.cost_for(0, exports=0, stored_gb=0, alarm_emails=0, s3_stored_gb=0)
    assert sum(lines.values()) / 31 == pytest.approx(0.135485153, rel=0.001)
