"""
Milestone: M6 - Async Courier Fan-out
Author: Ashish Srivastava
Date: 2026-12-14

Composes order endpoints, `lifespan`-managed HTTP pooling (`httpx.AsyncClient`),
and `/v1/orders/{order_id}/tracking` calling `CourierGateway` (`couriers.py`).
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, FastAPI, Query, Response, status

from tracking_api.couriers import CourierGateway
from tracking_api.deps import get_http_client, get_order_service, verify_api_key
from tracking_api.errors import register_exception_handlers
from tracking_api.models import (
    OrderCreate,
    OrderResponse,
    OrderSummary,
    TrackingResponse,
)
from tracking_api.repository import StoredOrder
from tracking_api.services import OrderService


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Manage startup and shutdown of one shared `httpx.AsyncClient` pool.

    `lifespan` creates one pooled `httpx.AsyncClient` at startup and closes sockets at shutdown instead of reopening TCP/TLS connections per request:
    - Creating a new `AsyncClient` per HTTP request wastes TCP/TLS handshakes and
      risks socket exhaustion. `lifespan` initializes one connection pool when the
      server boots, `yield` serves requests, and cleanup closes sockets at shutdown.
    """
    async with httpx.AsyncClient() as client:
        application.state.http_client = client
        yield


app = FastAPI(
    title="Unified Order Tracking API",
    description="An internal FastAPI service for unified order management and courier tracking.",
    version="0.1.0",
    lifespan=lifespan,
)

register_exception_handlers(app)

router = APIRouter(
    prefix="/v1",
    dependencies=[Depends(verify_api_key)],
)


def build_order_response(stored_order: StoredOrder) -> OrderResponse:
    """Convert internal `StoredOrder` dataclass into public `OrderResponse` (`models.py`)."""
    return OrderResponse(
        order_id=stored_order.order_id,
        **stored_order.order.model_dump(),
        status=stored_order.status,
        total=stored_order.total,
    )


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Public liveness check returning status and API version."""
    return {"status": "ok", "version": "0.1.0"}


@router.post(
    "/orders",
    response_model=OrderSummary,
    status_code=status.HTTP_201_CREATED,
)
async def create_order(
    order: OrderCreate,
    response: Response,
    service: Annotated[OrderService, Depends(get_order_service)],
) -> OrderSummary:
    """Create a new order validated via `OrderCreate` (`models.py`) -> `OrderSummary`."""
    stored_order = service.create_order(order)
    response.headers["Location"] = f"/v1/orders/{stored_order.order_id}"
    return OrderSummary(
        order_id=stored_order.order_id,
        status=stored_order.status,
        total=stored_order.total,
    )


@router.get(
    "/orders/{order_id}",
    response_model=OrderResponse,
)
async def get_order(
    order_id: str,
    service: Annotated[OrderService, Depends(get_order_service)],
) -> OrderResponse:
    """Return full order details shaped by `OrderResponse` (`models.py`)."""
    stored_order = service.get_order(order_id)
    return build_order_response(stored_order)


@router.get(
    "/orders",
    response_model=list[OrderSummary],
)
async def list_orders(
    response: Response,
    service: Annotated[OrderService, Depends(get_order_service)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrderSummary]:
    """List orders as `OrderSummary` (`models.py`) items with `X-Total-Count`."""
    orders, total_count = service.list_orders(
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    response.headers["X-Total-Count"] = str(total_count)
    return [
        OrderSummary(order_id=o.order_id, status=o.status, total=o.total)
        for o in orders
    ]


@router.delete(
    "/orders/{order_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def cancel_order(
    order_id: str,
    service: Annotated[OrderService, Depends(get_order_service)],
) -> Response:
    """Cancel an eligible order (`204 No Content`) via `OrderService`."""
    service.cancel_order(order_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/orders/{order_id}/tracking",
    response_model=TrackingResponse,
)
async def get_order_tracking(
    order_id: str,
    response: Response,
    service: Annotated[OrderService, Depends(get_order_service)],
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> TrackingResponse:
    """Fan out concurrent courier tracking lookups returning `TrackingResponse` (`models.py`).

    Parameters:
    - `order_id`: Order path parameter verified first via `service.get_order(...)`.
    - `response`: FastAPI `Response` receiving `X-Partial-Result` (`"true"`/`"false"`).
    - `service`: Injected `OrderService` validating order existence (`404` if missing).
    - `client`: Shared `httpx.AsyncClient` resolved from `Depends(get_http_client)`.

    `await` yields control cleanly while `CourierGateway` runs all three courier GET calls concurrently via `asyncio.gather`:
    - `await gateway.get_tracking(order_id)` suspends only this coroutine while
      the three courier GET calls execute in parallel via `asyncio.gather`, freeing
      the event loop to handle concurrent requests seamlessly.
    """
    service.get_order(order_id)
    gateway = CourierGateway(client)
    tracking_data = await gateway.get_tracking(order_id)

    response.headers["X-Partial-Result"] = str(tracking_data["partial"]).lower()
    return TrackingResponse(order_id=order_id, **tracking_data)


app.include_router(router)
