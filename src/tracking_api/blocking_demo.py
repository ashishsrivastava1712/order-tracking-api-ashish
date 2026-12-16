"""
Milestone: M7 - Fake Courier Server and the Blocking Trap
Author: Ashish Srivastava
Date: 2026-12-14

Demonstrates why blocking HTTP calls inside `async def` routes freeze the FastAPI
event loop by comparing three tracking approaches while measuring `/health` p95
latency under concurrent load:
1. Direct synchronous call inside `async def` (blocks the event loop).
2. Synchronous call offloaded with `asyncio.to_thread()`.
3. Native non-blocking `httpx.AsyncClient` with `asyncio.gather()`.
"""

from __future__ import annotations

import asyncio
import math
import sys
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI

# Use Project 1's synchronous `requests` client (`FastShipClient`) directly or via
# the sibling `courier-client-ashishs/src` folder when not installed in `.venv`.
_P1_SRC = Path(__file__).resolve().parents[3] / "courier-client-ashishs" / "src"
if _P1_SRC.exists() and str(_P1_SRC) not in sys.path:
    sys.path.insert(0, str(_P1_SRC))

from courier_client.client import FastShipClient

# 1. Three fake courier server URLs started manually in separate terminals.
COURIER_URLS = {
    "swiftkart": "http://127.0.0.1:8001",
    "bluepost": "http://127.0.0.1:8002",
    "dashline": "http://127.0.0.1:8003",
}


def percentile(values: list[float], p: float) -> float:
    """Compute the `p`-th percentile (e.g. p95) from latency samples in ms."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = (len(ordered) - 1) * (p / 100)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return ordered[lower]
    weight = rank - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


# 2. Synchronous tracking fetch using Project 1's synchronous `requests` client.
def fetch_tracking_sync(courier: str, base_url: str, order_id: str) -> dict[str, Any]:
    """Call a fake courier synchronously using Project 1's `FastShipClient`."""
    with FastShipClient(token="demo-token", base_url=base_url, timeout=10.0) as client:
        response = client._request("GET", f"/tracking/{order_id}")
        data: dict[str, Any] = response.json()
        return {"courier": courier, **data}


# 3. Native asynchronous tracking fetch using shared `httpx.AsyncClient`.
async def fetch_tracking_async(
    client: httpx.AsyncClient,
    courier: str,
    base_url: str,
    order_id: str,
) -> dict[str, Any]:
    """Call a fake courier asynchronously without blocking the event loop."""
    response = await client.get(f"{base_url}/tracking/{order_id}", timeout=10.0)
    response.raise_for_status()
    data: dict[str, Any] = response.json()
    return {"courier": courier, **data}


# 4. Demo FastAPI app exposing `/health` and the three comparison routes.
def build_demo_app() -> FastAPI:
    """Create the demo FastAPI app with blocking, thread, and async routes."""

    @asynccontextmanager
    async def lifespan(demo_app: FastAPI) -> AsyncIterator[None]:
        """Create one shared `httpx.AsyncClient` at startup and close on exit."""
        async with httpx.AsyncClient(timeout=10.0) as client:
            demo_app.state.async_client = client
            yield

    demo = FastAPI(title="Blocking Trap Demo", lifespan=lifespan)

    @demo.get("/health")
    async def health() -> dict[str, str]:
        """Lightweight endpoint polled during load to measure event-loop delay."""
        return {"status": "ok"}

    @demo.get("/demo/blocking/{order_id}")
    async def blocking_route(order_id: str) -> dict[str, Any]:
        """Approach 1: synchronous call inside `async def` (blocks event loop)."""
        results = [
            fetch_tracking_sync(courier, base_url, order_id)
            for courier, base_url in COURIER_URLS.items()
        ]
        return {"order_id": order_id, "results": results, "approach": "blocking"}

    @demo.get("/demo/thread/{order_id}")
    async def thread_route(order_id: str) -> dict[str, Any]:
        """Approach 2: move synchronous calls off the loop via `asyncio.to_thread`."""
        tasks = [
            asyncio.to_thread(fetch_tracking_sync, courier, base_url, order_id)
            for courier, base_url in COURIER_URLS.items()
        ]
        results = list(await asyncio.gather(*tasks))
        return {"order_id": order_id, "results": results, "approach": "thread"}

    @demo.get("/demo/async/{order_id}")
    async def async_route(order_id: str) -> dict[str, Any]:
        """Approach 3: native non-blocking `httpx.AsyncClient` + `asyncio.gather`."""
        client: httpx.AsyncClient = demo.state.async_client
        tasks = [
            fetch_tracking_async(client, courier, base_url, order_id)
            for courier, base_url in COURIER_URLS.items()
        ]
        results = list(await asyncio.gather(*tasks))
        return {"order_id": order_id, "results": results, "approach": "async"}

    return demo


app = build_demo_app()


# 5. Measure `/health` latency while tracking requests are running.
async def measure_health_latency(
    base_url: str,
    stop_event: asyncio.Event,
) -> list[float]:
    """Poll `/health` repeatedly until `stop_event` is set and return ms latencies."""
    latencies: list[float] = []
    async with httpx.AsyncClient(timeout=10.0) as client:
        while not stop_event.is_set():
            start = time.perf_counter()
            try:
                await client.get(f"{base_url}/health")
                latencies.append((time.perf_counter() - start) * 1000)
            except httpx.HTTPError:
                latencies.append((time.perf_counter() - start) * 1000)
            await asyncio.sleep(0.05)
    return latencies


# 6. Simple benchmark runner against a manually started demo server on port 8011.
async def run_benchmark(
    demo_url: str = "http://127.0.0.1:8011",
    request_count: int = 20,
) -> None:
    """Run all three routes under concurrent load and print `/health` p95 latency."""
    approaches = [
        ("blocking", f"{demo_url}/demo/blocking"),
        ("to_thread", f"{demo_url}/demo/thread"),
        ("httpx_async", f"{demo_url}/demo/async"),
    ]
    for label, route_prefix in approaches:
        stop_event = asyncio.Event()
        health_task = asyncio.create_task(measure_health_latency(demo_url, stop_event))
        async with httpx.AsyncClient(timeout=180.0) as client:
            tasks = [
                client.get(f"{route_prefix}/ORD-{1000 + i}")
                for i in range(request_count)
            ]
            await asyncio.gather(*tasks, return_exceptions=True)
        stop_event.set()
        latencies = await health_task
        print(f"{label:<12}: /health p95 = {percentile(latencies, 95):.1f} ms")


if __name__ == "__main__":
    asyncio.run(run_benchmark())
