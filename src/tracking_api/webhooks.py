"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

Authenticates signed courier webhooks via raw-body HMAC-SHA256 verification and
applies order status transitions asynchronously via FastAPI `BackgroundTasks`.
Isolates signature checks and background error logging from `main.py`.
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

logger = logging.getLogger(__name__)

SIGNATURE_PREFIX = "sha256="


# --------------------------------------------------
# 1. HMAC SIGNATURE VERIFICATION
# --------------------------------------------------


def _compute_signature(secret: str, body: bytes) -> str:
    """Compute the expected `sha256=<hex>` HMAC-SHA256 digest from raw bytes.

    Called by `verify_webhook_signature` using `settings.WEBHOOK_SECRET`.
    """
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"{SIGNATURE_PREFIX}{digest}"


def verify_webhook_signature(body: bytes, signature_header: str | None) -> None:
    """Verify `X-Signature` against raw request bytes using constant-time comparison.

    Called by `read_verified_webhook_event`; raises HTTP `401` when the secret,
    header prefix, or HMAC digest is invalid.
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

    # Constant-time comparison avoids timing side-channel leaks on HMAC bytes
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
    """Read raw body bytes, verify `X-Signature`, and validate `WebhookEvent`.

    Called by `main.py receive_courier_webhook`; validates HMAC on exact raw
    bytes before Pydantic JSON parsing so invalid signatures return `401` not `422`.
    """
    body = await request.body()
    header_value = (
        signature_header
        if signature_header is not None
        else request.headers.get("X-Signature")
    )
    # Verify raw-byte HMAC before JSON parsing -> 401 before 422
    verify_webhook_signature(body, header_value)

    payload = WebhookEvent.model_validate_json(body)
    return payload, body


# --------------------------------------------------
# 2. BACKGROUND EVENT PROCESSING
# --------------------------------------------------


def process_webhook_event(
    event: WebhookEvent,
    repository: InMemoryOrderRepository,
) -> None:
    """Apply a verified `WebhookEvent` status update, logging errors without raising.

    Scheduled via FastAPI `BackgroundTasks` by `main.py receive_courier_webhook`
    and delegates persistence to `repository.update_order_from_webhook()`.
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
        # BackgroundTasks runs after 202 Accepted is sent, so log traceback instead of raising
        logger.exception(
            "Webhook event processing failed event_id=%s awb=%s",
            event.event_id,
            event.awb,
        )
