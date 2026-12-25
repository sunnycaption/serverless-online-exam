"""Input validation applied to every API endpoint.

A tiny schema engine instead of pydantic, because the Lambda package stays
dependency-free. It is deliberately strict:

  * the body must be a JSON object, not a list, string or number;
  * unknown fields are rejected rather than ignored, so a typo in a field name
    fails loudly instead of silently doing nothing;
  * every string has a maximum length, so nothing unbounded reaches DynamoDB;
  * numbers are range-checked and booleans are never accepted where an int is
    expected (in Python `True == 1`, which is a classic validation hole);
  * path parameters are validated with the same rules as the body.
"""
import json
import re

from common.errors import PayloadTooLarge, ValidationError

# Local part: dot-separated atoms, so neither a leading, trailing nor doubled
# dot is accepted. Domain: one or more labels that start and end alphanumeric,
# then a 2+ letter TLD. The looser "[A-Za-z0-9.-]+\.[A-Za-z]{2,}" form that is
# usually copied around accepts "a@example..com"; a unit test caught that.
EMAIL_RE = re.compile(
    r"^[A-Za-z0-9_%+-]+(?:\.[A-Za-z0-9_%+-]+)*"
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}$"
)
ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SAFE_TEXT_RE = re.compile(r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f]*$")

MAX_EMAIL = 254
MAX_PASSWORD = 128
MIN_PASSWORD = 8
MAX_NAME = 120
MAX_TITLE = 200
MAX_DESCRIPTION = 2000
MAX_QUESTION_TEXT = 2000
MAX_OPTION_TEXT = 500
MAX_OPTIONS = 6
MIN_OPTIONS = 2
MAX_QUESTIONS_PER_REQUEST = 100
MAX_ANSWERS = 200


def parse_body(raw_body, max_bytes):
    """Decode and size-check a request body before any JSON parsing."""
    if raw_body is None or raw_body == "":
        raise ValidationError("Request body is required")
    if isinstance(raw_body, str):
        encoded = raw_body.encode("utf-8", errors="replace")
    elif isinstance(raw_body, bytes):
        encoded = raw_body
    else:
        raise ValidationError("Request body must be a JSON string")
    if len(encoded) > max_bytes:
        raise PayloadTooLarge("Request body exceeds %d bytes" % max_bytes)
    try:
        parsed = json.loads(encoded.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValidationError("Request body is not valid JSON")
    if not isinstance(parsed, dict):
        raise ValidationError("Request body must be a JSON object")
    return parsed


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def require_str(data, field, maximum, minimum=1, pattern=None, lower=False):
    value = data.get(field)
    if not isinstance(value, str):
        raise ValidationError("Field '%s' must be a string" % field)
    value = value.strip()
    if len(value) < minimum:
        raise ValidationError("Field '%s' must be at least %d characters" % (field, minimum))
    if len(value) > maximum:
        raise ValidationError("Field '%s' must be at most %d characters" % (field, maximum))
    if not SAFE_TEXT_RE.match(value):
        raise ValidationError("Field '%s' contains control characters" % field)
    if pattern and not pattern.match(value):
        raise ValidationError("Field '%s' has an invalid format" % field)
    return value.lower() if lower else value


def optional_str(data, field, maximum, default="", pattern=None):
    if field not in data or data.get(field) is None:
        return default
    return require_str(data, field, maximum, minimum=0, pattern=pattern)


def require_int(data, field, minimum, maximum):
    value = data.get(field)
    if not _is_int(value):
        raise ValidationError("Field '%s' must be an integer" % field)
    if value < minimum or value > maximum:
        raise ValidationError("Field '%s' must be between %d and %d" % (field, minimum, maximum))
    return value


def optional_int(data, field, minimum, maximum, default):
    if field not in data or data.get(field) is None:
        return default
    return require_int(data, field, minimum, maximum)


def optional_bool(data, field, default):
    if field not in data or data.get(field) is None:
        return default
    value = data.get(field)
    if not isinstance(value, bool):
        raise ValidationError("Field '%s' must be true or false" % field)
    return value


def reject_unknown(data, allowed, where="body"):
    unknown = sorted(set(data.keys()) - set(allowed))
    if unknown:
        raise ValidationError("Unknown %s field(s): %s" % (where, ", ".join(unknown[:5])))


def path_param(event, name, pattern=ID_RE):
    params = event.get("pathParameters") or {}
    value = params.get(name)
    if not isinstance(value, str) or not value:
        raise ValidationError("Path parameter '%s' is required" % name)
    if not pattern.match(value):
        raise ValidationError("Path parameter '%s' has an invalid format" % name)
    return value


def query_int(event, name, minimum, maximum, default):
    params = event.get("queryStringParameters") or {}
    raw = params.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValidationError("Query parameter '%s' must be an integer" % name)
    if value < minimum or value > maximum:
        raise ValidationError("Query parameter '%s' must be between %d and %d" % (name, minimum, maximum))
    return value


# --- per-endpoint schemas --------------------------------------------------


def validate_register(data):
    reject_unknown(data, {"email", "password", "fullName", "role", "adminCode"})
    email = require_str(data, "email", MAX_EMAIL, minimum=5, pattern=EMAIL_RE, lower=True)
    password = data.get("password")
    if not isinstance(password, str):
        raise ValidationError("Field 'password' must be a string")
    if len(password) < MIN_PASSWORD:
        raise ValidationError("Password must be at least %d characters" % MIN_PASSWORD)
    if len(password) > MAX_PASSWORD:
        raise ValidationError("Password must be at most %d characters" % MAX_PASSWORD)
    classes = sum(
        bool(re.search(p, password)) for p in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]")
    )
    if classes < 3:
        raise ValidationError(
            "Password must mix at least three of: lowercase, uppercase, digit, symbol"
        )
    full_name = require_str(data, "fullName", MAX_NAME, minimum=2)
    role = optional_str(data, "role", 16, default="student")
    if role not in ("student", "admin"):
        raise ValidationError("Field 'role' must be 'student' or 'admin'")
    admin_code = optional_str(data, "adminCode", 200)
    return {"email": email, "password": password, "fullName": full_name, "role": role,
            "adminCode": admin_code}


def validate_login(data):
    reject_unknown(data, {"email", "password"})
    email = require_str(data, "email", MAX_EMAIL, minimum=5, pattern=EMAIL_RE, lower=True)
    password = data.get("password")
    if not isinstance(password, str) or not password or len(password) > MAX_PASSWORD:
        raise ValidationError("Field 'password' is required")
    return {"email": email, "password": password}


def validate_create_exam(data):
    reject_unknown(
        data,
        {
            "title",
            "description",
            "durationMinutes",
            "passScore",
            "shuffleQuestions",
            "shuffleOptions",
            "status",
            "maxAttempts",
        },
    )
    status = optional_str(data, "status", 16, default="draft")
    if status not in ("draft", "published", "closed"):
        raise ValidationError("Field 'status' must be draft, published or closed")
    return {
        "title": require_str(data, "title", MAX_TITLE, minimum=3),
        "description": optional_str(data, "description", MAX_DESCRIPTION),
        "durationMinutes": require_int(data, "durationMinutes", 1, 480),
        "passScore": optional_int(data, "passScore", 0, 100, 50),
        "shuffleQuestions": optional_bool(data, "shuffleQuestions", True),
        "shuffleOptions": optional_bool(data, "shuffleOptions", True),
        "maxAttempts": optional_int(data, "maxAttempts", 1, 10, 1),
        "status": status,
    }


def validate_questions(data):
    reject_unknown(data, {"questions"})
    items = data.get("questions")
    if not isinstance(items, list) or not items:
        raise ValidationError("Field 'questions' must be a non-empty array")
    if len(items) > MAX_QUESTIONS_PER_REQUEST:
        raise ValidationError("At most %d questions per request" % MAX_QUESTIONS_PER_REQUEST)

    cleaned = []
    for position, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValidationError("questions[%d] must be an object" % position)
        reject_unknown(item, {"text", "options", "answerIndex", "points", "explanation"},
                       where="questions[%d]" % position)
        text = require_str(item, "text", MAX_QUESTION_TEXT, minimum=3)
        options = item.get("options")
        if not isinstance(options, list):
            raise ValidationError("questions[%d].options must be an array" % position)
        if not MIN_OPTIONS <= len(options) <= MAX_OPTIONS:
            raise ValidationError(
                "questions[%d].options must hold %d..%d entries" % (position, MIN_OPTIONS, MAX_OPTIONS)
            )
        clean_options = []
        for index, option in enumerate(options):
            if not isinstance(option, str) or not option.strip():
                raise ValidationError("questions[%d].options[%d] must be a non-empty string" % (position, index))
            if len(option) > MAX_OPTION_TEXT:
                raise ValidationError("questions[%d].options[%d] is too long" % (position, index))
            if not SAFE_TEXT_RE.match(option):
                raise ValidationError("questions[%d].options[%d] contains control characters" % (position, index))
            clean_options.append(option.strip())
        if len(set(clean_options)) != len(clean_options):
            raise ValidationError("questions[%d].options must be distinct" % position)
        answer_index = item.get("answerIndex")
        if not _is_int(answer_index) or not 0 <= answer_index < len(clean_options):
            raise ValidationError(
                "questions[%d].answerIndex must be an integer in 0..%d" % (position, len(clean_options) - 1)
            )
        cleaned.append(
            {
                "text": text,
                "options": clean_options,
                "answerIndex": answer_index,
                "points": optional_int(item, "points", 1, 100, 1),
                "explanation": optional_str(item, "explanation", MAX_DESCRIPTION),
            }
        )
    return cleaned


def validate_submit(data):
    """Answers arrive as {questionId: displayedOptionPosition}."""
    reject_unknown(data, {"answers", "submissionId", "clientSubmittedAt"})
    answers = data.get("answers")
    if not isinstance(answers, dict):
        raise ValidationError("Field 'answers' must be an object keyed by questionId")
    if len(answers) > MAX_ANSWERS:
        raise ValidationError("At most %d answers per submission" % MAX_ANSWERS)
    cleaned = {}
    for question_id, position in answers.items():
        if not isinstance(question_id, str) or not ID_RE.match(question_id):
            raise ValidationError("Answer key %r is not a valid questionId" % (question_id,))
        if position is None:
            continue  # an unanswered question is allowed and scores zero
        if not _is_int(position) or not 0 <= position < MAX_OPTIONS:
            raise ValidationError(
                "Answer for %s must be an integer option position in 0..%d" % (question_id, MAX_OPTIONS - 1)
            )
        cleaned[question_id] = position
    return cleaned
