"""API Gateway proxy-integration responses."""
import decimal
import json

from common.errors import ApiError

SECURITY_HEADERS = {
    "Content-Type": "application/json",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
}


class _Encoder(json.JSONEncoder):
    """DynamoDB hands back Decimal; JSON does not know what to do with it."""

    def default(self, obj):
        if isinstance(obj, decimal.Decimal):
            as_int = int(obj)
            return as_int if obj == as_int else float(obj)
        if isinstance(obj, set):
            return sorted(obj)
        return super().default(obj)


def json_response(status, payload, extra_headers=None):
    headers = dict(SECURITY_HEADERS)
    if extra_headers:
        headers.update(extra_headers)
    return {
        "statusCode": status,
        "headers": headers,
        "body": json.dumps(payload, cls=_Encoder, ensure_ascii=False),
    }


def ok(payload):
    return json_response(200, payload)


def created(payload):
    return json_response(201, payload)


def accepted(payload):
    return json_response(202, payload)


def error_response(exc, request_id=None):
    """Client-safe error body. Internal detail stays in CloudWatch Logs."""
    if isinstance(exc, ApiError):
        body = {"error": {"code": exc.code, "message": exc.message}}
        if exc.details:
            body["error"]["details"] = exc.details
        status = exc.status
    else:
        body = {"error": {"code": "INTERNAL_ERROR", "message": "Internal server error"}}
        status = 500
    if request_id:
        body["requestId"] = request_id
    return json_response(status, body)


def to_plain(value):
    """Recursively convert DynamoDB Decimals into int/float."""
    if isinstance(value, decimal.Decimal):
        as_int = int(value)
        return as_int if value == as_int else float(value)
    if isinstance(value, list):
        return [to_plain(item) for item in value]
    if isinstance(value, dict):
        return {key: to_plain(item) for key, item in value.items()}
    return value
