"""Identifier and timestamp helpers.

IDs are URL-safe and opaque. Timestamps are ISO-8601 UTC with second precision,
which sorts lexicographically and so can be used directly as a DynamoDB sort key.
"""
import datetime
import uuid


def new_id(prefix=""):
    raw = uuid.uuid4().hex
    return "%s%s" % (prefix, raw) if prefix else raw


def now_iso(offset_seconds=0):
    moment = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=offset_seconds)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def now_epoch():
    return int(datetime.datetime.now(datetime.timezone.utc).timestamp())


def iso_to_epoch(value):
    if not isinstance(value, str) or not value:
        return 0
    try:
        return int(datetime.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp())
    except ValueError:
        return 0


def user_exam_key(user_id, exam_id):
    return "%s#%s" % (user_id, exam_id)


def email_key(email):
    return "EMAIL#%s" % email.lower()
