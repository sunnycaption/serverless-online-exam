"""The load test tools report what they claim to report."""
import importlib.util
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "evidence" / "week3" / "load"


def load(relative):
    """Import a script by path; neither folder is a package."""
    path = ROOT / relative
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
