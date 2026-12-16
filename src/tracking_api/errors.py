"""
Milestone: M10 - Request IDs, Logging and Docker Containerization
Author: Ashish Srivastava
Date: 2026-12-16

Defines domain exceptions and centralized FastAPI error handlers linked with
`middleware.py` `ContextVar` correlation IDs.

Routing all domain, validation, and HTTP errors through one handler suite gives
API consumers a predictable error JSON schema and lets operators trace any error
response directly back to server logs via `X-Request-ID`.

This is a separate file so that the rest of the code can simply `raise OrderNotFound`
and not think about HTTP. The translation from "Python error" to "HTTP status code
and JSON body" happens only here. `main.py` calls `register_exception_handlers(app)`
once at startup. Every error body looks like {"error": {"code", "message", "request_id"}}.
"""

import logging
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

# Logger writes full error context + tracebacks to standard output for container observability.
# (Docker collects what a program prints to stdout, so `docker logs` shows these lines.)
logger = logging.getLogger(__name__)


class OrderNotFound(Exception):
    """Domain exception raised when an order or AWB cannot be found.

    - Holds `order_id` and creates a standardized missing-order message.

    - Keeps repository/service code independent from HTTP status codes.

    Raised by `repository.py`. Turned into HTTP 404 by `order_not_found_handler`.
    """

    def __init__(self, order_id: str) -> None:
        """Remember the missing id and build the message "Order <id> not found"."""
        self.order_id = order_id
        super().__init__(f"Order {order_id} not found")


class InvalidOrderState(Exception):
    """Domain exception raised when an operation breaks order lifecycle invariants.

    - Signals business conflict rules (like cancelling an already shipped order).

    - Maps domain conflicts consistently to HTTP `409 Conflict` in one place.

    Raised by `repository.py`. Turned into HTTP 409 by `invalid_order_state_handler`.
    """

    def __init__(self, message: str) -> None:
        """Store the human-readable reason as the exception message."""
        super().__init__(message)


class CourierUpstreamError(Exception):
    """Domain exception raised when an upstream courier call fails (`502 Bad Gateway`)."""

    def __init__(self, message: str) -> None:
        """Store the upstream failure reason for uniform error formatting."""
        super().__init__(message)


def get_request_id(request: Request) -> str:
    """Resolve active `request_id` from `request.state` or `ContextVar`, else generate.

    A request id is a short label for one HTTP request, so logs and error responses
    can be matched. This tries three places in order: `request.state` (set by the
    middleware), the middleware `ContextVar`, and finally a new random id.
    Called by `create_error_response` and `unexpected_error_handler`.
    """
    # 1) The middleware normally stores the id on request.state.
    state_request_id = getattr(request.state, "request_id", None)
    if isinstance(state_request_id, str) and state_request_id:
        return state_request_id

    # 2) Ask the ContextVar. The import is inside the function (not at the top of the
    # file) to avoid a circular import problem between the two modules.
    try:
        from tracking_api.middleware import get_request_id as get_context_request_id

        context_request_id = get_context_request_id()
    except ImportError:
        context_request_id = "-"

    if context_request_id and context_request_id != "-":
        return context_request_id

    # 3) Nothing found, so make a new id and remember it for this request.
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
    """Construct a consistent JSON error response carrying `X-Request-ID`.

    Every handler below uses this, so all errors have the same shape.
    `status_code` is the HTTP code (404, 409, 422...). `code` is a short machine
    word like ORDER_NOT_FOUND. `message` is for humans. `details` is an optional
    list of field problems. `extra_headers` are added to the response headers.
    """
    request_id = get_request_id(request)
    error: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": request_id,
    }
    if details is not None:
        error["details"] = details

    # Copy the extra headers and add X-Request-ID only if it is not already there.
    headers = dict(extra_headers or {})
    headers.setdefault("X-Request-ID", request_id)
    return JSONResponse(
        status_code=status_code,
        content={"error": error},
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all domain, validation, HTTP, and catch-all exception handlers.

    Called once by `main.py` after the app is created. The functions inside are
    nested on purpose: the `@app.exception_handler(SomeError)` decorator registers
    each one on this `app`. FastAPI calls a handler whenever that error type is
    raised while handling a request. Handlers are `async def` because FastAPI
    runs them on the event loop.
    """

    @app.exception_handler(OrderNotFound)
    async def order_not_found_handler(
        request: Request,
        exc: OrderNotFound,
    ) -> JSONResponse:
        """Async handler returning HTTP `404` when `OrderNotFound` is raised.

        `request` is the failing request and `exc` is the error that was raised.
        """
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
        """Async handler returning HTTP `409 Conflict` for invalid state transitions.

        Example: cancelling an order whose parcel is already in transit.
        """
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
        """Async handler returning HTTP `502 Bad Gateway` when a courier partner fails."""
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
        """Async handler formatting request validation failures into HTTP `422`.

        FastAPI raises `RequestValidationError` when the body, query or path does not
        match the Pydantic models in `models.py` (for example a bad phone number).
        """
        # One entry per problem: the field path (like "address.pincode") and the issue.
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
        """Async handler formatting raw-body Pydantic `ValidationError` into HTTP `422`.

        This covers the webhook route, where `webhooks.py` parses the raw body by hand
        with `WebhookEvent.model_validate_json`, so FastAPI did not do the validation.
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
        """Async handler converting framework `HTTPException` errors into JSON.

        This catches errors raised with `HTTPException`, like the 401 from
        `deps.py verify_api_key` and `webhooks.py`, and also built-in 404/405 errors.
        """
        # Friendly error code names for the common HTTP status codes.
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
        """Async fallback handler logging full exception traceback via `logging` safely.

        The last safety net for bugs we did not expect. The client only sees a
        generic 500 message (no secrets or stack trace), while the full traceback
        goes to the log together with the request id.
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
