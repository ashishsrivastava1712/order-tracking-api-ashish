"""
Milestone: M7 - Fake Courier Server and the Blocking Trap
Author: Ashish Srivastava
Date: 2026-12-14

Simulates a partner courier API (`swiftkart`, `bluepost`, `dashline`) with
environment-configurable latency and HTTP 503 fault injection. Isolates local
tracking and blocking-trap tests from real external courier servers.
"""

import asyncio
import os
import random
from typing import Any

from fastapi import FastAPI, HTTPException

# --------------------------------------------------
# 1. CONFIGURATION & APPLICATION
# --------------------------------------------------

app = FastAPI(title="Fake Courier Server", version="0.1.0")

# Environment variables let one codebase run as three distinct courier instances (8001-8003)
COURIER_NAME = os.getenv("COURIER_NAME", "swiftkart").strip().lower() or "swiftkart"
DELAY_SECONDS = float(os.getenv("COURIER_DELAY_SECONDS", "0.6"))
FAILURE_RATE = float(os.getenv("COURIER_FAILURE_RATE", "0.0"))


# --------------------------------------------------
# 2. ENDPOINTS
# --------------------------------------------------


@app.get("/health")
async def health() -> dict[str, str]:
    """Return liveness status and configured courier name.

    Polled by local test scripts and `CourierGateway` health checks to verify
    this simulator instance is up on its assigned port.
    """
    return {"status": "ok", "courier": COURIER_NAME}


@app.get("/tracking/{order_id}")
async def tracking(order_id: str) -> dict[str, str]:
    """Simulate a courier tracking lookup with configured delay and 503 fault rate.

    Called by `couriers.py CourierGateway.fetch_tracking` and `blocking_demo.py`.
    Uses non-blocking `asyncio.sleep` so Uvicorn can serve concurrent lookups.
    """
    if DELAY_SECONDS > 0:
        # Yield control to the event loop so concurrent tracking requests do not queue up
        await asyncio.sleep(DELAY_SECONDS)

    if FAILURE_RATE > 0 and random.random() < FAILURE_RATE:
        # Inject transient 503 errors to exercise partial-result handling in CourierGateway
        raise HTTPException(
            status_code=503,
            detail=f"{COURIER_NAME} temporarily unavailable",
        )

    return {
        "courier": COURIER_NAME,
        "status": "IN_TRANSIT",
        "last_update": "2026-11-22T09:30:00Z",
    }


@app.post("/shipments", status_code=201)
async def create_shipment(payload: dict[str, Any]) -> dict[str, str]:
    """Simulate booking a shipment with this courier partner (`POST /shipments`).

    Called by `couriers.py CourierGateway.book_shipment` when an order is booked.
    Returns a deterministic AWB (`<COURIER>-<order_id>`) or raises 503 on fault.
    """
    if DELAY_SECONDS > 0:
        await asyncio.sleep(DELAY_SECONDS)

    if FAILURE_RATE > 0 and random.random() < FAILURE_RATE:
        raise HTTPException(
            status_code=503,
            detail=f"{COURIER_NAME} temporarily unavailable",
        )

    order_id = str(payload.get("order_id", "ORD-0000"))
    return {
        "courier": COURIER_NAME,
        "order_id": order_id,
        "awb": f"{COURIER_NAME.upper()}-{order_id}",
        "status": "SHIPPED",
    }
