"""
Milestone: M4 - Settings and API Key Security
Author: Ashish Srivastava
Date: 2026-12-13

Wires `verify_api_key` router security, `OrderService` dependency injection,
and REST order endpoints while keeping `GET /health` publicly accessible.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Response, status

from tracking_api.deps import get_order_service, verify_api_key
from tracking_api.models import OrderCreate, OrderResponse, OrderSummary
from tracking_api.repository import StoredOrder
from tracking_api.services import OrderService

app = FastAPI(
    title="Unified Order Tracking API",
    description="An internal FastAPI service for unified order management and courier tracking.",
    version="0.1.0",
)

# Attaching `verify_api_key` on the router secures every `/v1/*` route in one place.
router = APIRouter(
    prefix="/v1",
    dependencies=[Depends(verify_api_key)],
)


def build_order_response(stored_order: StoredOrder) -> OrderResponse:
    """Map an internal `StoredOrder` dataclass into `OrderResponse` (`models.py`)."""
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
    """Create a new order validated via `OrderCreate` (`models.py`) -> `OrderSummary`.

    Parameters:
    - `order`: Request JSON validated by `OrderCreate` (`models.py`).
    - `response`: FastAPI `Response` receiving `Location: /v1/orders/<id>`.
    - `service`: Business facade injected via `Depends(get_order_service)`.
    """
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
    """Fetch complete `OrderResponse` (`models.py`) details for `order_id`."""
    try:
        stored_order = service.get_order(order_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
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
    """List orders as `OrderSummary` (`models.py`) records with `X-Total-Count`."""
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
    """Cancel an order (`204 No Content`) if not marked in transit (`409`)."""
    try:
        service.cancel_order(order_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)


app.include_router(router)
