"""
Milestone: M5 - Domain Exceptions
Author: Ashish Srivastava
Date: 2026-12-13

Defines domain exceptions (`OrderNotFound`, `InvalidOrderState`) and centralized
FastAPI exception handlers for consistent JSON error responses.

Centralizing error handling removes repetitive `try/except` blocks from routes
and ensures every `401`, `404`, `409`, `422`, and `500` error shares a single
`{error: {code, message, request_id}}` contract instead of leaking tracebacks.

`logging.getLogger(__name__)` hooks into Python's standard logging system so
unexpected failures record structured timestamps and `ERROR` tracebacks to logs
rather than relying on unformatted `print()` statements.
"""

import logging
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


class OrderNotFound(Exception):
    """Domain exception raised when an order or AWB identifier does not exist.

      - Carries the missing `order_id` and produces a clear domain message.


      - Allows `repository.py` and `services.py` to signal missing records without
    importing FastAPI HTTP classes, keeping business logic framework-independent.
    """

    def __init__(self, order_id: str) -> None:
        self.order_id = order_id
        super().__init__(f"Order {order_id} not found")


class InvalidOrderState(Exception):
    """Domain exception raised when an operation breaks order lifecycle rules.

    - Represents business rule conflicts (such as cancelling an `IN_TRANSIT` order).


    - Separates domain conflict errors (`409 Conflict`) cleanly from generic bugs.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)


def get_request_id(request: Request) -> str:
    """Read correlation `request_id` from `request.state` or generate a fallback ID."""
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
    """Build the unified `{error: {code, message, request_id}}` JSON response."""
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
    """Attach global exception handlers on the FastAPI app so all errors look uniform."""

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
        """Async handler normalizing FastAPI Pydantic request errors into HTTP `422`."""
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
        """Async handler converting framework `HTTPException` objects into JSON."""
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
        """Async catch-all handler logging traceback safely via `logging` without leaks."""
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
