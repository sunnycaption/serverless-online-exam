"""Submission function: start an attempt, submit answers, read a result.

This is the function the load test drives, so it gets half of the 10 instances
the lab allows, and its throttling is what is measured.

Three correctness properties are enforced here:

  * Reload safety. Calling /start twice inside the same attempt returns the
    same submissionId and the same question order, so a student who refreshes
    does not lose their paper. That holds for two calls at the same moment too:
    both ask for the same id, and a conditional write creates it only once.
  * Single submission. The transition in_progress -> submitted is a conditional
    update, so a double-clicked submit button produces one graded attempt and
    one 409, never two queue messages that both grade.
  * No paper is stranded. The answers are stored first and queued second, so a
    submit that finds an ungraded paper queues it again before answering 409.
  * No answer leakage. Correct answers are not read by this function at all
    before grading; /results returns the answer key only once gradedAt is set.
"""
from common import aws, config, ids, shuffle, validation
from common.auth_guard import authenticate
from common.errors import Conflict, Forbidden, NotFound, TooManyRequests
from common.logging_utils import get_logger, log_event
from common.responses import accepted, ok, to_plain
from common.router import Router

logger = get_logger("submissions")
aws.preload(config.get_jwt_secret, aws.sqs)

SUBMIT_GRACE_SECONDS = 60


def _load_exam(exam_id):
    exam = aws.table(config.table_exams()).get_item(Key={"examId": exam_id}).get("Item")
    if not exam:
        raise NotFound("Exam not found", code="EXAM_NOT_FOUND")
    return exam


def _recent_attempts(user_id, exam_id):
    """Index lookup: this student's recent attempts at this exam.

    The userExam-index projects only status, expiresAt and attemptNo, so this
    is cheap. It is also eventually consistent, which is why callers that need
    the full record (questionOrder, optionOrders) must then read the base table
    with _load_attempt rather than trusting the index copy.
    """
    result = aws.table(config.table_submissions()).query(
        IndexName="userExam-index",
        KeyConditionExpression="userExamKey = :k",
        ExpressionAttributeValues={":k": ids.user_exam_key(user_id, exam_id)},
        ScanIndexForward=False,
        Limit=10,
    )
    return result.get("Items", [])


def _load_attempt(submission_id):
    """Authoritative, strongly consistent read of one submission."""
    return aws.table(config.table_submissions()).get_item(
        Key={"submissionId": submission_id}, ConsistentRead=True
    ).get("Item")


def _read_questions(exam_id):
    """Read the question bank WITHOUT the answer key.

    ProjectionExpression is the important part: answerIndex is never loaded
    into this function's memory, so no logging or serialisation mistake in this
    code path can disclose it.
    """
    table = aws.table(config.table_questions())
    items = []
    kwargs = {
        "KeyConditionExpression": "examId = :e",
        "ExpressionAttributeValues": {":e": exam_id},
        "ProjectionExpression": "questionId, #t, #o, points, #p",
        "ExpressionAttributeNames": {"#t": "text", "#o": "options", "#p": "position"},
    }
    while True:
        page = table.query(**kwargs)
        items.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return items


def _student_question_payload(exam, submission_id, secret):
    """The paper as this attempt sees it, shuffled server-side."""
    items = _read_questions(exam["examId"])
    items.sort(key=lambda item: (int(item.get("position", 0)), item["questionId"]))
    question_ids = [item["questionId"] for item in items]
    if not question_ids:
        raise Conflict("This exam has no questions yet", code="NO_QUESTIONS")

    order = (
        shuffle.shuffled_question_order(question_ids, secret, submission_id)
        if exam.get("shuffleQuestions", True)
        else list(question_ids)
    )
    by_id = {item["questionId"]: item for item in items}

    option_orders = {}
    payload = []
    for question_id in order:
        item = by_id[question_id]
        options = [str(option) for option in item.get("options", [])]
        displayed = (
            shuffle.shuffled_option_map(question_id, len(options), secret, submission_id)
            if exam.get("shuffleOptions", True)
            else list(range(len(options)))
        )
        option_orders[question_id] = displayed
        payload.append(
            {
                "questionId": question_id,
                "text": item.get("text"),
                "options": shuffle.apply_option_order(options, displayed),
                "points": to_plain(item.get("points", 1)),
            }
        )
    return order, option_orders, payload


def _resume(exam, attempt, secret, user_id):
    _, _, payload = _student_question_payload(exam, attempt["submissionId"], secret)
    log_event(logger, "attempt resumed", submissionId=attempt["submissionId"],
              userId=user_id, examId=exam["examId"])
    return ok(
        {
            "submissionId": attempt["submissionId"],
            "resumed": True,
            "expiresAt": attempt.get("expiresAt"),
            "durationMinutes": to_plain(exam.get("durationMinutes")),
            "questions": payload,
        }
    )


def start_exam(event, context):
    principal = authenticate(event)
    exam_id = validation.path_param(event, "examId")
    exam = _load_exam(exam_id)
    if exam.get("status") != "published":
        raise Conflict("This exam is not open", code="EXAM_NOT_PUBLISHED")

    secret = config.get_jwt_secret()
    now_epoch = ids.now_epoch()
    attempts = _recent_attempts(principal.user_id, exam_id)

    # Resume an attempt that is still running, so a reload is not a new paper.
    for attempt in attempts:
        if attempt.get("status") == "in_progress" and ids.iso_to_epoch(attempt.get("expiresAt")) > now_epoch:
            return _resume(exam, attempt, secret, principal.user_id)

    # An attempt that ran out counts too, otherwise opening the paper and waiting
    # gives a new one every time. Only an attempt the grader rejected is given back.
    used = [a for a in attempts if a.get("status") != "failed"]
    max_attempts = int(exam.get("maxAttempts", 1))
    if len(used) >= max_attempts:
        details = {"maxAttempts": max_attempts}
        handed_in = [a for a in used if a.get("status") != "in_progress"]
        if handed_in:
            # The student's own newest paper, so its score can still be opened.
            details["submissionId"] = handed_in[0]["submissionId"]
        raise TooManyRequests(
            "Attempt limit reached for this exam",
            code="ATTEMPT_LIMIT_REACHED",
            details=details,
        )

    # The id follows from the student, the exam and the number of the attempt, and nobody
    # without the secret can work it out. Two requests at the same moment do not see each
    # other's attempt in the index, but they want the same id, so only one can create it.
    user_exam_key = ids.user_exam_key(principal.user_id, exam_id)
    number = 1 + max((int(a["attemptNo"]) for a in attempts), default=0)
    submission_id = "sub_" + shuffle.derive_seed(secret, user_exam_key, "attempt %d" % number).hex()[:32]
    duration = int(exam.get("durationMinutes", 30))
    started_at = ids.now_iso()
    expires_at = ids.now_iso(duration * 60)
    order, option_orders, payload = _student_question_payload(exam, submission_id, secret)

    try:
        aws.table(config.table_submissions()).put_item(
            Item={
                "submissionId": submission_id,
                "examId": exam_id,
                "userId": principal.user_id,
                "userExamKey": user_exam_key,
                "status": "in_progress",
                "attemptNo": number,
                "startedAt": started_at,
                "expiresAt": expires_at,
                # The permutations are persisted so that grading and any later
                # audit never depend on the signing secret still holding the same
                # value, even though they are also reproducible from it.
                "questionOrder": order,
                "optionOrders": option_orders,
                "ttl": now_epoch + config.submission_ttl_days() * 86400,
            },
            ConditionExpression="attribute_not_exists(submissionId)",
        )
    except Exception as exc:  # noqa: BLE001
        if aws.is_conditional_check_failed(exc):
            return _resume(exam, _load_attempt(submission_id), secret, principal.user_id)
        raise
    log_event(logger, "attempt started", submissionId=submission_id, userId=principal.user_id,
              examId=exam_id, questions=len(order))
    return ok(
        {
            "submissionId": submission_id,
            "resumed": False,
            "startedAt": started_at,
            "expiresAt": expires_at,
            "durationMinutes": duration,
            "questions": payload,
        }
    )


def _queue_for_grading(attempt):
    aws.sqs().send_message(
        QueueUrl=config.grading_queue_url(),
        MessageBody=aws.json_dumps(
            {
                "submissionId": attempt["submissionId"],
                "examId": attempt["examId"],
                "userId": attempt["userId"],
                "submittedAt": attempt["submittedAt"],
            }
        ),
        MessageAttributes={
            "examId": {"DataType": "String", "StringValue": attempt["examId"]},
            "stage": {"DataType": "String", "StringValue": config.stage()},
        },
    )


def submit_exam(event, context):
    principal = authenticate(event)
    exam_id = validation.path_param(event, "examId")
    body = validation.parse_body(event.get("body"), config.max_body_bytes())
    answers = validation.validate_submit(body)

    # The newest attempt is meant, unless the client says which paper it holds: a tab
    # that was asleep must not hand in the next attempt with answers to the old one.
    # The index copy carries only status/expiresAt/attemptNo and may be stale, so the
    # base table has the last word, also about whose attempt this is.
    submission_id = validation.optional_str(body, "submissionId", 64) or next(
        (a["submissionId"] for a in _recent_attempts(principal.user_id, exam_id)
         if a.get("status") != "failed"), None)
    attempt = _load_attempt(submission_id) if submission_id else None
    if not attempt or attempt["userExamKey"] != ids.user_exam_key(principal.user_id, exam_id):
        raise Conflict("No attempt in progress for this exam", code="NO_ACTIVE_ATTEMPT")
    if attempt.get("status") != "in_progress":
        # Sent twice. If the first request stored the answers but could not queue
        # them, this is the student's only way to a score; the grader ignores a
        # paper that is already graded.
        if attempt.get("status") == "submitted":
            _queue_for_grading(attempt)
        raise Conflict("This attempt has already been submitted", code="ALREADY_SUBMITTED")

    now_epoch = ids.now_epoch()
    expires_epoch = ids.iso_to_epoch(attempt.get("expiresAt"))
    if now_epoch > expires_epoch + SUBMIT_GRACE_SECONDS:
        raise Conflict("The time allowed for this attempt has passed", code="ATTEMPT_EXPIRED")
    late = now_epoch > expires_epoch

    option_orders = to_plain(attempt.get("optionOrders", {}) or {})
    allowed = set(to_plain(attempt.get("questionOrder", []) or []))
    resolved = {}
    ignored = []
    for question_id, position in answers.items():
        if question_id not in allowed:
            # An answer for a question that was never served to this attempt.
            ignored.append(question_id)
            continue
        original = shuffle.resolve_original_index(option_orders.get(question_id, []), position)
        if original is None:
            ignored.append(question_id)
            continue
        resolved[question_id] = original

    submitted_at = ids.now_iso()
    try:
        aws.table(config.table_submissions()).update_item(
            Key={"submissionId": attempt["submissionId"]},
            UpdateExpression=(
                "SET #s = :submitted, answers = :answers, submittedAt = :at, "
                "late = :late, answeredCount = :count"
            ),
            # The guard that makes a double submit safe.
            ConditionExpression="#s = :in_progress",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":submitted": "submitted",
                ":in_progress": "in_progress",
                ":answers": resolved,
                ":at": submitted_at,
                ":late": late,
                ":count": len(resolved),
            },
        )
    except Exception as exc:  # noqa: BLE001
        if aws.is_conditional_check_failed(exc):
            raise Conflict("This attempt has already been submitted", code="ALREADY_SUBMITTED")
        raise

    _queue_for_grading(dict(attempt, submittedAt=submitted_at))
    log_event(logger, "attempt submitted", submissionId=attempt["submissionId"],
              userId=principal.user_id, examId=exam_id, answered=len(resolved),
              ignored=len(ignored), late=late)
    return accepted(
        {
            "submissionId": attempt["submissionId"],
            "status": "queued_for_grading",
            "answeredCount": len(resolved),
            "ignoredAnswers": len(ignored),
            "late": late,
            "resultUrl": "/results/%s" % attempt["submissionId"],
        }
    )


def _review_as_seen(item):
    """The stored review counts options in the authored order. The student saw them
    shuffled, so give positions in that order, with the texts they refer to."""
    questions = {q["questionId"]: q for q in _read_questions(item["examId"])}
    orders = to_plain(item.get("optionOrders") or {})
    review = to_plain(item.get("review", []))
    for entry in review:
        question = questions.get(entry["questionId"])
        displayed = orders.get(entry["questionId"])
        if not question or not displayed:
            continue  # the question was deleted after the paper was served
        entry["text"] = question.get("text")
        entry["options"] = shuffle.apply_option_order(question["options"], displayed)
        for field in ("chosenIndex", "correctIndex"):
            entry[field] = shuffle.displayed_position(displayed, entry.get(field))
    return review


def get_result(event, context):
    principal = authenticate(event)
    submission_id = validation.path_param(event, "submissionId")
    item = aws.table(config.table_submissions()).get_item(
        Key={"submissionId": submission_id}
    ).get("Item")
    if not item:
        raise NotFound("Submission not found", code="SUBMISSION_NOT_FOUND")
    if item.get("userId") != principal.user_id and not principal.is_admin:
        # Deliberately 403 and not 404: the caller is authenticated, and the
        # submission id is opaque, so there is nothing to enumerate.
        raise Forbidden("This result belongs to another student", code="NOT_YOUR_SUBMISSION")

    status = item.get("status", "unknown")
    payload = {
        "submissionId": submission_id,
        "examId": item.get("examId"),
        "status": status,
        "startedAt": item.get("startedAt"),
        "submittedAt": item.get("submittedAt"),
    }
    if status != "graded":
        payload["message"] = "Grading is still in progress. Poll this endpoint again."
        return ok(payload)

    payload.update(
        {
            "score": to_plain(item.get("score")),
            "correctCount": to_plain(item.get("correctCount")),
            "questionCount": to_plain(item.get("questionCount")),
            "earnedPoints": to_plain(item.get("earnedPoints")),
            "totalPoints": to_plain(item.get("totalPoints")),
            "passed": bool(item.get("passed", False)),
            "gradedAt": item.get("gradedAt"),
            "review": _review_as_seen(item),
        }
    )
    return ok(payload)


_router = (
    Router()
    .add("POST", "/exams/{examId}/start", start_exam)
    .add("POST", "/exams/{examId}/submit", submit_exam)
    .add("GET", "/results/{submissionId}", get_result)
)


def lambda_handler(event, context):
    return _router.dispatch(event, context)
