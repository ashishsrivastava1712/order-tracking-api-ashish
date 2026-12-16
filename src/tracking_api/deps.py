"""
Milestone: M6 - Async Courier Fan-out
Author: Ashish Srivastava
Date: 2026-12-14

Provides shared FastAPI dependency providers for repository access, `OrderService`
wiring, `X-API-Key` verification, and retrieving the pooled `httpx.AsyncClient`.

Putting wiring in one module keeps route signatures concise, powers Swagger UI's
Authorize lock via `APIKeyHeader`, and shares one async client across requests.

A "dependency" in FastAPI is a small function that prepares something an endpoint
needs. The endpoint lists it with `Depends(...)` and FastAPI calls it for each
request and passes in the result. This is called dependency injection. These
functions live here, away from `main.py`, so routes stay short and so tests can
swap a dependency for a fake one.
"""

from typing import Annotated, cast

import httpx
from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader

from tracking_api.config import settings
from tracking_api.repository import InMemoryOrderRepository
from tracking_api.services import OrderService

# Single shared repository instance preserved across HTTP requests in memory.
# It is created once when the module is imported. Because the data lives in memory,
# all requests see the same orders (and the data is lost when the app restarts).
repository = InMemoryOrderRepository()

# Enables the top-right "Authorize" button in Swagger UI while returning custom 401 on error.
# `APIKeyHeader` reads the `X-API-Key` header. `auto_error=False` means it will not
# reject the request itself; our own `verify_api_key` below decides and returns 401.
api_key_scheme = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_repository() -> InMemoryOrderRepository:
    """FastAPI dependency returning the singleton `InMemoryOrderRepository`.

    Used by `get_order_service` below (and by tests that want to replace the
    storage). Returning the same object each time keeps all orders in one place.
    """
    return repository


def get_order_service(
    repo: Annotated[InMemoryOrderRepository, Depends(get_repository)],
) -> OrderService:
    """FastAPI dependency constructing `OrderService` with injected `repo`.

    `Annotated[..., Depends(get_repository)]` tells FastAPI: "to get `repo`, call
    `get_repository` first". The endpoints in `main.py` depend on this function,
    so they never build the service by hand.
    """
    return OrderService(repo)


def verify_api_key(
    x_api_key: Annotated[str | None, Security(api_key_scheme)],
) -> str:
    """Validate `X-API-Key` request header against `settings.parsed_api_keys` (`config.py`).

    Parameters:
    - `x_api_key`: Extracted from `X-API-Key` header via `Security(api_key_scheme)`.

    This is the login check for protected endpoints. `main.py` adds it with
    `Depends(verify_api_key)`. If the key is missing or unknown we raise an
    HTTPException, which FastAPI sends to the client as HTTP 401 (Unauthorized).
    Otherwise the key is returned and the endpoint continues.
    """
    if not x_api_key or x_api_key not in settings.parsed_api_keys:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key.",
        )
    return x_api_key


def get_http_client(request: Request) -> httpx.AsyncClient:
    """FastAPI dependency retrieving the shared `httpx.AsyncClient` from `app.state`.

    Parameters:
    - `request`: FastAPI `Request` whose `.app.state.http_client` is initialized at startup.

    `httpx.AsyncClient` is the tool that makes outgoing HTTP calls without blocking.
    One client is created in the lifespan function of `main.py` and reused, because
    opening a new connection for every call is slow. The tracking endpoint passes
    this client on to `couriers.py`. `cast` only tells mypy the type; it does nothing
    at run time.
    """
    return cast(httpx.AsyncClient, request.app.state.http_client)
