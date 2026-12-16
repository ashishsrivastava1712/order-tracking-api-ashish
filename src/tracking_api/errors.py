"""
Milestone: M10 - Request IDs, Logging and Docker Containerization
Author: Ashish Srivastava
Date: 2026-12-16

Defines domain exceptions and centralized FastAPI error handlers that format
consistent JSON error envelopes with `X-Request-ID` correlation. Keeps HTTP
status mapping out of `repository.py` and `services.py`.
"""

import logging
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger(__name__)


# --------------------------------------------------
# 1. DOMAIN EXCEPTIONS
# --------------------------------------------------


class OrderNotFound(Exception):
    """Raised when an order or AWB lookup finds no matching record.

    Raised by `repository.py` and translated to HTTP `404` by
    `order_not_found_handler`.
    """

    def __init__(self, order_id: str) -> None:
        """Store `order_id` and build a standardized not-found message."""
        self.order_id = order_id
        super().__init__(f"Order {order_id} not found")


class InvalidOrderState(Exception):
    """Raised when an operation violates order lifecycle invariants.

    Raised by `repository.py` (e.g. cancelling an in-transit order) and mapped
    to HTTP `409 Conflict` by `invalid_order_state_handler`.
    """

    def __init__(self, message: str) -> None:
        """Store the conflict reason for uniform error formatting."""
        super().__init__(message)


class CourierUpstreamError(Exception):
    """Raised when an upstream courier partner call fails or times out.

    Raised by `couriers.py CourierGateway.book_shipment` and mapped to HTTP
    `502 Bad Gateway` by `courier_upstream_error_handler`.
    """

    def __init__(self, message: str) -> None:
        """Store the upstream failure reason for uniform error formatting."""
        super().__init__(message)


# --------------------------------------------------
# 2. ERROR ENVELOPE HELPERS
# --------------------------------------------------


def get_request_id(request: Request) -> str:
    """Resolve `request_id` from `request.state` or middleware `ContextVar`, else generate.

    Called by `create_error_response` and `unexpected_error_handler` so every
    error JSON body and `X-Request-ID` header matches server logs.
    """
    state_request_id = getattr(request.state, "request_id", None)
    if isinstance(state_request_id, str) and state_request_id:
        return state_request_id

    # Lazy import avoids a circular dependency between errors.py and middleware.py
    try:
        from tracking_api.middleware import get_request_id as get_context_request_id

        context_request_id = get_context_request_id()
    except ImportError:
        context_request_id = "-"

    if context_request_id and context_request_id != "-":
        return context_request_id

    generated = f"req-{uuid4().hex[:12]}"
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
    """Build a uniform `{"error": ...}` JSON response carrying `X-Request-ID`.

    Called by all exception handlers registered in `register_exception_handlers`
    to guarantee a single predictable error contract across the API.
    """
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


# --------------------------------------------------
# 3. EXCEPTION HANDLER REGISTRATION
# --------------------------------------------------


def register_exception_handlers(app: FastAPI) -> None:
    """Attach domain, validation, HTTP, and catch-all exception handlers to `app`.

    Called once at startup by `main.py` before adding `RequestContextMiddleware`.
    """

    @app.exception_handler(OrderNotFound)
    async def order_not_found_handler(
        request: Request,
        exc: OrderNotFound,
    ) -> JSONResponse:
        """Map `OrderNotFound` from `repository.py` to HTTP `404`."""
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
        """Map `InvalidOrderState` from `repository.py` to HTTP `409 Conflict`."""
        return create_error_response(
            request=request,
            status_code=409,
            code="INVALID_ORDER_STATE",
            message=str(exc),
        )

    @app.exception_handler(CourierUpstreamError)
    async def courier_upstream_error_handler(
        request: Request,
        exc: CourierUpstreamError,
    ) -> JSONResponse:
        """Map `CourierUpstreamError` from `couriers.py` to HTTP `502 Bad Gateway`."""
        return create_error_response(
            request=request,
            status_code=502,
            code="COURIER_UPSTREAM_ERROR",
            message=str(exc),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        """Format FastAPI `RequestValidationError` details into HTTP `422`.

        Extracts dotted field paths and messages for schemas in `models.py`.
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

    @app.exception_handler(ValidationError)
    async def pydantic_validation_error_handler(
        request: Request,
        exc: ValidationError,
    ) -> JSONResponse:
        """Format manual `WebhookEvent.model_validate_json` errors into HTTP `422`.

        Handles raw-body validation failures raised in `webhooks.py` after HMAC
        signature verification succeeds.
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
        """Convert framework `HTTPException` errors (e.g. 401/404) into JSON.

        Catches `401` errors raised by `deps.py verify_api_key` and `webhooks.py`
        alongside built-in Starlette routing errors.
        """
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
        """Log full traceback server-side and return a safe generic `500` envelope.

        Prevents internal stack traces or secrets from leaking to API callers
        while keeping the `request_id` in stdout logs for troubleshooting.
        """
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
