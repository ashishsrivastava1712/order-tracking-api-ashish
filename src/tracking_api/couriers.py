"""
Milestone: M6 - Async Courier Fan-out
Author: Ashish Srivastava
Date: 2026-12-14

Coordinates asynchronous tracking lookups across SwiftKart, BluePost, and DashLine
using the shared `httpx.AsyncClient`, concurrency limits, and partial-error recovery.

Isolating partner HTTP integration in `CourierGateway` keeps FastAPI endpoints
free of timeout/retry plumbing and prevents one slow or unavailable courier from
blocking healthy partner responses or crashing the whole tracking request.

This file exists on its own because talking to other servers is a different job from
handling our own routes. The main idea here is "fan-out": ask all three couriers at
the same time instead of one after another, and still answer if one of them fails.
`main.py` (the tracking endpoint) is the caller; the servers it calls are the fake
ones from `fake_couriers/app.py`.
"""

import asyncio
from typing import Any

import httpx

from tracking_api.config import settings
from tracking_api.errors import CourierUpstreamError

# Mapping of courier identifiers to local partner HTTP endpoints.
# Each URL is the address of one (fake) courier server.
COURIER_URLS = {
    "swiftkart": "http://localhost:8001",
    "bluepost": "http://localhost:8002",
    "dashline": "http://localhost:8003",
}

# Maximum concurrent outbound courier requests permitted per fan-out batch.
MAX_CONCURRENT_REQUESTS = 3


class CourierGateway:
    """Async client gateway coordinating concurrent tracking lookups across couriers.

    - Reuses the shared `httpx.AsyncClient` connection pool to fetch tracking
      updates from SwiftKart, BluePost, and DashLine simultaneously with timeouts.

    - Follows the **Gateway Pattern**: isolates external HTTP transport, concurrency
      throttling (`asyncio.Semaphore`), and partial-error aggregation from FastAPI
      route handlers (`main.py`).

    The tracking endpoint creates one gateway per request and calls `get_tracking`.
    """

    def __init__(self, client: httpx.AsyncClient) -> None:
        """Initialize the gateway with the shared async client and configured timeout.

        Parameters:
        - `client`: App-level `httpx.AsyncClient` initialized inside `main.py` `lifespan`.
        """
        self.client = client
        # How long to wait for one courier (from config.py, in seconds).
        self.timeout = settings.COURIER_TIMEOUT_SECONDS
        # `asyncio.Semaphore` limits active concurrent coroutines to `MAX_CONCURRENT_REQUESTS`
        # without blocking the event loop, protecting upstream partners from socket spikes.
        # Think of it as 3 tickets: a call needs a ticket to run and gives it back after.
        self.semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

    async def fetch_tracking(
        self,
        courier: str,
        base_url: str,
        order_id: str,
    ) -> dict[str, Any]:
        """Fetch tracking details asynchronously from one courier partner.

        `async def` creates a non-blocking coroutine; `async with self.semaphore`
        limits concurrent open requests without blocking the thread, and
        `await self.client.get(...)` yields control back to Uvicorn's event loop
        during network I/O so other incoming requests continue executing smoothly.

        Called once per courier by `get_tracking` below. `courier` is the name,
        `base_url` is its server address, and `order_id` is the order to look up.
        It returns the courier JSON plus the courier name. On a timeout or an HTTP
        error it raises, and `get_tracking` collects that error.
        """
        # Wait here for a free ticket, and give it back when the block ends.
        async with self.semaphore:
            # `await` pauses this coroutine while the network call is in progress,
            # so the server can handle other requests meanwhile.
            response = await self.client.get(
                f"{base_url}/tracking/{order_id}",
                timeout=self.timeout,
            )
            # Raises an error for HTTP 4xx/5xx answers (like the fake 503).
            response.raise_for_status()
            result: dict[str, Any] = response.json()

            # `**result` copies all keys of the courier answer into the new dict.
            return {
                "courier": courier,
                **result,
            }

    async def get_tracking(self, order_id: str) -> dict[str, Any]:
        """Aggregate tracking updates concurrently from all configured couriers.

        `asyncio.gather(*tasks, return_exceptions=True)` schedules all courier
        coroutines concurrently on the asyncio event loop instead of awaiting them
        one after another. Without `gather`, 3 couriers at 0.6s each would take ~1.8s
        sequentially; with `gather`, total wait matches only the slowest courier (~0.6s).
        Setting `return_exceptions=True` is essential so a timeout or HTTP 503 from
        one courier is returned in-place as an exception value rather than cancelling
        healthy sibling calls, enabling graceful partial results.

        Called by the tracking endpoint in `main.py`. Calls `fetch_tracking` for each
        courier. Returns a dict with `results`, `errors` and `partial`, which has the
        same shape as `TrackingResponse` in `models.py` (without `order_id`).
        """
        # Build one coroutine per courier. Nothing runs yet; gather starts them.
        tasks = [
            self.fetch_tracking(courier, base_url, order_id)
            for courier, base_url in COURIER_URLS.items()
        ]

        # Run all of them at the same time and wait until all are done.
        # The answers come back in the same order as `tasks`.
        responses = await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )

        results: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []

        # Pair every courier name with its answer (zip walks both lists together).
        for courier, result in zip(COURIER_URLS, responses):
            # With return_exceptions=True, a failure shows up as an exception object.
            if isinstance(result, BaseException):
                if isinstance(result, httpx.TimeoutException):
                    reason = f"timeout after {self.timeout}s"
                else:
                    reason = str(result) or type(result).__name__

                errors.append({"courier": courier, "reason": reason})
            else:
                results.append(result)

        # `partial` is True when at least one courier failed.
        return {
            "results": results,
            "errors": errors,
            "partial": bool(errors),
        }

    async def book_shipment(self, order_id: str, courier: str) -> dict[str, Any]:
        """Book a shipment on one courier partner via `POST /shipments`.

        Called by `main.py book_order_shipment`. Maps any network error, timeout, or
        5xx upstream failure to `CourierUpstreamError` (HTTP `502 Bad Gateway`).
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
