"""Typed API errors. Each one maps to an HTTP status and a stable machine code."""


class ApiError(Exception):
    status = 400
    code = "BAD_REQUEST"

    def __init__(self, message, code=None, status=None, details=None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status:
            self.status = status
        self.details = details or {}


class ValidationError(ApiError):
    status = 400
    code = "VALIDATION_ERROR"


class Unauthorized(ApiError):
    status = 401
    code = "UNAUTHORIZED"


class Forbidden(ApiError):
    status = 403
    code = "FORBIDDEN"


class NotFound(ApiError):
    status = 404
    code = "NOT_FOUND"


class Conflict(ApiError):
    status = 409
    code = "CONFLICT"


class PayloadTooLarge(ApiError):
    status = 413
    code = "PAYLOAD_TOO_LARGE"


class TooManyRequests(ApiError):
    status = 429
    code = "TOO_MANY_REQUESTS"


class InternalError(ApiError):
    status = 500
    code = "INTERNAL_ERROR"
