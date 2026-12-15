"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

Brings together API-key protected `/v1/orders*` routes (`router`), multi-courier
tracking, and HMAC-authenticated webhook ingestion (`app`) with `BackgroundTasks`.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    FastAPI,
    Header,
    Query,
    Request,
    Response,
    status,
)

from tracking_api.couriers import CourierGateway
from tracking_api.deps import (
    get_http_client,
    get_order_service,
    get_repository,
    verify_api_key,
)
from tracking_api.errors import register_exception_handlers
from tracking_api.models import (
    OrderCreate,
    OrderResponse,
    OrderSummary,
    TrackingResponse,
    WebhookEvent,
)
from tracking_api.repository import InMemoryOrderRepository, StoredOrder
from tracking_api.services import OrderService
from tracking_api.webhooks import process_webhook_event, read_verified_webhook_event


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Manage startup and graceful teardown of the shared `httpx.AsyncClient` pool."""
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
    """Convert internal `StoredOrder` record into public `OrderResponse` (`models.py`)."""
    return OrderResponse(
        order_id=stored_order.order_id,
        **stored_order.order.model_dump(),
        status=stored_order.status,
        total=stored_order.total,
    )


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Public liveness check returning service health and API version."""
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
    """Create an order (`OrderCreate` -> `OrderSummary` in `models.py`)."""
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
    """Retrieve complete order details shaped by `OrderResponse` (`models.py`)."""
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
    """List orders as `OrderSummary` (`models.py`) items with pagination headers."""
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
    """Fan out concurrent async courier lookups returning `TrackingResponse` (`models.py`)."""
    service.get_order(order_id)
    gateway = CourierGateway(client)
    # `await` yields control while all courier HTTP GET requests run concurrently.
    tracking_data = await gateway.get_tracking(order_id)

    response.headers["X-Partial-Result"] = str(tracking_data["partial"]).lower()
    return TrackingResponse(order_id=order_id, **tracking_data)


@app.post(
    "/v1/webhooks/courier",
    status_code=status.HTTP_202_ACCEPTED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": WebhookEvent.model_json_schema(),
                    "example": {
                        "event_id": "evt-1001",
                        "awb": "ORD-1001",
                        "status": "IN_TRANSIT",
                        "occurred_at": "2026-12-16T10:45:00Z",
                    },
                }
            },
        }
    },
)
async def receive_courier_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    service: Annotated[OrderService, Depends(get_order_service)],
    repository: Annotated[InMemoryOrderRepository, Depends(get_repository)],
    x_signature: Annotated[str | None, Header(alias="X-Signature")] = None,
) -> dict[str, bool]:
    """Verify HMAC-SHA256 courier webhooks, enforce idempotency, and queue work.

    Registered on `app` outside `router` because webhooks use `X-Signature`
    instead of `X-API-Key`. `openapi_extra` and `Header(alias="X-Signature")`
    expose the complete JSON request body and header inputs inside Swagger UI
    (`/docs`), while `read_verified_webhook_event(...)` still verifies the HMAC
    against exact raw request bytes before Pydantic parsing runs (`401` before `422`).
    """
    event, _raw_body = await read_verified_webhook_event(
        request,
        signature_header=x_signature,
    )

    if not service.reserve_webhook_event(event.event_id):
        return {"accepted": True, "duplicate": True}

    background_tasks.add_task(process_webhook_event, event, repository)
    return {"accepted": True}


app.include_router(router)
