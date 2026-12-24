"""Report function: export graded results for an exam as CSV on S3.

The CSV is written with server-side encryption and the bucket blocks all public
access, so the file is handed over as a short-lived presigned URL rather than by
making the object readable. The query uses the exam-index GSI, which is sparse:
it only carries items that have a submittedAt attribute, so attempts still in
progress never appear in an export and no filter expression is needed.
"""
import csv
import io

from common import aws, config, ids, validation
from common.auth_guard import authenticate, require_admin
from common.errors import NotFound
from common.logging_utils import get_logger, log_event
from common.responses import ok, to_plain
from common.router import Router

logger = get_logger("reports")
aws.preload(config.get_jwt_secret, aws.s3)

CSV_COLUMNS = (
    "submissionId",
    "examId",
    "examTitle",
    "userId",
    "email",
    "fullName",
    "attemptNo",
    "status",
    "score",
    "correctCount",
    "questionCount",
    "earnedPoints",
    "totalPoints",
    "passed",
    "late",
    "startedAt",
    "submittedAt",
    "gradedAt",
)
PRESIGN_TTL_SECONDS = 900
MAX_EXPORT_ROWS = 5000


def _collect(exam_id):
    table = aws.table(config.table_submissions())
    kwargs = {
        "IndexName": "exam-index",
        "KeyConditionExpression": "examId = :e",
        "ExpressionAttributeValues": {":e": exam_id},
    }
    rows = []
    while len(rows) < MAX_EXPORT_ROWS:
        page = table.query(**kwargs)
        rows.extend(page.get("Items", []))
        if "LastEvaluatedKey" not in page:
            break
        kwargs["ExclusiveStartKey"] = page["LastEvaluatedKey"]
    return rows[:MAX_EXPORT_ROWS]


def _user_lookup(user_ids):
    """Resolve names and emails in one BatchGetItem per 100 students."""
    table_name = config.table_users()
    client = aws.ddb_client()
    found = {}
    unique = sorted({uid for uid in user_ids if uid})
    for offset in range(0, len(unique), 100):
        chunk = unique[offset : offset + 100]
        response = client.batch_get_item(
            RequestItems={
                table_name: {
                    "Keys": [{"userId": {"S": uid}} for uid in chunk],
                    "ProjectionExpression": "userId, email, fullName",
                }
            }
        )
        for raw in response.get("Responses", {}).get(table_name, []):
            item = aws.deserialize(raw)
            found[item["userId"]] = item
    return found


def export_csv(event, context):
    principal = require_admin(authenticate(event))
    exam_id = validation.path_param(event, "examId")

    exam = aws.table(config.table_exams()).get_item(Key={"examId": exam_id}).get("Item")
    if not exam:
        raise NotFound("Exam not found", code="EXAM_NOT_FOUND")

    submissions = _collect(exam_id)
    users = _user_lookup([item.get("userId") for item in submissions])

    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    graded = 0
    score_total = 0.0
    passed_total = 0
    for item in submissions:
        plain = to_plain(item)
        user = users.get(plain.get("userId"), {})
        if plain.get("status") == "graded":
            graded += 1
            score_total += float(plain.get("score") or 0)
            if plain.get("passed"):
                passed_total += 1
        writer.writerow(
            {
                "submissionId": plain.get("submissionId"),
                "examId": exam_id,
                "examTitle": exam.get("title"),
                "userId": plain.get("userId"),
                "email": user.get("email", ""),
                "fullName": user.get("fullName", ""),
                "attemptNo": plain.get("attemptNo"),
                "status": plain.get("status"),
                "score": plain.get("score"),
                "correctCount": plain.get("correctCount"),
                "questionCount": plain.get("questionCount"),
                "earnedPoints": plain.get("earnedPoints"),
                "totalPoints": plain.get("totalPoints"),
                "passed": plain.get("passed"),
                "late": plain.get("late"),
                "startedAt": plain.get("startedAt"),
                "submittedAt": plain.get("submittedAt"),
                "gradedAt": plain.get("gradedAt"),
            }
        )

    bucket = config.reports_bucket()
    key = "reports/%s/%s/results-%s.csv" % (config.stage(), exam_id, ids.now_iso().replace(":", "-"))
    aws.s3().put_object(
        Bucket=bucket,
        Key=key,
        Body=buffer.getvalue().encode("utf-8-sig"),  # BOM so Excel reads UTF-8
        ContentType="text/csv; charset=utf-8",
        ServerSideEncryption="AES256",
        Metadata={"examid": exam_id, "generatedby": principal.user_id},
    )
    url = aws.s3().generate_presigned_url(
        "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=PRESIGN_TTL_SECONDS
    )
    log_event(logger, "csv export written", examId=exam_id, rows=len(submissions),
              key=key, by=principal.user_id)
    return ok(
        {
            "examId": exam_id,
            "rows": len(submissions),
            "s3Bucket": bucket,
            "s3Key": key,
            "downloadUrl": url,
            "expiresInSeconds": PRESIGN_TTL_SECONDS,
            "summary": {
                "graded": graded,
                "averageScore": round(score_total / graded, 2) if graded else 0,
                "passed": passed_total,
                "passRate": round(100.0 * passed_total / graded, 2) if graded else 0,
            },
        }
    )


def exam_stats(event, context):
    require_admin(authenticate(event))
    exam_id = validation.path_param(event, "examId")
    submissions = [to_plain(item) for item in _collect(exam_id)]
    graded = [item for item in submissions if item.get("status") == "graded"]
    scores = sorted(float(item.get("score") or 0) for item in graded)

    def percentile(fraction):
        if not scores:
            return 0
        index = min(len(scores) - 1, max(0, int(round(fraction * (len(scores) - 1)))))
        return round(scores[index], 2)

    return ok(
        {
            "examId": exam_id,
            "submissions": len(submissions),
            "graded": len(graded),
            "pending": len(submissions) - len(graded),
            "averageScore": round(sum(scores) / len(scores), 2) if scores else 0,
            "median": percentile(0.5),
            "p10": percentile(0.1),
            "p90": percentile(0.9),
            "passed": len([item for item in graded if item.get("passed")]),
        }
    )


_router = (
    Router()
    .add("POST", "/reports/exams/{examId}/export", export_csv)
    .add("GET", "/reports/exams/{examId}/stats", exam_stats)
)


def lambda_handler(event, context):
    return _router.dispatch(event, context)
