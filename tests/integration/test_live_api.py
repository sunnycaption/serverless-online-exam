"""Integration smoke test against a DEPLOYED stack.

Skipped unless API_BASE_URL is set, so `pytest` stays green offline:

    export API_BASE_URL=https://abc123.execute-api.us-east-1.amazonaws.com/dev
    pytest tests/integration -v

This is the test to run right after `infra/deploy.sh`, and its output is worth
capturing as Week 2 evidence.
"""
import json
import os
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

requests = pytest.importorskip("requests", reason="requests is a dev dependency")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
with open(os.path.join(ROOT, "scripts", "sample-exam.json"), encoding="utf-8") as sample:
    EXAM = json.load(sample)
CORRECT = {q["text"]: q["options"][q["answerIndex"]] for q in EXAM["questions"]}

BASE_URL = os.environ.get("API_BASE_URL", "").rstrip("/")
# Admin creation is gated by a code held in SSM; see docs/security.md.
# Export it as ADMIN_REGISTRATION_CODE to enable the admin-only tests.
ADMIN_CODE = os.environ.get("ADMIN_REGISTRATION_CODE", "")
pytestmark = pytest.mark.skipif(not BASE_URL, reason="API_BASE_URL is not set")
needs_admin = pytest.mark.skipif(
    not ADMIN_CODE, reason="set ADMIN_REGISTRATION_CODE to run the admin-only tests"
)

TIMEOUT = 20
PASSWORD = "Integr@tion1Test"


def unique_email(prefix):
    return "%s-%s@example.com" % (prefix, uuid.uuid4().hex[:10])


def post(path, payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer %s" % token
    return requests.post("%s%s" % (BASE_URL, path), json=payload or {}, headers=headers,
                         timeout=TIMEOUT)


def get(path, token=None):
    headers = {}
    if token:
        headers["Authorization"] = "Bearer %s" % token
    return requests.get("%s%s" % (BASE_URL, path), headers=headers, timeout=TIMEOUT)


def register_and_login(role="student"):
    email = unique_email(role)
    payload = {"email": email, "password": PASSWORD,
               "fullName": "Integration %s" % role, "role": role}
    if role == "admin":
        payload["adminCode"] = ADMIN_CODE
    created = post("/auth/register", payload)
    assert created.status_code == 201, created.text
    logged_in = post("/auth/login", {"email": email, "password": PASSWORD})
    assert logged_in.status_code == 200, logged_in.text
    return logged_in.json()["accessToken"], email


@pytest.fixture(scope="module")
def student():
    return register_and_login("student")[0]


@pytest.fixture(scope="module")
def admin():
    if not ADMIN_CODE:
        pytest.skip("set ADMIN_REGISTRATION_CODE to run the admin-only tests")
    return register_and_login("admin")[0]


@pytest.fixture(scope="module")
def published_exam(admin):
    created = post("/exams",
                   {"title": "Integration Exam %s" % uuid.uuid4().hex[:6], "durationMinutes": 30,
                    "passScore": 50},
                   token=admin)
    assert created.status_code == 201, created.text
    exam_id = created.json()["exam"]["examId"]

    added = post("/exams/%s/questions" % exam_id, {"questions": EXAM["questions"]}, token=admin)
    assert added.status_code == 201, added.text
    published = post("/exams/%s/status" % exam_id, {"status": "published"}, token=admin)
    assert published.status_code == 200, published.text
    return exam_id


def wait_for_grade(submission_id, token):
    """Grading is asynchronous, so ask until it is done."""
    deadline = time.time() + 60
    while time.time() < deadline:
        response = get("/results/%s" % submission_id, token=token)
        assert response.status_code == 200, response.text
        if response.json().get("status") == "graded":
            return response.json()
        time.sleep(2)
    pytest.fail("grading did not finish within 60 seconds")


def test_unauthenticated_request_is_rejected():
    assert get("/exams").status_code == 401


def test_tampered_token_is_rejected(student):
    assert get("/exams", token=student[:-4] + "AAAA").status_code == 401


def test_garbage_token_is_rejected():
    assert get("/exams", token="not.a.token").status_code == 401


def test_invalid_input_is_rejected_with_400():
    assert post("/auth/register", {"email": "nope", "password": "x"}).status_code == 400


def test_duplicate_registration_conflicts():
    email = unique_email("dup")
    payload = {"email": email, "password": PASSWORD, "fullName": "Dup User"}
    assert post("/auth/register", payload).status_code == 201
    assert post("/auth/register", payload).status_code == 409


def test_wrong_password_is_401():
    _, email = register_and_login("student")
    assert post("/auth/login", {"email": email, "password": "WrongPassword1!"}).status_code == 401


def test_student_cannot_create_an_exam(student):
    response = post("/exams", {"title": "Should not exist", "durationMinutes": 10}, token=student)
    assert response.status_code == 403


def test_security_headers_are_returned(student):
    headers = get("/exams", token=student).headers
    assert headers.get("X-Content-Type-Options") == "nosniff"


def test_the_exam_page_arrives_unchanged():
    """One changed byte in its script and the browser refuses to run it: the page
    allows only the script with the right hash."""
    page = get("/app")
    assert page.status_code == 200, page.text[:300]
    with open(os.path.join(ROOT, "web", "index.html"), encoding="utf-8") as handle:
        assert page.content.decode("utf-8").splitlines() == handle.read().splitlines()
    assert page.headers["Content-Type"] == "text/html; charset=utf-8"
    assert page.headers["Cache-Control"] == "no-store"
    assert page.headers["X-Content-Type-Options"] == "nosniff"
    assert page.headers["X-Frame-Options"] == "DENY"


def test_full_exam_lifecycle(student, published_exam):
    started = post("/exams/%s/start" % published_exam, token=student)
    assert started.status_code == 200, started.text
    paper = started.json()
    assert paper["questions"], "no questions served"
    assert "answerIndex" not in started.text, "the answer key leaked to the student"

    # Reload must return the same paper.
    resumed = post("/exams/%s/start" % published_exam, token=student).json()
    assert resumed["submissionId"] == paper["submissionId"] and resumed["resumed"] is True

    answers = {
        question["questionId"]: question["options"].index(CORRECT[question["text"]])
        for question in paper["questions"]
    }
    submitted = post("/exams/%s/submit" % published_exam, {"answers": answers}, token=student)
    assert submitted.status_code == 202, submitted.text
    submission_id = submitted.json()["submissionId"]

    # Second submit must be refused.
    assert post("/exams/%s/submit" % published_exam, {"answers": answers},
                token=student).status_code == 409

    graded = wait_for_grade(submission_id, student)
    assert graded["score"] == 100.0, graded
    assert graded["correctCount"] == len(paper["questions"])
    assert graded["passed"] is True


def test_two_students_get_the_same_exam_in_different_orders(published_exam):
    papers = []
    for _ in range(2):
        started = post("/exams/%s/start" % published_exam, token=register_and_login()[0])
        papers.append({q["text"]: q["options"] for q in started.json()["questions"]})
    first, second = papers
    assert set(first) == set(second) == set(CORRECT)
    assert list(first) != list(second), "both got the questions in the same order"
    assert first != second, "both got the options in the same order"


def test_two_starts_at_the_same_moment_are_one_attempt(published_exam):
    token, _ = register_and_login()
    with ThreadPoolExecutor(4) as pool:
        replies = list(pool.map(
            lambda _: post("/exams/%s/start" % published_exam, token=token), range(4)))
    papers = [reply.json()["submissionId"] for reply in replies if reply.status_code == 200]
    assert len(papers) > 1, [reply.text[:200] for reply in replies]
    assert len(set(papers)) == 1, "one student got several papers at once"


def test_the_review_shows_the_paper_the_student_had(published_exam):
    token, _ = register_and_login()
    paper = post("/exams/%s/start" % published_exam, token=token).json()
    always_the_first = {q["questionId"]: 0 for q in paper["questions"]}
    post("/exams/%s/submit" % published_exam, {"answers": always_the_first}, token=token)

    review = {r["questionId"]: r for r in wait_for_grade(paper["submissionId"], token)["review"]}
    for question in paper["questions"]:
        seen = review[question["questionId"]]
        assert (seen["text"], seen["options"]) == (question["text"], question["options"])
        assert seen["chosenIndex"] == 0
        assert seen["options"][seen["correctIndex"]] == CORRECT[question["text"]]

    # The only attempt is used up. The refusal says where the student's own paper is.
    refused = post("/exams/%s/start" % published_exam, token=token)
    assert refused.status_code == 429, refused.text
    assert refused.json()["error"]["details"]["submissionId"] == paper["submissionId"]


def test_student_cannot_read_another_students_result(published_exam, student):
    other_token, _ = register_and_login("student")
    started = post("/exams/%s/start" % published_exam, token=other_token).json()
    post("/exams/%s/submit" % published_exam, {"answers": {}}, token=other_token)
    response = get("/results/%s" % started["submissionId"], token=student)
    assert response.status_code == 403


def test_csv_export(admin, published_exam):
    response = post("/reports/exams/%s/export" % published_exam, token=admin)
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["s3Key"].endswith(".csv")
    downloaded = requests.get(payload["downloadUrl"], timeout=TIMEOUT)
    assert downloaded.status_code == 200
    assert "submissionId" in downloaded.text.splitlines()[0]


def test_throttling_returns_429_under_a_burst():
    """120 requests, 40 at a time, to POST /exams/{id}/start. What reaches a free
    Lambda instance gets 401 (no token). Everything else must be a 429, whether the
    route throttle refused it or every instance was busy. Never a 500."""
    from concurrent.futures import ThreadPoolExecutor

    def hit(_):
        return requests.post("%s/exams/x/start" % BASE_URL, json={}, timeout=TIMEOUT)

    with ThreadPoolExecutor(max_workers=40) as pool:
        responses = list(pool.map(hit, range(120)))
    statuses = [r.status_code for r in responses]
    busy = [r for r in responses if "SERVER_BUSY" in r.text]
    counts = {status: statuses.count(status) for status in sorted(set(statuses))}
    print("status counts: %s, of the 429s %d because Lambda was full" % (counts, len(busy)))
    assert 429 in counts, "nothing was refused: neither limit is in force"
    assert set(statuses) <= {401, 429}, counts
    assert all(r.headers.get("Retry-After") for r in busy)


@needs_admin
def test_admin_registration_rejects_a_wrong_code():
    response = post("/auth/register",
                    {"email": unique_email("attacker"), "password": PASSWORD,
                     "fullName": "Attacker", "role": "admin", "adminCode": "wrong-code"})
    assert response.status_code == 403, response.text


def test_admin_role_cannot_be_self_assigned_without_a_code():
    """The most valuable negative test here: an unauthenticated caller must not
    be able to become an administrator just by asking."""
    response = post("/auth/register",
                    {"email": unique_email("attacker"), "password": PASSWORD,
                     "fullName": "Attacker", "role": "admin"})
    assert response.status_code == 403, response.text
