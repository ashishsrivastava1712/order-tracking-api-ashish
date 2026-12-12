"""
Milestone: M1 - Minimal FastAPI Service
Author: Ashish Srivastava
Date: 2026-12-12

Initializes the FastAPI application (`app`) and exposes `GET /health` as the
service's entry module (`uvicorn tracking_api.main:app`) and Swagger UI root.
"""

from fastapi import FastAPI

app = FastAPI(
    title="Unified Order Tracking API",
    description="An internal FastAPI service for unified order management and courier tracking.",
    version="0.1.0",
)


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Return service liveness status and API version (`async` non-blocking route).

    Using `async def` registers the handler directly on Uvicorn's asyncio event
    loop without spawning unnecessary worker-thread switches for simple I/O.
    """
    return {
        "status": "ok",
        "version": "0.1.0",
    }
