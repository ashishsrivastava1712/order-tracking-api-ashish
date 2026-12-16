"""
Milestone: M6 - Async Courier Fan-out
Author: Ashish Srivastava
Date: 2026-12-14

Coordinates asynchronous tracking lookups and shipment bookings across partner
couriers using the shared `httpx.AsyncClient`, bounded concurrency, and partial-error
recovery so one slow or failing partner never breaks healthy responses.
"""

import asyncio
from typing import Any

import httpx

from tracking_api.config import settings
from tracking_api.errors import CourierUpstreamError

# --------------------------------------------------
# 1. COURIER CONFIGURATION
# --------------------------------------------------

COURIER_URLS = {
    "swiftkart": "http://localhost:8001",
    "bluepost": "http://localhost:8002",
    "dashline": "http://localhost:8003",
}

MAX_CONCURRENT_REQUESTS = 3


# --------------------------------------------------
# 2. COURIER GATEWAY
# --------------------------------------------------


class CourierGateway:
    """Async HTTP gateway for concurrent courier tracking and shipment booking.

    Instantiated by `main.py` tracking and booking endpoints with the shared
    `httpx.AsyncClient` from `deps.py get_http_client`.
    """

    def __init__(self, client: httpx.AsyncClient) -> None:
        """Initialize the gateway with the shared async client, timeout, and semaphore.

        Reads `COURIER_TIMEOUT_SECONDS` from `settings` (`config.py`) and caps
        in-flight partner requests at `MAX_CONCURRENT_REQUESTS`.
        """
        self.client = client
        self.timeout = settings.COURIER_TIMEOUT_SECONDS
        # Bound concurrent outbound calls without blocking the event loop
        self.semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async def fetch_tracking(
        self,
        courier: str,
        base_url: str,
        order_id: str,
    ) -> dict[str, Any]:
        """Fetch tracking details asynchronously from one courier partner.

        Called concurrently by `get_tracking`; acquires `self.semaphore` and
        raises on timeout or 4xx/5xx so `get_tracking` can record the error.
        """
        async with self.semaphore:
            response = await self.client.get(
                f"{base_url}/tracking/{order_id}",
                timeout=self.timeout,
            )
            response.raise_for_status()
            result: dict[str, Any] = response.json()

            return {
                "courier": courier,
                **result,
            }

    async def get_tracking(self, order_id: str) -> dict[str, Any]:
        """Fan out tracking lookups concurrently and return partial results on failure.

        Called by `main.py get_order_tracking`; returns a dict matching
        `TrackingResponse` (`models.py`) with `results`, `errors`, and `partial`.
        """
        tasks = [
            self.fetch_tracking(courier, base_url, order_id)
            for courier, base_url in COURIER_URLS.items()
        ]

        # return_exceptions=True prevents one failed courier from cancelling healthy sibling calls
        responses = await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )

        results: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []

        for courier, result in zip(COURIER_URLS, responses):
            if isinstance(result, BaseException):
                if isinstance(result, httpx.TimeoutException):
                    reason = f"timeout after {self.timeout}s"
                else:
                    reason = str(result) or type(result).__name__

                errors.append({"courier": courier, "reason": reason})
            else:
                results.append(result)

        return {
            "results": results,
            "errors": errors,
            "partial": bool(errors),
        }

    async def book_shipment(self, order_id: str, courier: str) -> dict[str, Any]:
        """Book a shipment on one courier partner via `POST /shipments`.

        Called by `main.py book_order_shipment`; maps any `httpx.HTTPError` or
        timeout to `CourierUpstreamError` (HTTP `502 Bad Gateway` in `errors.py`).
        """
        base_url = COURIER_URLS[courier]
        async with self.semaphore:
            try:
                response = await self.client.post(
                    f"{base_url}/shipments",
                    json={"order_id": order_id},
                    timeout=self.timeout,
                )
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise CourierUpstreamError(
                    f"Courier {courier} failed to book shipment: {exc}"
                ) from exc
        data: dict[str, Any] = response.json()
        return data
