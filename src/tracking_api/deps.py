"""
Milestone: M6 - Async Courier Fan-out
Author: Ashish Srivastava
Date: 2026-12-14

Shared FastAPI dependency providers for repository access, `OrderService` wiring,
`X-API-Key` verification, and the pooled `httpx.AsyncClient`. Centralizing wiring
keeps route handlers in `main.py` concise and easy to override in tests.
"""

from typing import Annotated, cast

import httpx
from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader

from tracking_api.config import settings
from tracking_api.repository import InMemoryOrderRepository
from tracking_api.services import OrderService

# --------------------------------------------------
# 1. SHARED INSTANCES & SECURITY SCHEME
# --------------------------------------------------

# Module-level singleton keeps all in-memory orders shared across HTTP requests
repository = InMemoryOrderRepository()

# auto_error=False enables Swagger's Authorize button while letting verify_api_key return 401
api_key_scheme = APIKeyHeader(name="X-API-Key", auto_error=False)


# --------------------------------------------------
# 2. DEPENDENCY PROVIDERS
# --------------------------------------------------


def get_repository() -> InMemoryOrderRepository:
    """Return the singleton `InMemoryOrderRepository` instance.

    Called by `get_order_service` and `main.py receive_courier_webhook` so all
    routes and background tasks read and mutate the same in-memory store.
    """
    return repository


def get_order_service(
    repo: Annotated[InMemoryOrderRepository, Depends(get_repository)],
) -> OrderService:
    """Construct `OrderService` with the injected repository.

    Called by FastAPI `Depends` on `/v1/orders*` and `/v1/webhooks/courier` routes
    so endpoints stay decoupled from storage instantiation.
    """
    return OrderService(repo)


def verify_api_key(
    x_api_key: Annotated[str | None, Security(api_key_scheme)],
) -> str:
    """Validate `X-API-Key` against `settings.parsed_api_keys` (`config.py`).

    Attached to the `/v1` router in `main.py` to enforce authentication across all
    order and tracking routes, raising HTTP `401` when missing or invalid.
    """
    if not x_api_key or x_api_key not in settings.parsed_api_keys:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key.",
        )
    return x_api_key


def get_http_client(request: Request) -> httpx.AsyncClient:
    """Retrieve the shared `httpx.AsyncClient` stored on `app.state` at startup.

    Called by `main.py` tracking and shipment booking routes and passed into
    `CourierGateway` (`couriers.py`) to reuse one connection pool across requests.
    """
    # Stored on app.state during lifespan so sockets and TLS sessions are reused
    return cast(httpx.AsyncClient, request.app.state.http_client)
