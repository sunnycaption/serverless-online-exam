"""Lazily created AWS clients.

boto3 is imported inside the accessors, not at module import time, for two
reasons: it keeps cold starts marginally cheaper for functions that do not use
every service, and it lets the pure-logic modules be unit-tested on a machine
with no boto3 and no credentials.
"""
_cache = {}


def _client(service):
    key = "client:" + service
    if key not in _cache:
        import boto3

        _cache[key] = boto3.client(service)
    return _cache[key]


def table(name):
    key = "table:" + name
    if key not in _cache:
        import boto3

        if "ddb_resource" not in _cache:
            _cache["ddb_resource"] = boto3.resource("dynamodb")
        _cache[key] = _cache["ddb_resource"].Table(name)
    return _cache[key]


def sqs():
    return _client("sqs")


def s3():
    return _client("s3")


def sns():
    return _client("sns")


def ssm():
    return _client("ssm")


def cloudwatch():
    return _client("cloudwatch")


def reset():
    """Test helper: drop every cached client."""
    _cache.clear()


def ddb_client():
    """Low-level DynamoDB client, needed for TransactWriteItems."""
    return _client("dynamodb")


def serialize(item):
    """Plain Python -> DynamoDB AttributeValue map, for the low-level client.

    Written out rather than taken from boto3.dynamodb.types so that the module
    carries no import that unit tests cannot satisfy, and so that every line is
    explainable.
    """
    return {key: serialize_value(value) for key, value in item.items()}


def serialize_value(value):
    import decimal

    if value is None:
        return {"NULL": True}
    if isinstance(value, bool):  # must precede int: bool is a subclass of int
        return {"BOOL": value}
    if isinstance(value, (int, decimal.Decimal)):
        return {"N": str(value)}
    if isinstance(value, float):
        return {"N": str(decimal.Decimal(str(value)))}
    if isinstance(value, str):
        return {"S": value}
    if isinstance(value, bytes):
        return {"B": value}
    if isinstance(value, list):
        return {"L": [serialize_value(entry) for entry in value]}
    if isinstance(value, dict):
        return {"M": {key: serialize_value(entry) for key, entry in value.items()}}
    raise TypeError("cannot serialize %r for DynamoDB" % type(value))


def deserialize(item):
    return {key: deserialize_value(value) for key, value in item.items()}


def deserialize_value(value):
    import decimal

    tag, raw = next(iter(value.items()))
    if tag == "S":
        return raw
    if tag == "N":
        number = decimal.Decimal(raw)
        return int(number) if number == number.to_integral_value() else number
    if tag == "BOOL":
        return bool(raw)
    if tag == "NULL":
        return None
    if tag == "B":
        return raw
    if tag == "L":
        return [deserialize_value(entry) for entry in raw]
    if tag == "M":
        return {key: deserialize_value(entry) for key, entry in raw.items()}
    raise TypeError("unknown DynamoDB type tag %r" % tag)


def error_code(exc):
    """Pull the AWS error code out of a botocore ClientError, safely."""
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        return (response.get("Error") or {}).get("Code", "")
    return ""


def is_transaction_conflict(exc):
    """True when a TransactWriteItems failed a ConditionExpression."""
    code = error_code(exc)
    if code in ("ConditionalCheckFailedException", "TransactionConflictException"):
        return True
    if code != "TransactionCanceledException":
        return False
    reasons = ((getattr(exc, "response", {}) or {}).get("CancellationReasons") or [])
    return any((reason or {}).get("Code") == "ConditionalCheckFailed" for reason in reasons)


def is_conditional_check_failed(exc):
    return error_code(exc) == "ConditionalCheckFailedException"


def json_dumps(payload):
    """Compact JSON for queue messages; Decimal-safe."""
    import decimal
    import json

    def default(value):
        if isinstance(value, decimal.Decimal):
            as_int = int(value)
            return as_int if value == as_int else float(value)
        raise TypeError(repr(value))

    return json.dumps(payload, separators=(",", ":"), default=default)


def to_decimal(value):
    """DynamoDB rejects float; convert through str to avoid binary rounding."""
    import decimal

    return decimal.Decimal(str(value))
