"""Minimal router plus the single place where exceptions become HTTP responses."""
from common import config
from common.errors import ApiError, NotFound
from common.logging_utils import get_logger, timer

logger = get_logger(__name__)


class Router:
    def __init__(self):
        self._routes = {}

    def add(self, method, resource, handler):
        self._routes[(method.upper(), resource)] = handler
        return self

    def dispatch(self, event, context):
        method = (event.get("httpMethod") or "").upper()
        resource = event.get("resource") or event.get("path") or ""
        request_id = getattr(context, "aws_request_id", None)
        elapsed = timer()

        handler = self._routes.get((method, resource))
        try:
            if method == "OPTIONS":
                return {"statusCode": 204, "headers": {"Cache-Control": "no-store"}, "body": ""}
            if handler is None:
                raise NotFound("No route for %s %s" % (method, resource), code="ROUTE_NOT_FOUND")
            response = handler(event, context)
        except ApiError as exc:
            from common.responses import error_response

            logger.warning(
                "request failed",
                extra={
                    "extra_fields": {
                        "route": "%s %s" % (method, resource),
                        "status": exc.status,
                        "code": exc.code,
                        "detail": exc.message,
                        "requestId": request_id,
                        "ms": elapsed(),
                    }
                },
            )
            return error_response(exc, request_id)
        except Exception:
            from common.responses import error_response

            logger.exception(
                "unhandled error",
                extra={
                    "extra_fields": {
                        "route": "%s %s" % (method, resource),
                        "requestId": request_id,
                        "ms": elapsed(),
                        "stage": config.stage(),
                    }
                },
            )
            return error_response(Exception("internal"), request_id)

        logger.info(
            "request ok",
            extra={
                "extra_fields": {
                    "route": "%s %s" % (method, resource),
                    "status": response.get("statusCode"),
                    "requestId": request_id,
                    "ms": elapsed(),
                }
            },
        )
        return response
