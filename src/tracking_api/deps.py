"""
Milestone: M4 - Dependency Injection and API Key Security
Author: Ashish Srivastava
Date: 2026-12-13

Centralizes FastAPI dependency providers (`Depends`, `Security`) for the shared
repository, `OrderService` construction, and `X-API-Key` header authentication.

Declaring dependencies here prevents endpoints from instantiating storage or
duplicating API-key checks inside every route, while allowing clean test overrides.
"""

from typing import Annotated

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader

from tracking_api.config import settings
from tracking_api.repository import InMemoryOrderRepository
from tracking_api.services import OrderService

# Single shared repository instance preserved across HTTP requests in memory.
repository = InMemoryOrderRepository()

# OpenAPI security scheme enabling the top-right "Authorize" button in Swagger UI.
# `auto_error=False` lets `verify_api_key` raise HTTP 401 instead of FastAPI's default 403.
api_key_scheme = APIKeyHeader(name="X-API-Key", auto_error=False)


def get_repository() -> InMemoryOrderRepository:
    """FastAPI dependency returning the singleton `InMemoryOrderRepository`."""
    return repository


def get_order_service(
    repo: Annotated[InMemoryOrderRepository, Depends(get_repository)],
) -> OrderService:
    """Construct and inject `OrderService` using the shared repository dependency.

    Parameters:
    - `repo`: Resolved automatically by FastAPI via `Depends(get_repository)`.
    """
    return OrderService(repo)


def verify_api_key(
    x_api_key: Annotated[str | None, Security(api_key_scheme)],
) -> str:
    """Authenticate requests against `settings.parsed_api_keys` (`config.py`).

    Parameters:
    - `x_api_key`: Read from incoming `X-API-Key` header via `Security(api_key_scheme)`.
    """
    if not x_api_key or x_api_key not in settings.parsed_api_keys:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key.",
        )
    return x_api_key
