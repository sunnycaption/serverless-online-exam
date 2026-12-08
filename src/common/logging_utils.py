"""Structured JSON logging.

CloudWatch Logs Insights can query JSON fields directly, which is what makes
the load-test analysis in docs/load-test-plan.md possible. Secrets, passwords
and raw tokens are never logged.
"""
import json
import logging
import os
import sys
import time

_REDACT = ("password", "passwordhash", "token", "authorization", "secret", "jwt")


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "level": record.levelname,
            "msg": record.getMessage(),
            "logger": record.name,
            "ts": int(record.created * 1000),
        }
        for key, value in getattr(record, "extra_fields", {}).items():
            payload[key] = value
        if record.exc_info:
            payload["error"] = self.formatException(record.exc_info)[-2000:]
        return json.dumps(payload, default=str, ensure_ascii=False)


def get_logger(name):
    logger = logging.getLogger(name)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(os.environ.get("LOG_LEVEL", "INFO").upper())
    return logger


def redact(data):
    """Shallow-copy a dict with sensitive values replaced."""
    if not isinstance(data, dict):
        return data
    out = {}
    for key, value in data.items():
        if isinstance(key, str) and any(token in key.lower() for token in _REDACT):
            out[key] = "***"
        elif isinstance(value, dict):
            out[key] = redact(value)
        else:
            out[key] = value
    return out


def log_event(logger, message, **fields):
    logger.info(message, extra={"extra_fields": fields})


def timer():
    start = time.perf_counter()
    return lambda: round((time.perf_counter() - start) * 1000, 2)
