"""
Milestone: M10 - Request IDs, Logging and Docker Containerization
Author: Ashish Srivastava
Date: 2026-12-16

FastAPI composition root wiring ASGI tracing middleware, error handlers,
`lifespan` HTTP connection pooling, `/health` & `/ready` probes, `/v1/orders*`,
and signed `/v1/webhooks/courier` ingestion.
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
from fastapi.responses import JSONResponse

from tracking_api.couriers import CourierGateway
from tracking_api.deps import (
    get_http_client,
    get_order_service,
    get_repository,
    verify_api_key,
)
from tracking_api.errors import register_exception_handlers
from tracking_api.middleware import RequestContextMiddleware
from tracking_api.models import (
    OrderCreate,
    OrderResponse,
    OrderSummary,
    ShipmentBookRequest,
    ShipmentBookResponse,
    TrackingResponse,
    WebhookEvent,
)
from tracking_api.repository import InMemoryOrderRepository, StoredOrder
from tracking_api.services import OrderService
from tracking_api.webhooks import process_webhook_event, read_verified_webhook_event

# --------------------------------------------------
# 1. APPLICATION LIFESPAN & SETUP
# --------------------------------------------------


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Create and cleanly close one shared `httpx.AsyncClient` connection pool.

    Initialized on startup and stored on `application.state` so `deps.py
    get_http_client` can reuse connections across tracking and booking calls.
    """
    # Store on application.state so all requests share one pooled async HTTP client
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
# Register outermost so even unhandled errors inherit X-Request-ID and timing headers
app.add_middleware(RequestContextMiddleware)

# Protected /v1 router enforces X-API-Key on order/tracking routes while keeping probes & webhooks separate
router = APIRouter(
    prefix="/v1",
    dependencies=[Depends(verify_api_key)],
)


def build_order_response(stored_order: StoredOrder) -> OrderResponse:
    """Convert internal `StoredOrder` record into public `OrderResponse` (`models.py`).

    Called by `get_order` to map stored customer data, status, and total while
    excluding internal repository flags such as `shipment_in_transit`.
    """
    return OrderResponse(
        order_id=stored_order.order_id,
        **stored_order.order.model_dump(),
        status=stored_order.status,
        total=stored_order.total,
    )


# --------------------------------------------------
# 2. HEALTH & READINESS PROBES
# --------------------------------------------------


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Public liveness check confirming the FastAPI process is running.

    Polled by Docker and load balancers without API-key authentication.
    """
    return {"status": "ok", "version": "0.1.0"}


@app.get("/ready")
async def readiness_check(request: Request) -> Response:
    """Public readiness check verifying the shared `httpx.AsyncClient` is open.

    Returns `200` when `app.state.http_client` is initialized and open, or `503`
    during startup/shutdown so traffic is only routed when ready.
    """
    http_client = getattr(request.app.state, "http_client", None)
    is_ready = isinstance(http_client, httpx.AsyncClient) and not http_client.is_closed
    return JSONResponse(
        status_code=200 if is_ready else 503,
        content={"status": "ready" if is_ready else "not_ready"},
    )


# --------------------------------------------------
# 3. PROTECTED ORDER & TRACKING ENDPOINTS
# --------------------------------------------------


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
    """Create a new order from `OrderCreate` (`models.py`) -> `OrderSummary`.

    Delegates persistence to `OrderService.create_order` and sets the `Location`
    response header to the newly created `/v1/orders/{order_id}` resource.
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
    """Retrieve full order details shaped by `OrderResponse` (`models.py`).

    Calls `OrderService.get_order` (raising `404` via `OrderNotFound` if missing)
    and maps the internal `StoredOrder` via `build_order_response`.
    """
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
    """List paginated orders as `OrderSummary` records with `X-Total-Count` header.

    Calls `OrderService.list_orders` with optional `status` filter and returns
    compact `OrderSummary` items so internal flags never leak in list payloads.
    """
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
    """Cancel an order (`204`); raises `InvalidOrderState` (`409`) when in transit.

    Delegates to `OrderService.cancel_order`, which enforces cancellation rules
    and lets `errors.py` translate `404`/`409` domain exceptions.
    """
    service.cancel_order(order_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/orders/{order_id}/shipments",
    response_model=ShipmentBookResponse,
    status_code=status.HTTP_201_CREATED,
)
async def book_order_shipment(
    order_id: str,
    booking: ShipmentBookRequest,
    service: Annotated[OrderService, Depends(get_order_service)],
    client: Annotated[httpx.AsyncClient, Depends(get_http_client)],
) -> ShipmentBookResponse:
    """Book a shipment with one courier partner -> `ShipmentBookResponse` (`201`).

    Verifies eligibility via `OrderService.ensure_bookable`, calls
    `CourierGateway.book_shipment` (`couriers.py`), and persists `SHIPPED` state.
    """
    service.ensure_bookable(order_id)
    gateway = CourierGateway(client)
    result = await gateway.book_shipment(order_id, booking.courier)
    awb = str(result["awb"])
    service.mark_shipped(order_id, awb)
    return ShipmentBookResponse(
        order_id=order_id,
        courier=booking.courier,
        awb=awb,
        status="SHIPPED",
    )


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
    """Fan out concurrent courier lookups via `CourierGateway` -> `TrackingResponse`.

    Confirms the order exists via `OrderService.get_order`, runs parallel partner
    lookups, and sets `X-Partial-Result` when any courier fails or times out.
    """
    service.get_order(order_id)
    gateway = CourierGateway(client)
    tracking_data = await gateway.get_tracking(order_id)

    response.headers["X-Partial-Result"] = str(tracking_data["partial"]).lower()
    return TrackingResponse(order_id=order_id, **tracking_data)


# --------------------------------------------------
# 4. WEBHOOK INGESTION & ROUTER REGISTRATION
# --------------------------------------------------


# openapi_extra documents WebhookEvent in /docs while keeping raw-byte HMAC checks first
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
    """Authenticate `X-Signature`, validate `WebhookEvent`, and queue background update.

    Calls `read_verified_webhook_event` (`webhooks.py`), checks idempotency via
    `OrderService.reserve_webhook_event`, and schedules `process_webhook_event`.
    """
    # Verify raw-byte HMAC before JSON parsing -> 401 before 422
    event, _raw_body = await read_verified_webhook_event(
        request,
        signature_header=x_signature,
    )

    if not service.reserve_webhook_event(event.event_id):
        return {"accepted": True, "duplicate": True}

    background_tasks.add_task(process_webhook_event, event, repository)
    return {"accepted": True}


# Mounted last so all @router.* routes are attached before registration
app.include_router(router)
