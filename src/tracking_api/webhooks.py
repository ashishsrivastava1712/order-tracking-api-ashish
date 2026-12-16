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

In short: a courier sends us a POST with a signature header. We first prove the
message is really from the courier (HMAC), then reply quickly, and do the real work
later in the background. `main.py` has the endpoint and uses the functions below.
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
# `logging` is Python's standard way to write log lines (with levels such as
# INFO and WARNING). `__name__` makes the log line show which module wrote it.
logger = logging.getLogger(__name__)

# Every valid signature starts with this text, followed by the hex digest.
SIGNATURE_PREFIX = "sha256="


def _compute_signature(secret: str, body: bytes) -> str:
    """Compute the expected `sha256=<hex>` HMAC-SHA256 digest from raw bytes.

    HMAC mixes a secret key with the message and gives a fixed-size fingerprint.
    Only someone who knows the secret can make the same fingerprint. Called by
    `verify_webhook_signature` below. The leading underscore means "internal helper".
    """
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"{SIGNATURE_PREFIX}{digest}"


def verify_webhook_signature(body: bytes, signature_header: str | None) -> None:
    """Authenticate `X-Signature` against raw request bytes using `hmac.compare_digest`.

    Signature hashing must use exact raw request bytes (re-serializing parsed JSON
    can alter spacing/key order) and constant-time comparison:
    - Cryptographic signatures must run on exact raw bytes because parsing and
      re-dumping JSON changes spacing/key ordering and invalidates valid hashes.
    - `hmac.compare_digest` compares every character in constant time so attackers
      cannot infer secret hash bytes by measuring microsecond timing differences.

    `body` is the raw request body and `signature_header` is the value of the
    `X-Signature` header. Returns nothing when the signature is good. Otherwise it
    raises HTTP 401. Called by `read_verified_webhook_event` below.
    """
    secret = settings.WEBHOOK_SECRET
    # Reject if there is no secret configured, no header, or the header has a wrong format.
    if (
        not secret
        or not signature_header
        or not signature_header.startswith(SIGNATURE_PREFIX)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing webhook signature.",
        )

    # Make our own signature of the body and compare it with the one that was sent.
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

    Called by the webhook endpoint in `main.py`. `request` is the incoming FastAPI
    request. `signature_header` can be given directly; if it is None we read the
    `X-Signature` header ourselves. Returns the parsed event and the raw body.
    """
    # The "raw body" is the exact bytes the courier sent, before any JSON parsing.
    body = await request.body()
    header_value = (
        signature_header
        if signature_header is not None
        else request.headers.get("X-Signature")
    )
    # First check the signature (raises 401 if bad); only then parse the JSON.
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

    This is the function handed to FastAPI `BackgroundTasks` by `main.py`. A
    background task runs after the HTTP response was already sent, so it cannot
    send an error to the courier. That is why every error is only logged here.
    It calls `repository.update_order_from_webhook()`.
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
        # The courier talked about a parcel we do not know. Log and move on.
        logger.warning(
            "Webhook event for unknown order ignored event_id=%s awb=%s status=%s",
            event.event_id,
            event.awb,
            event.status,
        )
    except InvalidOrderState:
        # The change is not allowed (for example cancel after shipping).
        logger.warning(
            "Webhook event rejected by domain rules event_id=%s awb=%s status=%s",
            event.event_id,
            event.awb,
            event.status,
        )
    except Exception:
        # Safety net for any other bug. `logger.exception` also logs the traceback.
        logger.exception(
            "Webhook event processing failed event_id=%s awb=%s",
            event.event_id,
            event.awb,
        )
