"""
Milestone: M5 - Domain Exceptions
Author: Ashish Srivastava
Date: 2026-12-13

Acts as the thin HTTP routing layer delegating business rules to `OrderService`
and converting domain errors centrally via `register_exception_handlers(app)`.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, Query, Response, status

from tracking_api.deps import get_order_service, verify_api_key
from tracking_api.errors import register_exception_handlers
from tracking_api.models import OrderCreate, OrderResponse, OrderSummary
from tracking_api.repository import StoredOrder
from tracking_api.services import OrderService

app = FastAPI(
    title="Unified Order Tracking API",
    description="An internal FastAPI service for unified order management and courier tracking.",
    version="0.1.0",
)

register_exception_handlers(app)

router = APIRouter(
    prefix="/v1",
    dependencies=[Depends(verify_api_key)],
)


def build_order_response(stored_order: StoredOrder) -> OrderResponse:
    """Map internal `StoredOrder` record into `OrderResponse` (`models.py`)."""
    return OrderResponse(
        order_id=stored_order.order_id,
        **stored_order.order.model_dump(),
        status=stored_order.status,
        total=stored_order.total,
    )


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Public liveness check endpoint (`GET /health`)."""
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
    """Retrieve complete `OrderResponse` (`models.py`); raises `OrderNotFound` (404)."""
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
    """Cancel an order (`204`); raises `OrderNotFound` (404) or `InvalidOrderState` (409)."""
    service.cancel_order(order_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.include_router(router)
