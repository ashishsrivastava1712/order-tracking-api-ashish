"""
Milestone: M7 - Fake Courier Server and the Blocking Trap
Author: Ashish Srivastava
Date: 2026-12-14

Simulates a partner courier API (`swiftkart`, `bluepost`, `dashline`) with
environment-configurable delay and HTTP 503 failure rate so local tracking and
blocking-trap tests never depend on real external courier servers.
"""

import asyncio
import os
import random
from typing import Any

from fastapi import FastAPI, HTTPException

# FastAPI application instance served by Uvicorn on ports 8001, 8002, and 8003.
app = FastAPI(title="Fake Courier Server", version="0.1.0")

# Environment variables customize each courier instance without changing code.
COURIER_NAME = os.getenv("COURIER_NAME", "swiftkart").strip().lower() or "swiftkart"
DELAY_SECONDS = float(os.getenv("COURIER_DELAY_SECONDS", "0.6"))
FAILURE_RATE = float(os.getenv("COURIER_FAILURE_RATE", "0.0"))


@app.get("/health")
async def health() -> dict[str, str]:
    """Return simple liveness status and courier name for this simulator."""
    return {"status": "ok", "courier": COURIER_NAME}


@app.get("/tracking/{order_id}")
async def tracking(order_id: str) -> dict[str, str]:
    """Simulate a courier tracking lookup with configurable delay and 503 faults.

    `await asyncio.sleep(...)` pauses only this request coroutine so Uvicorn can
    keep serving other requests concurrently.
    """
    if DELAY_SECONDS > 0:
        await asyncio.sleep(DELAY_SECONDS)

    if FAILURE_RATE > 0 and random.random() < FAILURE_RATE:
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
    """Simulate booking a shipment with this courier partner (`POST /shipments`)."""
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
