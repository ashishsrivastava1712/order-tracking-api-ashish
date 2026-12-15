"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

Registers global FastAPI exception handlers across domain exceptions, request
validation, manual Pydantic `ValidationError`, and internal errors.

Handling raw-body `ValidationError` explicitly here ensures webhook payload
errors format identically to regular `RequestValidationError` responses (`details`
list with `field` and `issue`), while Python `logging` captures server tracebacks
without exposing internal details to clients.
"""

import logging
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

# Module-level logger recording unexpected exceptions with tracebacks instead of `print()`.
logger = logging.getLogger(__name__)


class OrderNotFound(Exception):
    """Domain exception raised when an order or AWB identifier does not exist.

    - Captures the missing identifier and formats a user-friendly error string.


    - Decouples repository/service layers from HTTP framework specifics.
    """

    def __init__(self, order_id: str) -> None:
        self.order_id = order_id
        super().__init__(f"Order {order_id} not found")


class InvalidOrderState(Exception):
    """Domain exception raised when a state transition breaks business invariants.

    - Carries domain conflict messages (e.g., cancelling an order in transit).


    - Allows centralized mapping to HTTP `409 Conflict` from anywhere in services.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


def get_request_id(request: Request) -> str:
    """Resolve `request_id` from `request.state` or generate a fresh fallback ID."""
    request_id = getattr(request.state, "request_id", None)
    if isinstance(request_id, str) and request_id:
        return request_id

    generated = f"req-{uuid4().hex[:8]}"
    request.state.request_id = generated
    return generated


def create_error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: list[dict[str, str]] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Build a uniform `{error: {code, message, request_id}}` JSON envelope."""
    request_id = get_request_id(request)
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": request_id,
    }
    if details is not None:
        error["details"] = details

    headers = dict(extra_headers or {})
    headers.setdefault("X-Request-ID", request_id)
    return JSONResponse(
        status_code=status_code,
        content={"error": error},
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach global FastAPI exception handlers across domain and framework errors."""

    @app.exception_handler(OrderNotFound)
    async def order_not_found_handler(
        request: Request,
        exc: OrderNotFound,
    ) -> JSONResponse:
        """Async handler translating `OrderNotFound` into HTTP `404` JSON."""
        return create_error_response(
            request=request,
            status_code=404,
            code="ORDER_NOT_FOUND",
            message=str(exc),
        )

    @app.exception_handler(InvalidOrderState)
    async def invalid_order_state_handler(
        request: Request,
        exc: InvalidOrderState,
    ) -> JSONResponse:
        """Async handler translating `InvalidOrderState` into HTTP `409 Conflict`."""
        return create_error_response(
            request=request,
            status_code=409,
            code="INVALID_ORDER_STATE",
            message=str(exc),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        """Async handler formatting request body/query validation errors into HTTP `422`."""
        details = [
            {
                "field": ".".join(str(part) for part in err["loc"]),
                "issue": err["msg"],
            }
            for err in exc.errors()
        ]
        return create_error_response(
            request=request,
            status_code=422,
            code="VALIDATION_ERROR",
            message="Request validation failed",
            details=details,
        )

    @app.exception_handler(ValidationError)
    async def pydantic_validation_error_handler(
        request: Request,
        exc: ValidationError,
    ) -> JSONResponse:
        """Async handler formatting manual `model_validate_json` errors into HTTP `422`.

        Needed because webhook handlers read raw bytes first to verify HMAC
        signatures before validating JSON against `WebhookEvent` (`models.py`).
        """
        details = [
            {
                "field": ".".join(str(part) for part in err["loc"]),
                "issue": err["msg"],
            }
            for err in exc.errors()
        ]
        return create_error_response(
            request=request,
            status_code=422,
            code="VALIDATION_ERROR",
            message="Request validation failed",
            details=details,
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        """Async handler normalizing `HTTPException` responses into unified JSON."""
        code_map = {
            401: "AUTHENTICATION_ERROR",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            409: "CONFLICT",
            422: "VALIDATION_ERROR",
        }
        return create_error_response(
            request=request,
            status_code=exc.status_code,
            code=code_map.get(exc.status_code, "HTTP_ERROR"),
            message=str(exc.detail),
            extra_headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(Exception)
    async def unexpected_error_handler(
        request: Request,
        exc: Exception,
    ) -> JSONResponse:
        """Async fallback handler recording traceback via `logging` and hiding internals."""
        logger.exception(
            "Unexpected server error request_id=%s",
            get_request_id(request),
        )
        return create_error_response(
            request=request,
            status_code=500,
            code="INTERNAL",
            message="Internal server error",
        )
