"""
Milestone: M3 - Order Endpoints
Author: Ashish Srivastava
Date: 2026-12-12

Defines the `/v1/orders` REST interface connecting HTTP verbs and paths to
Pydantic schemas (`models.py`) and `InMemoryOrderRepository` (`repository.py`).
"""

from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Response, status

from tracking_api.models import OrderCreate, OrderResponse, OrderSummary
from tracking_api.repository import InMemoryOrderRepository, StoredOrder

app = FastAPI(
    title="Unified Order Tracking API",
    description="An internal FastAPI service for unified order management and courier tracking.",
    version="0.1.0",
)

repository = InMemoryOrderRepository()


def build_order_response(stored_order: StoredOrder) -> OrderResponse:
    """Map internal `StoredOrder` dataclass fields into `OrderResponse` (`models.py`)."""
    return OrderResponse(
        order_id=stored_order.order_id,
        **stored_order.order.model_dump(),
        status=stored_order.status,
        total=stored_order.total,
    )


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Return service liveness status and API version (`GET /health`)."""
    return {"status": "ok", "version": "0.1.0"}


@app.post(
    "/v1/orders",
    response_model=OrderSummary,
    status_code=status.HTTP_201_CREATED,
)
async def create_order(
    order: OrderCreate,
    response: Response,
) -> OrderSummary:
    """Create a new order and return compact `OrderSummary` (`models.py`).

    Parameters:
    - `order`: Request JSON validated automatically against `OrderCreate` (`models.py`).
    - `response`: FastAPI `Response` object used to attach `Location` header.
    """
    stored_order = repository.create_order(order)
    response.headers["Location"] = f"/v1/orders/{stored_order.order_id}"
    return OrderSummary(
        order_id=stored_order.order_id,
        status=stored_order.status,
        total=stored_order.total,
    )


@app.get(
    "/v1/orders/{order_id}",
    response_model=OrderResponse,
)
async def get_order(order_id: str) -> OrderResponse:
    """Fetch complete order details formatted via `OrderResponse` (`models.py`)."""
    try:
        stored_order = repository.get_order(order_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    return build_order_response(stored_order)


@app.get(
    "/v1/orders",
    response_model=list[OrderSummary],
)
async def list_orders(
    response: Response,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrderSummary]:
    """List orders as `OrderSummary` (`models.py`) items with `X-Total-Count` header.

    Parameters:
    - `response`: Populated with `X-Total-Count` header showing matching count.
    - `status_filter`: Optional `status` query string filter (`Query(alias="status")`).
    - `limit`: Bounded page size (`1..100`) from query string.
    - `offset`: Pagination starting index (`>= 0`) from query string.
    """
    orders, total_count = repository.list_orders(
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    response.headers["X-Total-Count"] = str(total_count)
    return [
        OrderSummary(order_id=o.order_id, status=o.status, total=o.total)
        for o in orders
    ]


@app.delete(
    "/v1/orders/{order_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def cancel_order(order_id: str) -> Response:
    """Cancel an eligible order (`204 No Content`) unless in transit (`409`)."""
    try:
        repository.cancel_order(order_id)
    except KeyError as error:
        raise HTTPException(status_code=404, detail=str(error)) from error
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    return Response(status_code=status.HTTP_204_NO_CONTENT)
