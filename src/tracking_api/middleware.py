"""
Milestone: M10 - Request IDs, Logging and Docker Containerization
Author: Ashish Srivastava
Date: 2026-12-16

Pure ASGI middleware that propagates or generates `X-Request-ID`, logs one line
per request, and attaches `X-Request-ID` and `X-Process-Time-ms` response headers.
Uses `ContextVar` so concurrent async requests never cross-contaminate IDs.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from contextvars import ContextVar, Token
from typing import Any

from starlette.requests import Request

# --------------------------------------------------
# 1. REQUEST CONTEXT & LOGGING
# --------------------------------------------------

REQUEST_ID_HEADER = "X-Request-ID"
PROCESS_TIME_HEADER = "X-Process-Time-ms"

# Coroutine-safe storage keeping each request's ID isolated across async tasks
request_id_ctx_var: ContextVar[str] = ContextVar("request_id", default="-")


def get_request_id() -> str:
    """Return the active `request_id` from `ContextVar`.

    Called by `errors.py get_request_id` as a fallback when formatting error
    responses so server logs and client error envelopes share the same ID.
    """
    return request_id_ctx_var.get()


def configure_request_logging() -> logging.Logger:
    """Configure `tracking_api.request` logger writing clean lines to stdout.

    Called by `RequestContextMiddleware.__init__` when no custom logger is passed;
    disables propagation so Uvicorn does not emit duplicate access log lines.
    """
    logger = logging.getLogger("tracking_api.request")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter(
                fmt="%(asctime)s %(levelname)s %(message)s",
                datefmt="%Y-%m-%d %H:%M:%S",
            )
        )
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


# --------------------------------------------------
# 2. ASGI MIDDLEWARE
# --------------------------------------------------


class RequestContextMiddleware:
    """Pure ASGI middleware attaching `X-Request-ID`, timing headers, and access logs.

    Registered outermost in `main.py` so even unhandled errors and 4xx/5xx
    responses from exception handlers inherit correlation and timing headers.
    """

    def __init__(
        self,
        app: Callable[..., Awaitable[None]],
        logger: logging.Logger | None = None,
    ) -> None:
        """Store wrapped ASGI `app` and structured request `logger`."""
        self.app = app
        self.logger = logger or configure_request_logging()

    async def __call__(
        self,
        scope: MutableMapping[str, Any],
        receive: Callable[[], Awaitable[MutableMapping[str, Any]]],
        send: Callable[[MutableMapping[str, Any]], Awaitable[None]],
    ) -> None:
        """Assign request ID, time the request, inject response headers, and log outcome.

        Passes non-HTTP scopes (such as `lifespan`) straight through without
        mutating headers or emitting request logs.
        """
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive=receive)
        incoming_id = (request.headers.get(REQUEST_ID_HEADER) or "").strip()
        request_id = incoming_id or f"req-{uuid.uuid4().hex[:12]}"

        token: Token[str] = request_id_ctx_var.set(request_id)
        scope.setdefault("state", {})
        scope["state"]["request_id"] = request_id

        start_time = time.perf_counter()
        status_code = 500

        async def send_wrapper(message: MutableMapping[str, Any]) -> None:
            """Inject `X-Request-ID` and `X-Process-Time-ms` on response start."""
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
                headers = list(message.get("headers", []))
                if not any(
                    k.lower() == REQUEST_ID_HEADER.lower().encode() for k, _ in headers
                ):
                    headers.append(
                        (REQUEST_ID_HEADER.lower().encode(), request_id.encode())
                    )
                duration_ms = int((time.perf_counter() - start_time) * 1000)
                headers.append(
                    (PROCESS_TIME_HEADER.lower().encode(), str(duration_ms).encode())
                )
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = int((time.perf_counter() - start_time) * 1000)
            self.logger.info(
                "%s %s %s %s %dms",
                request_id,
                request.method,
                request.url.path,
                status_code,
                duration_ms,
            )
            # Reset ContextVar in finally so reused worker tasks never leak an old request_id
            request_id_ctx_var.reset(token)
