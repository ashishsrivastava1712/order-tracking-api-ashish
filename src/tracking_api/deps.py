"""
Milestone: M6 - Async Courier Fan-out
Author: Ashish Srivastava
Date: 2026-12-14

Provides shared FastAPI dependency providers for repository access, `OrderService`
wiring, `X-API-Key` verification, and retrieving the pooled `httpx.AsyncClient`.

Putting wiring in one module keeps route signatures concise, powers Swagger UI's
Authorize lock via `APIKeyHeader`, and shares one async client across requests.
"""

from typing import Annotated, cast

import httpx
from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader

from tracking_api.config import settings
from tracking_api.repository import InMemoryOrderRepository
from tracking_api.services import OrderService

# Single shared repository instance preserved across HTTP requests in memory.
repository = InMemoryOrderRepository()

# Enables the top-right "Authorize" button in Swagger UI while returning custom 401 on error.
api_key_scheme = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_repository() -> InMemoryOrderRepository:
    """FastAPI dependency returning the singleton `InMemoryOrderRepository`."""
    return repository


def get_order_service(
    repo: Annotated[InMemoryOrderRepository, Depends(get_repository)],
) -> OrderService:
    """FastAPI dependency constructing `OrderService` with injected `repo`."""
    return OrderService(repo)


def verify_api_key(
    x_api_key: Annotated[str | None, Security(api_key_scheme)],
) -> str:
    """Validate `X-API-Key` request header against `settings.parsed_api_keys` (`config.py`).

    Parameters:
    - `x_api_key`: Extracted from `X-API-Key` header via `Security(api_key_scheme)`.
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
    """
    return cast(httpx.AsyncClient, request.app.state.http_client)
