"""scripts/create-exam.py run for real, against the handlers on a local port."""
import json
import os
import pathlib
import subprocess
import sys

import pytest

import conftest
from common import validation
from harness.local_server import LocalApi

ROOT = pathlib.Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "scripts" / "sample-exam.json"


@pytest.fixture
def api(aws_stub):
    server = LocalApi(aws_stub)
    yield server
    server.close()


def create(api, *options, code=conftest.TEST_ADMIN_CODE):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "create-exam.py"), str(SAMPLE),
         "--base-url", api.base, *options],
        env={**os.environ, "ADMIN_REGISTRATION_CODE": code, "PYTHONIOENCODING": "utf-8"},
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )


def test_the_sample_exam_is_open_to_students(api):
    done = create(api)
    assert done.returncode == 0, done.stderr
    [exam] = api.stub.exams.items.values()
    assert exam["examId"] in done.stdout
    assert (exam["title"], exam["status"]) == ("Điện toán đám mây, giữa kỳ", "published")
    assert (exam["questionCount"], exam["durationMinutes"], exam["passScore"],
            exam["maxAttempts"]) == (10, 15, 50, 1)


def test_close_others_leaves_only_the_new_exam_open(api):
    create(api)
    create(api)
    assert create(api, "--close-others").returncode == 0
    exams = sorted(api.stub.exams.items.values(), key=lambda e: e["status"])
    assert [e["status"] for e in exams] == ["closed", "closed", "published"]


def test_every_run_has_its_own_admin(api):
    """A fixed address and password in a public repository would let anyone in."""
    create(api)
    create(api)
    admins = [u for u in api.stub.users.items.values() if u.get("role") == "admin"]
    assert len({a["email"] for a in admins}) == 2


@pytest.mark.parametrize("code", ["", "a-wrong-code"])
def test_without_the_right_code_nothing_is_created(api, code):
    done = create(api, code=code)
    assert done.returncode != 0
    assert not api.stub.exams.items
    if code:
        assert code not in done.stdout + done.stderr


def test_the_sample_questions_are_complete():
    questions = json.loads(SAMPLE.read_text(encoding="utf-8"))["questions"]
    clean = validation.validate_questions({"questions": questions})
    assert all(q["explanation"] for q in clean)
    assert {q["answerIndex"] for q in clean} == {0, 1, 2, 3}
