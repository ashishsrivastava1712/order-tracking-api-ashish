"""
Milestone: M10 - Request IDs, Logging and Docker Containerization
Author: Ashish Srivastava
Date: 2026-12-16

Serves as the FastAPI composition root wiring ASGI tracing middleware, global
error handlers, `lifespan` HTTP connection pooling, `/health` & `/ready` probes,
protected `/v1/orders*` endpoints, and signed `/v1/webhooks/courier` ingestion.

Keeping routes declarative here while delegating domain rules, concurrency,
security, and error formatting to focused modules makes the service modular,
easy to test, and production-ready.

This is the entry point of the app. Uvicorn starts it with `tracking_api.main:app`
(this is also what the Dockerfile command runs). The file does not hold business
logic. It only creates the app, plugs the other files in, and lists the URLs
(endpoints) with the small functions that handle them.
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


# `@asynccontextmanager` turns an async generator function into something that can be
# used with `async with`. FastAPI uses it for the app "lifespan" (start and stop).
@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Manage startup and graceful shutdown of one shared `httpx.AsyncClient` pool.

    FastAPI runs the code before `yield` when Uvicorn starts (creating the shared
    async HTTP client pool), pauses at `yield` while requests are served, and runs
    cleanup automatically after `yield` when the server stops so sockets close cleanly.
    The shared client is saved on `application.state` and read by `get_http_client` in
    `deps.py`.
    """
    # One client for the whole app: it keeps connections open and reuses them.
    async with httpx.AsyncClient() as client:
        application.state.http_client = client
        yield


# The FastAPI application object. The title, description and version show in /docs.
# `lifespan=lifespan` connects the start/stop function above.
app = FastAPI(
    title="Unified Order Tracking API",
    description="An internal FastAPI service for unified order management and courier tracking.",
    version="0.1.0",
    lifespan=lifespan,
)

# Connect the error handlers from errors.py (404, 409, 422, 500 as JSON).
register_exception_handlers(app)
# Register pure ASGI middleware outermost so even errors inherit tracing & timing headers.
# (middleware.py adds X-Request-ID and X-Process-Time-ms and writes the access log.)
app.add_middleware(RequestContextMiddleware)

# A router groups endpoints. All routes on it start with /v1, and the
# `dependencies=[Depends(verify_api_key)]` part makes every one of them require a valid
# `X-API-Key` header (see deps.py). /health, /ready and the webhook are not on this
# router, so they do not need the API key.
router = APIRouter(
    prefix="/v1",
    dependencies=[Depends(verify_api_key)],
)


def build_order_response(stored_order: StoredOrder) -> OrderResponse:
    """Convert internal `StoredOrder` record into public `OrderResponse` (`models.py`).

    A plain helper (not an endpoint) used by `get_order` below. It copies the
    customer data out of the stored `OrderCreate` and adds the id, status and total.
    """
    return OrderResponse(
        order_id=stored_order.order_id,
        **stored_order.order.model_dump(),
        status=stored_order.status,
        total=stored_order.total,
    )


@app.get("/health")
async def health_check() -> dict[str, str]:
    """Public liveness check confirming the FastAPI process is alive.

    Called by Docker or a load balancer to ask "is the process running?".
    No API key is needed. It returns a small JSON dict.
    """
    return {"status": "ok", "version": "0.1.0"}


@app.get("/ready")
async def readiness_check(request: Request) -> Response:
    """Public readiness check verifying the shared `httpx.AsyncClient` is open."""
    http_client = getattr(request.app.state, "http_client", None)
    is_ready = isinstance(http_client, httpx.AsyncClient) and not http_client.is_closed
    return JSONResponse(
        status_code=200 if is_ready else 503,
        content={"status": "ready" if is_ready else "not_ready"},
    )


# `response_model=OrderSummary` tells FastAPI the shape of the JSON answer: it filters
# the returned data to these fields and documents them in /docs.
# `status_code=201` means "Created".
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
    """Create a new order validated by `OrderCreate` (`models.py`) -> `OrderSummary`.

    `POST /v1/orders`. The JSON request body is parsed and validated into `order`
    (FastAPI answers 422 if it is invalid). `response` lets us add a header.
    `service` is injected with `Depends` (dependency injection) from `deps.py`.
    Calls `service.create_order()`, and returns the id, status and total.
    """
    stored_order = service.create_order(order)
    # The Location header tells the client the URL of the new order.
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

    `GET /v1/orders/{order_id}`. `order_id` comes from the URL path. If the order
    does not exist, `service.get_order()` raises `OrderNotFound` (answered as 404).
    Calls `build_order_response` to make the public shape.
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
    """List orders as `OrderSummary` (`models.py`) records with `X-Total-Count`.

    `GET /v1/orders`. Query parameters (the part after `?` in the URL):
    - `status` (kept in `status_filter`, because `status` is already a name we
      imported) filters by order status.
    - `limit` is the page size (1 to 100, default 10).
    - `offset` is how many orders to skip (0 or more, default 0).
    The total number of matches is returned in the `X-Total-Count` response header.
    """
    orders, total_count = service.list_orders(
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    response.headers["X-Total-Count"] = str(total_count)
    # Turn each stored order into the small public summary.
    return [
        OrderSummary(order_id=o.order_id, status=o.status, total=o.total)
        for o in orders
    ]


# HTTP 204 means "No Content": success, with an empty body.
@router.delete(
    "/orders/{order_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
)
async def cancel_order(
    order_id: str,
    service: Annotated[OrderService, Depends(get_order_service)],
) -> Response:
    """Cancel an order (`204`); raises `InvalidOrderState` (409) when in transit.

    `DELETE /v1/orders/{order_id}`. Calls `service.cancel_order()`. Missing orders
    give 404 (`OrderNotFound`). The handlers for both are in `errors.py`.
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

    `POST /v1/orders/{order_id}/shipments`. First checks that the order exists (`404`)
    and is in `CREATED` state (`409` if already shipped/cancelled). Calls
    `CourierGateway.book_shipment()` (`couriers.py`), which returns `502` if the
    partner courier fails, then saves the AWB and marks the order `SHIPPED`.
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
    """Fan out concurrent courier lookups returning `TrackingResponse` (`models.py`).

    `await gateway.get_tracking(order_id)` runs all partner HTTP calls concurrently
    via `asyncio.gather` without blocking Uvicorn's event loop.

    `GET /v1/orders/{order_id}/tracking`. `client` is the shared `httpx.AsyncClient`
    from `deps.py get_http_client`. The header `X-Partial-Result` says "true" when
    at least one courier failed.
    """
    # First make sure the order exists (raises OrderNotFound -> 404 if not).
    service.get_order(order_id)
    # `CourierGateway` (couriers.py) asks all couriers at the same time.
    gateway = CourierGateway(client)
    tracking_data = await gateway.get_tracking(order_id)

    response.headers["X-Partial-Result"] = str(tracking_data["partial"]).lower()
    return TrackingResponse(order_id=order_id, **tracking_data)


# `status_code=202` means "Accepted": we got the message and will process it later.
# `openapi_extra` only changes the docs (Swagger UI). We read the body by hand, so
# FastAPI cannot see the body model by itself; this shows it in /docs anyway.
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
    """Authenticate `X-Signature`, validate `WebhookEvent` (`models.py`), and process async.

    `openapi_extra` and `Header(alias="X-Signature")` expose both the header and
    JSON request body schema in Swagger UI (`/docs`) while preserving raw-byte HMAC
    verification before JSON deserialization (`401` before `422`).

    `POST /v1/webhooks/courier`. This is called by the courier, not by a user, so it
    uses the HMAC signature instead of the API key. `request` gives the raw body,
    `x_signature` is the `X-Signature` header, and `background_tasks` is a FastAPI
    helper that runs a function after the response has been sent.
    """
    # Check the signature on the raw body, then parse it into a `WebhookEvent`.
    event, _raw_body = await read_verified_webhook_event(
        request,
        signature_header=x_signature,
    )

    # Same event_id seen before: reply "duplicate" and do nothing more.
    if not service.reserve_webhook_event(event.event_id):
        return {"accepted": True, "duplicate": True}

    # Schedule the real work for after the response. FastAPI calls
    # `process_webhook_event(event, repository)` (see webhooks.py) in the background.
    background_tasks.add_task(process_webhook_event, event, repository)
    return {"accepted": True}


# Plug the protected `/v1` router group into the main FastAPI `app`.
# Because `router` was created with `prefix="/v1"` and `dependencies=[Depends(verify_api_key)]`,
# this registers `POST /v1/orders`, `GET /v1/orders/{order_id}`, `GET /v1/orders`,
# `DELETE /v1/orders/{order_id}`, and `GET /v1/orders/{order_id}/tracking` with API-key
# authentication, while leaving `/health`, `/ready`, and `/v1/webhooks/courier` outside it.
# Placed at the bottom so all `@router.*` routes are attached before registration.
app.include_router(router)
