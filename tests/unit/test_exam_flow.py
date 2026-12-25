"""End-to-end flow over the real handlers: create exam -> publish -> start ->
submit -> grade -> read result -> export CSV."""
import json

import pytest

import conftest
import fakes
from auth import handler as auth_handler
from common import config
from exams import handler as exams_handler
from grading import handler as grading_handler
from reports import handler as reports_handler
from submissions import handler as submissions_handler

QUESTIONS = [
    {"text": "Which AWS service runs code without servers?",
     "options": ["Lambda", "EC2", "ECS", "Batch"], "answerIndex": 0, "points": 2},
    {"text": "Which service is a NoSQL key-value store?",
     "options": ["RDS", "DynamoDB", "Redshift", "Neptune"], "answerIndex": 1, "points": 1},
    {"text": "Which service decouples producers from consumers?",
     "options": ["SNS", "SQS", "SES", "SWF"], "answerIndex": 1, "points": 1},
    {"text": "Which service stores objects?",
     "options": ["EBS", "EFS", "S3", "FSx"], "answerIndex": 2, "points": 1},
]


def _json(response):
    return json.loads(response["body"])


@pytest.fixture
def platform(aws_stub, event_factory, context):
    """Registered admin and student, a published 4-question exam."""

    def register(email, role):
        payload = {"email": email, "password": "Str0ng!pass", "fullName": "Test User",
                   "role": role}
        if role == "admin":
            # Admin creation is gated; see docs/security.md section 4.
            payload["adminCode"] = conftest.TEST_ADMIN_CODE
        response = auth_handler.lambda_handler(
            event_factory("POST", "/auth/register", payload), context,
        )
        assert response["statusCode"] == 201
        login = auth_handler.lambda_handler(
            event_factory("POST", "/auth/login", {"email": email, "password": "Str0ng!pass"}),
            context,
        )
        return _json(login)["accessToken"], _json(response)["userId"]

    admin_token, admin_id = register("admin@example.com", "admin")
    student_token, student_id = register("student@example.com", "student")

    created = exams_handler.lambda_handler(
        event_factory("POST", "/exams",
                      {"title": "Cloud Computing Midterm", "durationMinutes": 30,
                       "passScore": 50, "maxAttempts": 1},
                      token=admin_token),
        context,
    )
    assert created["statusCode"] == 201
    exam_id = _json(created)["exam"]["examId"]

    added = exams_handler.lambda_handler(
        event_factory("POST", "/exams/{examId}/questions", {"questions": QUESTIONS},
                      path_params={"examId": exam_id}, token=admin_token),
        context,
    )
    assert added["statusCode"] == 201

    published = exams_handler.lambda_handler(
        event_factory("POST", "/exams/{examId}/status", {"status": "published"},
                      path_params={"examId": exam_id}, token=admin_token),
        context,
    )
    assert published["statusCode"] == 200

    class Platform:
        pass

    platform = Platform()
    platform.admin_token = admin_token
    platform.admin_id = admin_id
    platform.student_token = student_token
    platform.student_id = student_id
    platform.exam_id = exam_id
    platform.stub = aws_stub
    platform.event = event_factory
    platform.context = context
    return platform


def start(platform, token=None):
    return submissions_handler.lambda_handler(
        platform.event("POST", "/exams/{examId}/start",
                       path_params={"examId": platform.exam_id},
                       token=token or platform.student_token),
        platform.context,
    )


def submit(platform, answers, token=None, **fields):
    return submissions_handler.lambda_handler(
        platform.event("POST", "/exams/{examId}/submit", dict(fields, answers=answers),
                       path_params={"examId": platform.exam_id},
                       token=token or platform.student_token),
        platform.context,
    )


def drain_queue(platform):
    return grading_handler.lambda_handler(platform.stub.sqs.as_event(), platform.context)


def run_out(platform, paper):
    """The time for this attempt is over and nothing was handed in."""
    platform.stub.submissions.items[(paper["submissionId"], None)].update(
        startedAt="2020-01-01T00:00:00Z", expiresAt="2020-01-01T00:30:00Z")


def allow_attempts(platform, count):
    platform.stub.exams.items[(platform.exam_id, None)]["maxAttempts"] = count


def result(platform, submission_id, token=None):
    return submissions_handler.lambda_handler(
        platform.event("GET", "/results/{submissionId}",
                       path_params={"submissionId": submission_id},
                       token=token or platform.student_token),
        platform.context,
    )


# --- authorisation ----------------------------------------------------------


def test_every_protected_route_requires_a_token(platform):
    cases = [
        (exams_handler, "GET", "/exams", None),
        (exams_handler, "POST", "/exams", None),
        (submissions_handler, "POST", "/exams/{examId}/start", {"examId": platform.exam_id}),
        (submissions_handler, "POST", "/exams/{examId}/submit", {"examId": platform.exam_id}),
        (submissions_handler, "GET", "/results/{submissionId}", {"submissionId": "sub_x"}),
        (reports_handler, "POST", "/reports/exams/{examId}/export", {"examId": platform.exam_id}),
    ]
    for module, method, resource, path_params in cases:
        response = module.lambda_handler(
            platform.event(method, resource, {} if method == "POST" else None,
                           path_params=path_params),
            platform.context,
        )
        assert response["statusCode"] == 401, "%s %s was not protected" % (method, resource)


def test_student_cannot_create_an_exam_or_export(platform):
    denied = exams_handler.lambda_handler(
        platform.event("POST", "/exams", {"title": "Fake exam", "durationMinutes": 10},
                       token=platform.student_token),
        platform.context,
    )
    assert denied["statusCode"] == 403 and _json(denied)["error"]["code"] == "ADMIN_REQUIRED"

    export = reports_handler.lambda_handler(
        platform.event("POST", "/reports/exams/{examId}/export",
                       path_params={"examId": platform.exam_id}, token=platform.student_token),
        platform.context,
    )
    assert export["statusCode"] == 403


def test_tampered_token_is_rejected_by_the_api(platform):
    forged = platform.student_token[:-4] + "AAAA"
    assert start(platform, token=forged)["statusCode"] == 401


def test_token_is_revoked_when_token_version_changes(platform):
    """Simulates a password change after the token was issued."""
    platform.stub.users.items[(platform.student_id, None)]["tokenVersion"] = 1
    response = start(platform)
    assert response["statusCode"] == 401
    assert _json(response)["error"]["code"] == "TOKEN_REVOKED"


def test_deleted_account_cannot_use_an_otherwise_valid_token(platform):
    del platform.stub.users.items[(platform.student_id, None)]
    assert _json(start(platform))["error"]["code"] == "ACCOUNT_MISSING"


# --- anti-cheating ----------------------------------------------------------


def test_start_never_returns_the_answer_key(platform):
    payload = _json(start(platform))
    serialised = json.dumps(payload)
    assert "answerIndex" not in serialised
    assert "explanation" not in serialised
    for question in payload["questions"]:
        assert set(question) == {"questionId", "text", "options", "points"}


def test_question_catalogue_endpoint_does_not_expose_questions(platform):
    response = exams_handler.lambda_handler(
        platform.event("GET", "/exams/{examId}", path_params={"examId": platform.exam_id},
                       token=platform.student_token),
        platform.context,
    )
    assert "answerIndex" not in response["body"]
    assert "options" not in response["body"]


def test_reload_returns_the_same_paper(platform):
    first = _json(start(platform))
    second = _json(start(platform))
    assert second["resumed"] is True
    assert second["submissionId"] == first["submissionId"]
    assert [q["questionId"] for q in second["questions"]] == [q["questionId"] for q in first["questions"]]
    assert [q["options"] for q in second["questions"]] == [q["options"] for q in first["questions"]]


def test_a_question_added_later_does_not_change_a_running_paper(platform):
    first = _json(start(platform))
    added = exams_handler.lambda_handler(
        platform.event("POST", "/exams/{examId}/questions",
                       {"questions": [{"text": "Forgotten?", "options": ["Yes", "No"], "answerIndex": 0}]},
                       path_params={"examId": platform.exam_id}, token=platform.admin_token),
        platform.context,
    )
    assert added["statusCode"] == 201
    # Its answer would be ignored: grading goes by the paper stored at the start.
    assert _json(start(platform))["questions"] == first["questions"]


def test_a_new_signing_key_does_not_change_a_running_paper(platform, monkeypatch):
    first = _json(start(platform))
    monkeypatch.setenv("JWT_SECRET", "another-secret-key-of-at-least-32-bytes")
    config.reset_secret_cache()
    login = auth_handler.lambda_handler(
        platform.event("POST", "/auth/login",
                       {"email": "student@example.com", "password": "Str0ng!pass"}),
        platform.context,
    )
    again = _json(start(platform, token=_json(login)["accessToken"]))
    assert (again["submissionId"], again["questions"]) == (first["submissionId"], first["questions"])


def test_two_students_get_different_orders(platform):
    first = _json(start(platform))
    auth_handler.lambda_handler(
        platform.event("POST", "/auth/register",
                       {"email": "other@example.com", "password": "Str0ng!pass",
                        "fullName": "Other Student"}),
        platform.context,
    )
    other_token = _json(auth_handler.lambda_handler(
        platform.event("POST", "/auth/login",
                       {"email": "other@example.com", "password": "Str0ng!pass"}),
        platform.context,
    ))["accessToken"]
    second = _json(start(platform, token=other_token))
    assert second["submissionId"] != first["submissionId"]
    orders_differ = [q["questionId"] for q in first["questions"]] != [
        q["questionId"] for q in second["questions"]
    ]
    options_differ = [q["options"] for q in first["questions"]] != [
        q["options"] for q in second["questions"]
    ]
    assert orders_differ or options_differ


def test_exam_must_be_published_to_start(platform):
    exams_handler.lambda_handler(
        platform.event("POST", "/exams/{examId}/status", {"status": "draft"},
                       path_params={"examId": platform.exam_id}, token=platform.admin_token),
        platform.context,
    )
    response = start(platform)
    assert response["statusCode"] == 409
    assert _json(response)["error"]["code"] == "EXAM_NOT_PUBLISHED"


# --- submission and grading -------------------------------------------------


def _correct_answers(paper):
    """Choose, for each served question, the displayed position holding the
    right option. The test knows the correct option TEXT, not its index, which
    is exactly the information a student legitimately has."""
    correct_text = {q["text"]: q["options"][q["answerIndex"]] for q in QUESTIONS}
    answers = {}
    for question in paper["questions"]:
        wanted = correct_text[question["text"]]
        answers[question["questionId"]] = question["options"].index(wanted)
    return answers


def test_full_marks_flow(platform):
    paper = _json(start(platform))
    accepted = submit(platform, _correct_answers(paper))
    assert accepted["statusCode"] == 202
    assert _json(accepted)["status"] == "queued_for_grading"
    assert len(platform.stub.sqs.messages) == 1

    assert drain_queue(platform)["batchItemFailures"] == []
    graded = _json(result(platform, paper["submissionId"]))
    assert graded["status"] == "graded"
    assert graded["score"] == 100.0
    assert graded["correctCount"] == 4
    assert graded["earnedPoints"] == 5 and graded["totalPoints"] == 5
    assert graded["passed"] is True


def test_shuffled_options_are_mapped_back_correctly(platform):
    """The real risk of option shuffling: scoring the wrong answer as right.
    This passes only if the displayed-to-original mapping is correct."""
    paper = _json(start(platform))
    answers = _correct_answers(paper)
    # Confirm the paper really was shuffled relative to the authored order,
    # otherwise the test would pass trivially.
    authored = [q["options"] for q in QUESTIONS]
    served = [q["options"] for q in paper["questions"]]
    assert served != authored
    submit(platform, answers)
    drain_queue(platform)
    assert _json(result(platform, paper["submissionId"]))["score"] == 100.0


def test_wrong_answers_score_zero(platform):
    paper = _json(start(platform))
    correct = _correct_answers(paper)
    wrong = {}
    for question in paper["questions"]:
        options = len(question["options"])
        wrong[question["questionId"]] = (correct[question["questionId"]] + 1) % options
    submit(platform, wrong)
    drain_queue(platform)
    graded = _json(result(platform, paper["submissionId"]))
    assert graded["score"] == 0.0 and graded["correctCount"] == 0 and graded["passed"] is False


def test_blank_answers_are_scored_as_blank_not_wrong_option_zero(platform):
    paper = _json(start(platform))
    submit(platform, {})
    drain_queue(platform)
    graded = _json(result(platform, paper["submissionId"]))
    assert graded["score"] == 0.0
    assert {entry["status"] for entry in graded["review"]} == {"blank"}


def test_partial_score_uses_question_points(platform):
    paper = _json(start(platform))
    correct = _correct_answers(paper)
    # Answer only the 2-point question correctly.
    two_pointer = next(q for q in paper["questions"] if q["points"] == 2)
    submit(platform, {two_pointer["questionId"]: correct[two_pointer["questionId"]]})
    drain_queue(platform)
    graded = _json(result(platform, paper["submissionId"]))
    assert graded["earnedPoints"] == 2 and graded["totalPoints"] == 5
    assert graded["score"] == 40.0 and graded["passed"] is False


def test_double_submit_is_rejected_and_grades_once(platform):
    paper = _json(start(platform))
    assert submit(platform, _correct_answers(paper))["statusCode"] == 202
    duplicate = submit(platform, {})
    assert duplicate["statusCode"] == 409
    assert _json(duplicate)["error"]["code"] == "ALREADY_SUBMITTED"
    writes = platform.stub.submissions.calls["update"]
    assert drain_queue(platform)["batchItemFailures"] == []
    assert platform.stub.submissions.calls["update"] == writes + 1
    assert _json(result(platform, paper["submissionId"]))["score"] == 100.0


def test_a_paper_that_missed_the_queue_is_queued_by_the_next_submit(platform, monkeypatch):
    """The answers are stored first and queued second. When the queue refuses, the
    student gets a 500 and sends again: that has to get the paper graded."""
    paper = _json(start(platform))
    answers = _correct_answers(paper)
    sqs = platform.stub.sqs
    working = sqs.send_message

    def refuse(**kwargs):
        raise fakes.SimulatedServiceError()

    monkeypatch.setattr(sqs, "send_message", refuse)
    assert submit(platform, answers)["statusCode"] == 500
    monkeypatch.setattr(sqs, "send_message", working)

    again = submit(platform, answers)
    assert again["statusCode"] == 409
    assert _json(again)["error"]["code"] == "ALREADY_SUBMITTED"
    drain_queue(platform)
    assert _json(result(platform, paper["submissionId"]))["score"] == 100.0

    # Once it is graded there is nothing left to queue.
    queued = len(sqs.messages)
    assert submit(platform, answers)["statusCode"] == 409
    assert len(sqs.messages) == queued


def test_a_second_submit_is_about_the_newest_attempt(platform):
    """An earlier attempt that ran out must not turn "already submitted" into
    "too late": the page would tell the student their paper was lost."""
    allow_attempts(platform, 2)
    run_out(platform, _json(start(platform)))
    paper = _json(start(platform))
    assert submit(platform, _correct_answers(paper))["statusCode"] == 202
    again = submit(platform, _correct_answers(paper))
    assert _json(again)["error"]["code"] == "ALREADY_SUBMITTED"


def test_submit_without_starting_is_rejected(platform):
    response = submit(platform, {"q_1": 0})
    assert response["statusCode"] == 409
    assert _json(response)["error"]["code"] == "NO_ACTIVE_ATTEMPT"


def test_answers_for_questions_never_served_are_ignored(platform):
    paper = _json(start(platform))
    answers = _correct_answers(paper)
    answers["q_injected"] = 0
    response = submit(platform, answers)
    assert _json(response)["ignoredAnswers"] == 1
    assert _json(response)["answeredCount"] == 4


def test_expired_attempt_cannot_be_submitted(platform):
    paper = _json(start(platform))
    key = (paper["submissionId"], None)
    platform.stub.submissions.items[key]["expiresAt"] = "2020-01-01T00:00:00Z"
    response = submit(platform, {})
    assert response["statusCode"] == 409
    assert _json(response)["error"]["code"] == "ATTEMPT_EXPIRED"


def test_a_tab_left_open_cannot_hand_in_the_next_attempt(platform):
    """A laptop that wakes up when the time is long over sends its old paper. By then
    the student may be sitting the second attempt on another device."""
    allow_attempts(platform, 2)
    old = _json(start(platform))
    run_out(platform, old)
    paper = _json(start(platform))
    late = submit(platform, _correct_answers(old), submissionId=old["submissionId"])
    assert _json(late)["error"]["code"] == "ATTEMPT_EXPIRED"
    handed_in = submit(platform, _correct_answers(paper), submissionId=paper["submissionId"])
    assert _json(handed_in)["submissionId"] == paper["submissionId"]


def test_a_submit_cannot_name_someone_elses_attempt(platform):
    paper = _json(start(platform))
    foreign = submit(platform, _correct_answers(paper), token=platform.admin_token,
                     submissionId=paper["submissionId"])
    assert _json(foreign)["error"]["code"] == "NO_ACTIVE_ATTEMPT"
    stored = platform.stub.submissions.items[(paper["submissionId"], None)]
    assert stored["status"] == "in_progress"


def test_an_attempt_that_ran_out_is_a_used_attempt(platform):
    """Opening the paper, letting the time run out and opening it again used to
    hand out a new paper every time, whatever the limit."""
    paper = _json(start(platform))
    run_out(platform, paper)
    refused = start(platform)
    assert refused["statusCode"] == 429
    assert _json(refused)["error"]["code"] == "ATTEMPT_LIMIT_REACHED"
    # Nothing was handed in, so there is no paper to point at.
    assert _json(refused)["error"]["details"] == {"maxAttempts": 1}

    allow_attempts(platform, 2)
    second = _json(start(platform))
    assert second["submissionId"] != paper["submissionId"] and second["resumed"] is False
    assert platform.stub.submissions.items[(second["submissionId"], None)]["attemptNo"] == 2


def test_two_starts_at_the_same_moment_are_one_attempt(platform, monkeypatch):
    """Each looks for an earlier attempt before the other has written one. With a paper
    each, a student could hand in the first, read the right answers and hand in the second."""
    first = _json(start(platform))
    monkeypatch.setattr(submissions_handler, "_recent_attempts", lambda *_: [])
    second = _json(start(platform))
    assert second["submissionId"] == first["submissionId"] and second["resumed"] is True
    assert (second["questions"], second["expiresAt"]) == (first["questions"], first["expiresAt"])
    assert len(platform.stub.submissions.items) == 1


def test_an_attempt_that_was_given_back_leaves_room_for_the_next(platform):
    paper = _json(start(platform))
    platform.stub.submissions.items[(paper["submissionId"], None)]["status"] = "failed"
    again = _json(start(platform))
    assert again["resumed"] is False and again["submissionId"] != paper["submissionId"]


def test_attempt_limit_is_enforced_and_names_the_students_own_paper(platform):
    paper = _json(start(platform))
    submit(platform, _correct_answers(paper))
    drain_queue(platform)
    response = start(platform)
    assert response["statusCode"] == 429
    assert _json(response)["error"]["code"] == "ATTEMPT_LIMIT_REACHED"
    # With this a student who closed the page can still open the score.
    assert _json(response)["error"]["details"] == {
        "maxAttempts": 1, "submissionId": paper["submissionId"]}


# --- results ----------------------------------------------------------------


def test_result_is_pending_before_grading_and_hides_the_key(platform):
    paper = _json(start(platform))
    submit(platform, _correct_answers(paper))
    pending = _json(result(platform, paper["submissionId"]))
    assert pending["status"] == "submitted"
    assert "score" not in pending and "review" not in pending
    assert "correctIndex" not in json.dumps(pending)


def test_answer_key_is_revealed_only_after_grading(platform):
    paper = _json(start(platform))
    submit(platform, _correct_answers(paper))
    drain_queue(platform)
    graded = _json(result(platform, paper["submissionId"]))
    assert all("correctIndex" in entry for entry in graded["review"])


def test_the_review_speaks_of_the_options_the_student_saw(platform):
    """The grader works with the authored order. Handing its positions to the
    student named the wrong options once the paper was shuffled."""
    paper = _json(start(platform))
    served = {q["questionId"]: q for q in paper["questions"]}
    assert [q["options"] for q in paper["questions"]] != [q["options"] for q in QUESTIONS]
    first, second, third, blank = [q["questionId"] for q in paper["questions"]]
    submit(platform, {first: 0, second: 1, third: 3, blank: None})
    drain_queue(platform)

    review = {e["questionId"]: e for e in _json(result(platform, paper["submissionId"]))["review"]}
    correct_text = {q["text"]: q["options"][q["answerIndex"]] for q in QUESTIONS}
    assert {qid: entry["chosenIndex"] for qid, entry in review.items()} == {
        first: 0, second: 1, third: 3, blank: None}
    for question_id, entry in review.items():
        assert entry["text"] == served[question_id]["text"]
        assert entry["options"] == served[question_id]["options"]
        assert entry["options"][entry["correctIndex"]] == correct_text[entry["text"]]


def test_student_cannot_read_another_students_result(platform):
    paper = _json(start(platform))
    submit(platform, _correct_answers(paper))
    drain_queue(platform)
    auth_handler.lambda_handler(
        platform.event("POST", "/auth/register",
                       {"email": "snoop@example.com", "password": "Str0ng!pass",
                        "fullName": "Snoop Student"}),
        platform.context,
    )
    snoop_token = _json(auth_handler.lambda_handler(
        platform.event("POST", "/auth/login",
                       {"email": "snoop@example.com", "password": "Str0ng!pass"}),
        platform.context,
    ))["accessToken"]
    response = result(platform, paper["submissionId"], token=snoop_token)
    assert response["statusCode"] == 403
    assert _json(response)["error"]["code"] == "NOT_YOUR_SUBMISSION"


def test_admin_can_read_any_result(platform):
    paper = _json(start(platform))
    submit(platform, _correct_answers(paper))
    drain_queue(platform)
    assert result(platform, paper["submissionId"], token=platform.admin_token)["statusCode"] == 200


def test_unknown_submission_is_404(platform):
    assert result(platform, "sub_doesnotexist")["statusCode"] == 404


# --- CSV export -------------------------------------------------------------


def test_csv_export_contains_the_graded_row(platform):
    paper = _json(start(platform))
    submit(platform, _correct_answers(paper))
    drain_queue(platform)
    response = reports_handler.lambda_handler(
        platform.event("POST", "/reports/exams/{examId}/export",
                       path_params={"examId": platform.exam_id}, token=platform.admin_token),
        platform.context,
    )
    assert response["statusCode"] == 200
    payload = _json(response)
    assert payload["rows"] == 1 and payload["summary"]["graded"] == 1
    assert payload["summary"]["averageScore"] == 100.0 and payload["summary"]["passRate"] == 100.0

    stored = platform.stub.s3.objects[(payload["s3Bucket"], payload["s3Key"])]
    assert stored["meta"]["ServerSideEncryption"] == "AES256"
    text = stored["Body"].decode("utf-8-sig")
    assert "student@example.com" in text and "Cloud Computing Midterm" in text
    header, row = text.strip().splitlines()[:2]
    assert header.split(",")[0] == "submissionId"
    assert "100" in row


def test_csv_export_excludes_attempts_still_in_progress(platform):
    """The exam-index GSI is sparse on submittedAt, so an in-progress attempt
    must not appear in an export at all."""
    start(platform)
    response = reports_handler.lambda_handler(
        platform.event("POST", "/reports/exams/{examId}/export",
                       path_params={"examId": platform.exam_id}, token=platform.admin_token),
        platform.context,
    )
    assert _json(response)["rows"] == 0


def test_stats_endpoint_summarises_scores(platform):
    paper = _json(start(platform))
    submit(platform, _correct_answers(paper))
    drain_queue(platform)
    response = reports_handler.lambda_handler(
        platform.event("GET", "/reports/exams/{examId}/stats",
                       path_params={"examId": platform.exam_id}, token=platform.admin_token),
        platform.context,
    )
    payload = _json(response)
    assert payload["graded"] == 1 and payload["averageScore"] == 100.0 and payload["pending"] == 0
