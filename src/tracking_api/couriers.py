"""
Milestone: M6 - Async Courier Fan-out
Author: Ashish Srivastava
Date: 2026-12-14

Coordinates asynchronous tracking lookups across SwiftKart, BluePost, and DashLine
using the shared `httpx.AsyncClient`, concurrency limits, and partial-error recovery.

Isolating partner HTTP integration in `CourierGateway` keeps FastAPI endpoints
free of timeout/retry plumbing and prevents one slow or unavailable courier from
blocking healthy partner responses or crashing the whole tracking request.
"""

import asyncio
from typing import Any

import httpx

from tracking_api.config import settings

# Mapping of courier identifiers to local partner HTTP endpoints.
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
    """

    def __init__(self, client: httpx.AsyncClient) -> None:
        """Initialize the gateway with the shared async client and configured timeout.

        Parameters:
        - `client`: App-level `httpx.AsyncClient` initialized inside `main.py` `lifespan`.
        """
        self.client = client
        self.timeout = settings.COURIER_TIMEOUT_SECONDS
        # `asyncio.Semaphore` limits active concurrent coroutines to `MAX_CONCURRENT_REQUESTS`
        # without blocking the event loop, protecting upstream partners from socket spikes.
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
        """Aggregate tracking updates concurrently from all configured couriers.

        `asyncio.gather(*tasks, return_exceptions=True)` schedules all courier
        coroutines concurrently on the asyncio event loop instead of awaiting them
        one after another. Without `gather`, 3 couriers at 0.6s each would take ~1.8s
        sequentially; with `gather`, total wait matches only the slowest courier (~0.6s).
        Setting `return_exceptions=True` is essential so a timeout or HTTP 503 from
        one courier is returned in-place as an exception value rather than cancelling
        healthy sibling calls, enabling graceful partial results.
        """
        tasks = [
            self.fetch_tracking(courier, base_url, order_id)
            for courier, base_url in COURIER_URLS.items()
        ]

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
