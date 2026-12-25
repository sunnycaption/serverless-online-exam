"""Grading worker reliability: idempotency, poison messages, partial batches."""
import json

import pytest

import fakes
from common import ids
from grading import handler as grading_handler

ANSWER_KEY = {
    "q_1": {"answerIndex": 0, "points": 2, "options": ["A", "B"], "explanation": "because A"},
    "q_2": {"answerIndex": 1, "points": 1, "options": ["A", "B"], "explanation": ""},
    "q_3": {"answerIndex": 1, "points": 1, "options": ["A", "B", "C"], "explanation": ""},
}


# --- pure scoring -----------------------------------------------------------


def test_score_all_correct():
    result = grading_handler.score_submission(
        ["q_1", "q_2", "q_3"], {"q_1": 0, "q_2": 1, "q_3": 1}, ANSWER_KEY
    )
    assert result["score"] == 100.0 and result["earnedPoints"] == 4 and result["totalPoints"] == 4
    assert result["correctCount"] == 3 and result["questionCount"] == 3


def test_score_all_wrong():
    result = grading_handler.score_submission(
        ["q_1", "q_2", "q_3"], {"q_1": 1, "q_2": 0, "q_3": 0}, ANSWER_KEY
    )
    assert result["score"] == 0.0 and result["correctCount"] == 0
    assert {entry["status"] for entry in result["review"]} == {"incorrect"}


def test_score_distinguishes_blank_from_incorrect():
    result = grading_handler.score_submission(
        ["q_1", "q_2", "q_3"], {"q_1": 0, "q_2": 0}, ANSWER_KEY
    )
    statuses = {entry["questionId"]: entry["status"] for entry in result["review"]}
    assert statuses == {"q_1": "correct", "q_2": "incorrect", "q_3": "blank"}
    assert result["earnedPoints"] == 2


def test_score_is_weighted_by_points_not_question_count():
    """One correct 2-point answer out of 4 total points is 50%, not 33%."""
    result = grading_handler.score_submission(["q_1", "q_2", "q_3"], {"q_1": 0}, ANSWER_KEY)
    assert result["score"] == 50.0


def test_score_rounds_to_two_decimals():
    key = {"q_%d" % i: {"answerIndex": 0, "points": 1, "options": ["A"], "explanation": ""}
           for i in range(3)}
    result = grading_handler.score_submission(list(key), {"q_0": 0}, key)
    assert result["score"] == 33.33


def test_question_deleted_after_the_paper_was_served_is_excluded():
    result = grading_handler.score_submission(
        ["q_1", "q_removed"], {"q_1": 0}, ANSWER_KEY
    )
    assert result["totalPoints"] == 2 and result["score"] == 100.0
    assert result["questionCount"] == 1
    assert any(entry["status"] == "unavailable" for entry in result["review"])


def test_empty_paper_does_not_divide_by_zero():
    result = grading_handler.score_submission([], {}, ANSWER_KEY)
    assert result["score"] == 0.0 and result["totalPoints"] == 0


def test_answer_for_unserved_question_cannot_earn_points():
    result = grading_handler.score_submission(["q_1"], {"q_1": 0, "q_2": 1}, ANSWER_KEY)
    assert result["earnedPoints"] == 2 and result["totalPoints"] == 2


# --- worker behaviour -------------------------------------------------------


def seed_submission(aws_stub, submission_id="sub_1", status="submitted", answers=None):
    aws_stub.exams.seed({"examId": "ex_1", "title": "T", "passScore": 50, "status": "published"})
    for question_id, meta in ANSWER_KEY.items():
        aws_stub.questions.seed(
            {"examId": "ex_1", "questionId": question_id, "text": "?",
             "options": meta["options"], "answerIndex": meta["answerIndex"],
             "points": meta["points"], "explanation": meta["explanation"], "position": 0}
        )
    aws_stub.submissions.seed(
        {"submissionId": submission_id, "examId": "ex_1", "userId": "u_1",
         "userExamKey": "u_1#ex_1", "status": status, "startedAt": ids.now_iso(),
         "submittedAt": ids.now_iso(), "questionOrder": list(ANSWER_KEY),
         "optionOrders": {q: list(range(len(m["options"]))) for q, m in ANSWER_KEY.items()},
         "answers": answers if answers is not None else {"q_1": 0, "q_2": 1, "q_3": 1}}
    )
    return submission_id


def sqs_event(*submission_ids, raw=None):
    records = []
    if raw is not None:
        records.append({"messageId": "m_raw", "body": raw})
    for index, submission_id in enumerate(submission_ids):
        records.append(
            {"messageId": "m_%d" % index,
             "body": json.dumps({"submissionId": submission_id, "examId": "ex_1"})}
        )
    return {"Records": records}


def test_worker_grades_and_writes_the_result(aws_stub, context):
    seed_submission(aws_stub)
    assert grading_handler.lambda_handler(sqs_event("sub_1"), context)["batchItemFailures"] == []
    item = aws_stub.submissions.items[("sub_1", None)]
    assert item["status"] == "graded" and float(item["score"]) == 100.0
    assert item["gradedAt"] and item["passed"] is True and len(item["review"]) == 3


def test_duplicate_delivery_is_idempotent(aws_stub, context):
    """SQS standard queues deliver at least once, so this WILL happen."""
    seed_submission(aws_stub)
    grading_handler.lambda_handler(sqs_event("sub_1"), context)
    first_graded_at = aws_stub.submissions.items[("sub_1", None)]["gradedAt"]
    updates_before = aws_stub.submissions.calls["update"]

    result = grading_handler.lambda_handler(sqs_event("sub_1", "sub_1", "sub_1"), context)
    assert result["batchItemFailures"] == []
    assert aws_stub.submissions.items[("sub_1", None)]["gradedAt"] == first_graded_at
    # No further writes: the duplicates were short-circuited on read.
    assert aws_stub.submissions.calls["update"] == updates_before


def test_poison_message_is_acknowledged_not_retried_forever(aws_stub, context):
    seed_submission(aws_stub)
    result = grading_handler.lambda_handler(sqs_event(raw="this is not json"), context)
    assert result["batchItemFailures"] == []
    assert aws_stub.sns.published, "a permanent failure should raise an SNS alert"


def test_message_for_missing_submission_is_permanent(aws_stub, context):
    seed_submission(aws_stub)
    result = grading_handler.lambda_handler(sqs_event("sub_nonexistent"), context)
    assert result["batchItemFailures"] == []


def test_permanent_failure_marks_the_submission_failed(aws_stub, context):
    seed_submission(aws_stub, status="in_progress")
    grading_handler.lambda_handler(sqs_event("sub_1"), context)
    item = aws_stub.submissions.items[("sub_1", None)]
    assert item["status"] == "failed" and "gradingError" in item


def test_transient_failure_is_returned_for_redelivery(aws_stub, context):
    seed_submission(aws_stub)
    aws_stub.submissions.fail_next_update = True
    result = grading_handler.lambda_handler(sqs_event("sub_1"), context)
    assert result["batchItemFailures"] == [{"itemIdentifier": "m_0"}]
    assert "gradedAt" not in aws_stub.submissions.items[("sub_1", None)]


def test_one_bad_message_does_not_fail_the_whole_batch(aws_stub, context):
    """Partial batch failure: the good messages must not be redelivered."""
    seed_submission(aws_stub, "sub_1")
    seed_submission(aws_stub, "sub_2")
    event = sqs_event("sub_1", "sub_2", raw="not json at all")
    result = grading_handler.lambda_handler(event, context)
    assert result["batchItemFailures"] == []
    assert aws_stub.submissions.items[("sub_1", None)]["status"] == "graded"
    assert aws_stub.submissions.items[("sub_2", None)]["status"] == "graded"


def test_a_batch_reads_each_exam_once(aws_stub, context):
    """Up to 100 papers arrive together, nearly always for the same exam."""
    for submission_id in ("sub_1", "sub_2", "sub_3"):
        seed_submission(aws_stub, submission_id)
    grading_handler.lambda_handler(sqs_event("sub_1", "sub_2", "sub_3"), context)
    assert all(aws_stub.submissions.items[(s, None)]["status"] == "graded"
               for s in ("sub_1", "sub_2", "sub_3"))
    assert aws_stub.exams.calls["get"] == 1 and aws_stub.questions.calls["query"] == 1
    # The next batch reads again, so an exam edited in between is graded as it is now.
    seed_submission(aws_stub, "sub_4")
    grading_handler.lambda_handler(sqs_event("sub_4"), context)
    assert aws_stub.exams.calls["get"] == 2 and aws_stub.questions.calls["query"] == 2


def test_a_failed_read_is_not_kept_for_the_rest_of_the_batch(aws_stub, context, monkeypatch):
    seed_submission(aws_stub, "sub_1")
    seed_submission(aws_stub, "sub_2")
    query, calls = aws_stub.questions.query, []

    def fail_once(**kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise fakes.SimulatedServiceError()
        return query(**kwargs)

    monkeypatch.setattr(aws_stub.questions, "query", fail_once)
    outcome = grading_handler.lambda_handler(sqs_event("sub_1", "sub_2"), context)
    assert outcome["batchItemFailures"] == [{"itemIdentifier": "m_0"}]
    assert aws_stub.submissions.items[("sub_2", None)]["status"] == "graded"


def test_retry_after_a_transient_failure_succeeds(aws_stub, context):
    seed_submission(aws_stub)
    aws_stub.submissions.fail_next_update = True
    grading_handler.lambda_handler(sqs_event("sub_1"), context)
    retry = grading_handler.lambda_handler(sqs_event("sub_1"), context)
    assert retry["batchItemFailures"] == []
    assert aws_stub.submissions.items[("sub_1", None)]["status"] == "graded"


def test_empty_event_is_handled(aws_stub, context):
    assert grading_handler.lambda_handler({}, context) == {"batchItemFailures": []}


def test_blank_submission_scores_zero_and_still_grades(aws_stub, context):
    seed_submission(aws_stub, answers={})
    grading_handler.lambda_handler(sqs_event("sub_1"), context)
    item = aws_stub.submissions.items[("sub_1", None)]
    assert item["status"] == "graded" and float(item["score"]) == 0.0 and item["passed"] is False


def test_worker_reads_the_answer_key_but_result_stores_no_option_text(aws_stub, context):
    seed_submission(aws_stub)
    grading_handler.lambda_handler(sqs_event("sub_1"), context)
    review = aws_stub.submissions.items[("sub_1", None)]["review"]
    for entry in review:
        assert set(entry) <= {"questionId", "status", "chosenIndex", "correctIndex",
                              "points", "maxPoints", "explanation"}
