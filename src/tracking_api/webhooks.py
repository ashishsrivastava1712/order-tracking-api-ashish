"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

Authenticates signed courier webhooks using raw-body HMAC-SHA256 verification and
applies order status transitions asynchronously via FastAPI `BackgroundTasks`.

Separating signature checking and background exception isolation from `main.py`
prevents unauthenticated JSON from reaching Pydantic deserialization and ensures
background task errors never crash the worker process.

Python `logging` records structured `INFO`, `WARNING`, and `logger.exception`
audit lines because background tasks execute after `202 Accepted` is already sent
and cannot return HTTP error codes; secrets are never included in logs.
"""

from __future__ import annotations

import hashlib
import hmac
import logging

from fastapi import HTTPException, Request, status

from tracking_api.config import settings
from tracking_api.errors import InvalidOrderState, OrderNotFound
from tracking_api.models import WebhookEvent
from tracking_api.repository import InMemoryOrderRepository

# Module-level logger recording background webhook audit trails without secrets.
logger = logging.getLogger(__name__)

SIGNATURE_PREFIX = "sha256="


def _compute_signature(secret: str, body: bytes) -> str:
    """Compute the expected `sha256=<hex>` HMAC-SHA256 digest from raw bytes."""
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"{SIGNATURE_PREFIX}{digest}"


def verify_webhook_signature(body: bytes, signature_header: str | None) -> None:
    """Authenticate `X-Signature` against raw request bytes using `hmac.compare_digest`.

    Signature hashing must use exact raw request bytes (re-serializing parsed JSON can alter spacing/key order) and constant-time comparison:
    - Cryptographic signatures must run on exact raw bytes because parsing and
      re-dumping JSON changes spacing/key ordering and invalidates valid hashes.
    - `hmac.compare_digest` compares every character in constant time so attackers
      cannot infer secret hash bytes by measuring microsecond timing differences.
    """
    secret = settings.WEBHOOK_SECRET
    if (
        not secret
        or not signature_header
        or not signature_header.startswith(SIGNATURE_PREFIX)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing webhook signature.",
        )

    expected = _compute_signature(secret, body)
    if not hmac.compare_digest(signature_header, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing webhook signature.",
        )


async def read_verified_webhook_event(
    request: Request,
    signature_header: str | None = None,
) -> tuple[WebhookEvent, bytes]:
    """Read raw body bytes, verify `X-Signature`, and validate `WebhookEvent` (`models.py`).

    `await request.body()` streams request bytes asynchronously from ASGI without
    blocking the event loop so raw-byte HMAC verification runs before JSON parsing.
    """
    body = await request.body()
    header_value = (
        signature_header
        if signature_header is not None
        else request.headers.get("X-Signature")
    )
    verify_webhook_signature(body, header_value)

    # Validates payload strictly against `WebhookEvent` (`models.py`).
    payload = WebhookEvent.model_validate_json(body)
    return payload, body


def process_webhook_event(
    event: WebhookEvent,
    repository: InMemoryOrderRepository,
) -> None:
    """Apply a verified `WebhookEvent` (`models.py`) status change asynchronously.

    Domain errors (`OrderNotFound`, `InvalidOrderState`) and unexpected crashes
    are caught and written via `logging` so background tasks never destabilize
    the main Uvicorn process.
    """
    try:
        repository.update_order_from_webhook(event.awb, event.status)
        logger.info(
            "Webhook event processed event_id=%s awb=%s status=%s occurred_at=%s",
            event.event_id,
            event.awb,
            event.status,
            event.occurred_at,
        )
    except OrderNotFound:
        logger.warning(
            "Webhook event for unknown order ignored event_id=%s awb=%s status=%s",
            event.event_id,
            event.awb,
            event.status,
        )
    except InvalidOrderState:
        logger.warning(
            "Webhook event rejected by domain rules event_id=%s awb=%s status=%s",
            event.event_id,
            event.awb,
            event.status,
        )
    except Exception:
        logger.exception(
            "Webhook event processing failed event_id=%s awb=%s",
            event.event_id,
            event.awb,
        )
