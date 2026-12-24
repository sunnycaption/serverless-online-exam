"""Exam function: exam catalogue and question bank management.

Note what this function does NOT do: it never returns question text to a
student. Questions are only ever handed out by the submission function, in a
per-attempt shuffled order, as part of POST /exams/{examId}/start. Serving the
paper from a cacheable GET would hand every student an identical, shareable
copy of the exam.
"""
from common import aws, config, ids, validation
from common.auth_guard import authenticate, require_admin
from common.errors import Conflict, NotFound, ValidationError
from common.logging_utils import get_logger, log_event
from common.responses import created, ok, to_plain
from common.router import Router

logger = get_logger("exams")
aws.preload(config.get_jwt_secret)

PUBLIC_EXAM_FIELDS = (
    "examId",
    "title",
    "description",
    "durationMinutes",
    "questionCount",
    "passScore",
    "status",
    "maxAttempts",
    "createdAt",
)


def _public_view(item):
    return {field: to_plain(item.get(field)) for field in PUBLIC_EXAM_FIELDS if field in item}


def list_exams(event, context):
    principal = authenticate(event)
    status = (event.get("queryStringParameters") or {}).get("status") or "published"
    if status not in ("draft", "published", "closed"):
        raise ValidationError("Query parameter 'status' must be draft, published or closed")
    if status != "published":
        require_admin(principal)
    limit = validation.query_int(event, "limit", 1, 100, 50)

    result = aws.table(config.table_exams()).query(
        IndexName="status-index",
        KeyConditionExpression="#s = :s",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": status},
        ScanIndexForward=False,
        Limit=limit,
    )
    return ok(
        {
            "exams": [_public_view(item) for item in result.get("Items", [])],
            "count": result.get("Count", 0),
        }
    )


def get_exam(event, context):
    authenticate(event)
    exam_id = validation.path_param(event, "examId")
    item = aws.table(config.table_exams()).get_item(Key={"examId": exam_id}).get("Item")
    if not item:
        raise NotFound("Exam not found", code="EXAM_NOT_FOUND")
    return ok({"exam": _public_view(item)})


def create_exam(event, context):
    principal = require_admin(authenticate(event))
    body = validation.parse_body(event.get("body"), config.max_body_bytes())
    data = validation.validate_create_exam(body)

    exam_id = ids.new_id("ex_")
    item = dict(data)
    item.update(
        {
            "examId": exam_id,
            "questionCount": 0,
            "createdBy": principal.user_id,
            "createdAt": ids.now_iso(),
            "updatedAt": ids.now_iso(),
        }
    )
    aws.table(config.table_exams()).put_item(
        Item=item, ConditionExpression="attribute_not_exists(examId)"
    )
    log_event(logger, "exam created", examId=exam_id, by=principal.user_id)
    return created({"exam": _public_view(item)})


def add_questions(event, context):
    principal = require_admin(authenticate(event))
    exam_id = validation.path_param(event, "examId")
    body = validation.parse_body(event.get("body"), config.max_body_bytes())
    questions = validation.validate_questions(body)

    exams = aws.table(config.table_exams())
    exam = exams.get_item(Key={"examId": exam_id}).get("Item")
    if not exam:
        raise NotFound("Exam not found", code="EXAM_NOT_FOUND")
    if exam.get("status") == "closed":
        raise Conflict("A closed exam cannot be edited", code="EXAM_CLOSED")

    questions_table = aws.table(config.table_questions())
    stored = []
    with questions_table.batch_writer() as batch:
        for position, question in enumerate(questions):
            question_id = ids.new_id("q_")
            batch.put_item(
                Item={
                    "examId": exam_id,
                    "questionId": question_id,
                    "text": question["text"],
                    "options": question["options"],
                    # answerIndex is stored here and read only by the grading
                    # function. Student-facing reads use a ProjectionExpression
                    # that excludes it.
                    "answerIndex": question["answerIndex"],
                    "points": question["points"],
                    "explanation": question["explanation"],
                    "position": position,
                    "createdAt": ids.now_iso(),
                }
            )
            stored.append(question_id)

    updated = exams.update_item(
        Key={"examId": exam_id},
        UpdateExpression="SET questionCount = if_not_exists(questionCount, :zero) + :n, updatedAt = :t",
        ExpressionAttributeValues={":n": len(stored), ":zero": 0, ":t": ids.now_iso()},
        ReturnValues="ALL_NEW",
    )
    log_event(logger, "questions added", examId=exam_id, added=len(stored), by=principal.user_id)
    return created(
        {
            "examId": exam_id,
            "added": len(stored),
            "questionIds": stored,
            "questionCount": to_plain(updated["Attributes"].get("questionCount")),
        }
    )


def publish_exam(event, context):
    principal = require_admin(authenticate(event))
    exam_id = validation.path_param(event, "examId")
    body = validation.parse_body(event.get("body"), config.max_body_bytes())
    validation.reject_unknown(body, {"status"})
    status = validation.require_str(body, "status", 16)
    if status not in ("draft", "published", "closed"):
        raise ValidationError("Field 'status' must be draft, published or closed")

    exams = aws.table(config.table_exams())
    exam = exams.get_item(Key={"examId": exam_id}).get("Item")
    if not exam:
        raise NotFound("Exam not found", code="EXAM_NOT_FOUND")
    if status == "published" and int(exam.get("questionCount", 0)) < 1:
        raise Conflict("An exam with no questions cannot be published", code="NO_QUESTIONS")

    result = exams.update_item(
        Key={"examId": exam_id},
        UpdateExpression="SET #s = :s, updatedAt = :t",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":s": status, ":t": ids.now_iso()},
        ReturnValues="ALL_NEW",
    )
    log_event(logger, "exam status changed", examId=exam_id, status=status, by=principal.user_id)
    return ok({"exam": _public_view(result["Attributes"])})


_router = (
    Router()
    .add("GET", "/exams", list_exams)
    .add("GET", "/exams/{examId}", get_exam)
    .add("POST", "/exams", create_exam)
    .add("POST", "/exams/{examId}/questions", add_questions)
    .add("POST", "/exams/{examId}/status", publish_exam)
)


def lambda_handler(event, context):
    return _router.dispatch(event, context)
