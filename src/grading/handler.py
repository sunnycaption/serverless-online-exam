"""Grading worker: SQS -> grade -> DynamoDB.

Reliability design:

  * Idempotency. The final write is guarded by
    ConditionExpression attribute_not_exists(gradedAt). SQS standard queues
    guarantee at-least-once delivery, so the same submission WILL occasionally
    arrive twice; the second delivery hits the condition, is logged, and is
    acknowledged as success rather than retried forever.
  * Partial batch failure. The event source mapping runs with
    ReportBatchItemFailures, and this function returns batchItemFailures, so
    one poison message in a batch does not force the others to be redelivered
    and regraded.
  * Dead letter queue. After maxReceiveCount=3 the message moves to the DLQ,
    which has a CloudWatch alarm on it wired to SNS.
  * Permanent vs transient failure. A malformed message can never succeed, so
    it is marked failed on the submission and acknowledged; a DynamoDB or
    network error is transient, so it is returned as a batch item failure and
    retried.
"""
import json

from common import aws, config, ids
from common.logging_utils import get_logger, log_event, timer

logger = get_logger("grading")
aws.preload()


class PermanentFailure(Exception):
    """Retrying will never help."""


def _load_answer_key(exam_id):
    """Read the question bank WITH the answer key. Only this function does so."""
    table = aws.table(config.table_questions())
    kwargs = {
        "KeyConditionExpression": "examId = :e",
        "ExpressionAttributeValues": {":e": exam_id},
        "ProjectionExpression": "questionId, answerIndex, points, #o, explanation",
        "ExpressionAttributeNames": {"#o": "options"},
    }
    key = {}
    while True:
        page = table.query(**kwargs)
        for item in page.get("Items", []):
            key[item["questionId"]] = {
                "answerIndex": int(item.get("answerIndex", -1)),
                "points": int(item.get("points", 1)),
                "options": [str(option) for option in item.get("options", [])],
                "explanation": item.get("explanation", ""),
            }
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return key


def _exam_and_key(exam_id, seen):
    """One read per exam and batch: up to 100 papers of the same exam share it."""
    if exam_id not in seen:
        exam = aws.table(config.table_exams()).get_item(Key={"examId": exam_id}).get("Item") or {}
        seen[exam_id] = exam, _load_answer_key(exam_id)
    return seen[exam_id]


def score_submission(question_order, answers, answer_key, option_orders=None):
    """Pure scoring function. No AWS calls, so it is directly unit-testable.

    answers maps questionId -> ORIGINAL option index, already resolved by the
    submission function. review records what the student picked and what was
    correct, in original-index space, for display after grading.
    """
    option_orders = option_orders or {}
    earned = 0
    total = 0
    correct_count = 0
    review = []

    for question_id in question_order:
        meta = answer_key.get(question_id)
        if meta is None:
            # The question was deleted after the paper was served. It cannot be
            # scored, so it is excluded from the total rather than marked wrong.
            review.append({"questionId": question_id, "status": "unavailable"})
            continue
        points = meta["points"]
        total += points
        chosen = answers.get(question_id)
        is_correct = chosen is not None and chosen == meta["answerIndex"]
        if is_correct:
            earned += points
            correct_count += 1
        review.append(
            {
                "questionId": question_id,
                "status": "correct" if is_correct else ("blank" if chosen is None else "incorrect"),
                "chosenIndex": chosen,
                "correctIndex": meta["answerIndex"],
                "points": points if is_correct else 0,
                "maxPoints": points,
                "explanation": meta["explanation"],
            }
        )

    score = round(100.0 * earned / total, 2) if total else 0.0
    return {
        "earnedPoints": earned,
        "totalPoints": total,
        "correctCount": correct_count,
        "questionCount": len([r for r in review if r.get("status") != "unavailable"]),
        "score": score,
        "review": review,
    }


def _grade_one(message_body, seen):
    try:
        payload = json.loads(message_body)
        submission_id = payload["submissionId"]
    except (json.JSONDecodeError, TypeError, KeyError):
        raise PermanentFailure("message is not a valid grading request")

    submissions = aws.table(config.table_submissions())
    item = submissions.get_item(Key={"submissionId": submission_id}, ConsistentRead=True).get("Item")
    if not item:
        raise PermanentFailure("submission %s does not exist" % submission_id)
    if item.get("gradedAt"):
        log_event(logger, "duplicate delivery ignored", submissionId=submission_id)
        return "already_graded"
    if item.get("status") not in ("submitted", "failed"):
        raise PermanentFailure("submission %s is in state %r" % (submission_id, item.get("status")))

    exam_id = item["examId"]
    exam, answer_key = _exam_and_key(exam_id, seen)
    if not answer_key:
        raise PermanentFailure("exam %s has no questions to grade against" % exam_id)

    from common.responses import to_plain

    result = score_submission(
        to_plain(item.get("questionOrder", []) or []),
        to_plain(item.get("answers", {}) or {}),
        answer_key,
        to_plain(item.get("optionOrders", {}) or {}),
    )
    pass_score = int(exam.get("passScore", 50))
    graded_at = ids.now_iso()

    try:
        submissions.update_item(
            Key={"submissionId": submission_id},
            UpdateExpression=(
                "SET #s = :graded, score = :score, earnedPoints = :earned, "
                "totalPoints = :total, correctCount = :correct, questionCount = :qcount, "
                "passed = :passed, review = :review, gradedAt = :at"
            ),
            ConditionExpression="attribute_not_exists(gradedAt)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":graded": "graded",
                ":score": aws.to_decimal(result["score"]),
                ":earned": result["earnedPoints"],
                ":total": result["totalPoints"],
                ":correct": result["correctCount"],
                ":qcount": result["questionCount"],
                ":passed": result["score"] >= pass_score,
                ":review": result["review"],
                ":at": graded_at,
            },
        )
    except Exception as exc:  # noqa: BLE001
        if aws.is_conditional_check_failed(exc):
            log_event(logger, "lost the idempotency race, already graded",
                      submissionId=submission_id)
            return "already_graded"
        raise

    log_event(logger, "submission graded", submissionId=submission_id, examId=exam_id,
              score=result["score"], correct=result["correctCount"],
              questions=result["questionCount"])
    return "graded"


def _mark_failed(message_body, reason):
    try:
        submission_id = json.loads(message_body).get("submissionId")
    except (json.JSONDecodeError, TypeError, AttributeError):
        return
    if not submission_id:
        return
    try:
        aws.table(config.table_submissions()).update_item(
            Key={"submissionId": submission_id},
            UpdateExpression="SET #s = :failed, gradingError = :reason, failedAt = :at",
            ConditionExpression="attribute_exists(submissionId) AND attribute_not_exists(gradedAt)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":failed": "failed",
                ":reason": str(reason)[:500],
                ":at": ids.now_iso(),
            },
        )
    except Exception:  # noqa: BLE001
        logger.exception("could not record grading failure")


def _notify(subject, message):
    topic = config.alerts_topic_arn()
    if not topic:
        return
    try:
        aws.sns().publish(TopicArn=topic, Subject=subject[:100], Message=message[:4000])
    except Exception:  # noqa: BLE001
        logger.exception("SNS publish failed")


def lambda_handler(event, context):
    records = event.get("Records", []) or []
    failures = []
    counts = {"graded": 0, "already_graded": 0, "permanent": 0, "transient": 0}
    elapsed = timer()
    seen = {}

    for record in records:
        message_id = record.get("messageId")
        body = record.get("body", "")
        try:
            outcome = _grade_one(body, seen)
            counts[outcome] = counts.get(outcome, 0) + 1
        except PermanentFailure as exc:
            # Acknowledged on purpose: a retry cannot change the outcome, and
            # leaving it in the queue would only age the backlog.
            counts["permanent"] += 1
            logger.error("permanent grading failure: %s" % exc,
                         extra={"extra_fields": {"messageId": message_id}})
            _mark_failed(body, exc)
            _notify("[exam-platform] grading rejected a submission", str(exc))
        except Exception as exc:  # noqa: BLE001
            # Transient: hand it back to SQS for redelivery, up to maxReceiveCount.
            counts["transient"] += 1
            logger.exception("transient grading failure",
                             extra={"extra_fields": {"messageId": message_id}})
            failures.append({"itemIdentifier": message_id})

    log_event(logger, "grading batch finished", received=len(records), ms=elapsed(), **counts)
    return {"batchItemFailures": failures}
