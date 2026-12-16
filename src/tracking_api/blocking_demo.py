"""
Milestone: M7 - Fake Courier Server and the Blocking Trap
Author: Ashish Srivastava
Date: 2026-12-14

Compares blocking sync calls, `asyncio.to_thread`, and native `httpx.AsyncClient`
fan-out inside FastAPI while measuring `/health` p95 latency under concurrent load.
Demonstrates why synchronous I/O inside `async def` stalls Uvicorn's event loop.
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

# Resolve sibling Project 1 (`FastShipClient`) when not installed in `.venv`
_P1_SRC = Path(__file__).resolve().parents[3] / "courier-client-ashishs" / "src"
if _P1_SRC.exists() and str(_P1_SRC) not in sys.path:
    sys.path.insert(0, str(_P1_SRC))

from courier_client.client import FastShipClient

# --------------------------------------------------
# 1. COURIER TARGETS & HELPERS
# --------------------------------------------------

COURIER_URLS = {
    "swiftkart": "http://127.0.0.1:8001",
    "bluepost": "http://127.0.0.1:8002",
    "dashline": "http://127.0.0.1:8003",
}


def percentile(values: list[float], p: float) -> float:
    """Compute the `p`-th percentile (e.g. p95) from latency samples in ms.

    Called by `run_benchmark` to summarize `/health` tail latency under load.
    """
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


# --------------------------------------------------
# 2. SYNC VS ASYNC FETCHERS
# --------------------------------------------------


def fetch_tracking_sync(courier: str, base_url: str, order_id: str) -> dict[str, Any]:
    """Call a fake courier synchronously using Project 1's `FastShipClient`.

    Called directly by `blocking_route` (freezes the loop) and via
    `asyncio.to_thread` in `thread_route` (runs on a worker thread).
    """
    with FastShipClient(token="demo-token", base_url=base_url, timeout=10.0) as client:
        response = client._request("GET", f"/tracking/{order_id}")
        data: dict[str, Any] = response.json()
        return {"courier": courier, **data}


async def fetch_tracking_async(
    client: httpx.AsyncClient,
    courier: str,
    base_url: str,
    order_id: str,
) -> dict[str, Any]:
    """Call a fake courier asynchronously using the shared `httpx.AsyncClient`.

    Called concurrently by `async_route` via `asyncio.gather` without
    blocking the event loop or consuming worker threads.
    """
    response = await client.get(f"{base_url}/tracking/{order_id}", timeout=10.0)
    response.raise_for_status()
    data: dict[str, Any] = response.json()
    return {"courier": courier, **data}


# --------------------------------------------------
# 3. DEMO APPLICATION
# --------------------------------------------------


def build_demo_app() -> FastAPI:
    """Create the demo FastAPI app exposing `/health` and the three comparison routes.

    Wires a shared `httpx.AsyncClient` in `lifespan` for the native async route
    so connection pooling matches production `main.py` behavior.
    """

    @asynccontextmanager
    async def lifespan(demo_app: FastAPI) -> AsyncIterator[None]:
        """Manage the shared `httpx.AsyncClient` across app startup and shutdown."""
        # Stored on demo_app.state so async_route reuses one pooled client across requests
        async with httpx.AsyncClient(timeout=10.0) as client:
            demo_app.state.async_client = client
            yield

    demo = FastAPI(title="Blocking Trap Demo", lifespan=lifespan)

    @demo.get("/health")
    async def health() -> dict[str, str]:
        """Lightweight endpoint polled under load to measure event-loop stall."""
        return {"status": "ok"}

    @demo.get("/demo/blocking/{order_id}")
    async def blocking_route(order_id: str) -> dict[str, Any]:
        """Approach 1: synchronous call inside `async def` (freezes event loop).

        Demonstrates the blocking trap: `fetch_tracking_sync` holds the event loop
        thread hostage, causing concurrent `/health` probes to spike in latency.
        """
        results = [
            fetch_tracking_sync(courier, base_url, order_id)
            for courier, base_url in COURIER_URLS.items()
        ]
        return {"order_id": order_id, "results": results, "approach": "blocking"}

    @demo.get("/demo/thread/{order_id}")
    async def thread_route(order_id: str) -> dict[str, Any]:
        """Approach 2: offload synchronous calls via `asyncio.to_thread`.

        Keeps `/health` responsive by moving blocking `requests` calls to AnyIO's
        thread pool, though still bounded by thread-pool size under heavy load.
        """
        tasks = [
            asyncio.to_thread(fetch_tracking_sync, courier, base_url, order_id)
            for courier, base_url in COURIER_URLS.items()
        ]
        results = list(await asyncio.gather(*tasks))
        return {"order_id": order_id, "results": results, "approach": "thread"}

    @demo.get("/demo/async/{order_id}")
    async def async_route(order_id: str) -> dict[str, Any]:
        """Approach 3: native non-blocking `httpx.AsyncClient` + `asyncio.gather`.

        Yields on socket I/O so all couriers run concurrently on one event loop
        with minimal `/health` tail latency.
        """
        client: httpx.AsyncClient = demo.state.async_client
        tasks = [
            fetch_tracking_async(client, courier, base_url, order_id)
            for courier, base_url in COURIER_URLS.items()
        ]
        results = list(await asyncio.gather(*tasks))
        return {"order_id": order_id, "results": results, "approach": "async"}

    return demo


app = build_demo_app()


# --------------------------------------------------
# 4. BENCHMARK RUNNER
# --------------------------------------------------


async def measure_health_latency(
    base_url: str,
    stop_event: asyncio.Event,
) -> list[float]:
    """Poll `/health` until `stop_event` is set and return response latencies in ms.

    Run as a background `asyncio.Task` by `run_benchmark` while concurrent
    tracking requests hit each comparison route.
    """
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
            # return_exceptions=True lets the benchmark finish even if a slow call times out
            await asyncio.gather(*tasks, return_exceptions=True)
        stop_event.set()
        latencies = await health_task
        print(f"{label:<12}: /health p95 = {percentile(latencies, 95):.1f} ms")


if __name__ == "__main__":
    asyncio.run(run_benchmark())
