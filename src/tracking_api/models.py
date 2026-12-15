"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

Defines all request, response, tracking, and webhook Pydantic schemas (`OrderCreate`,
`OrderSummary`, `OrderResponse`, `TrackingResponse`, `WebhookEvent`).

Separating input schemas from output schemas (`OrderSummary` for lists vs full
`OrderResponse` for detail lookups) keeps response shapes predictable, prevents
internal fields like `shipment_in_transit` from leaking, and aligns `OrderStatus`
literals cleanly across orders and webhooks.
"""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

# Canonical order lifecycle states shared across order responses and webhooks.
OrderStatus = Literal[
    "CREATED",
    "CANCELLED",
    "SHIPPED",
    "IN_TRANSIT",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "FAILED",
]


class Address(BaseModel):
    """Customer delivery address schema referenced inside `OrderCreate` and `OrderResponse`.

    - Enforces `line1`, `city`, and 6-digit Indian `pincode` validation rules.


    - Prevents repeating validation rules and keeps nested JSON output uniform.
    """

    line1: str = Field(min_length=3, max_length=120)
    city: str = Field(min_length=2)
    pincode: str = Field(pattern=r"^[1-9][0-9]{5}$")


class OrderItem(BaseModel):
    """Product line item schema used by `OrderCreate` and `OrderResponse` (`models.py`).

    - Validates `sku`, `qty` (`1..20`), and exact 2-decimal `unit_price`.


    - Guarantees positive quantities and exact `Decimal` monetary calculations.
    """

    sku: str = Field(min_length=1)
    qty: int = Field(gt=0, le=20)
    unit_price: Decimal = Field(gt=0, decimal_places=2)


class OrderCreate(BaseModel):
    """Request schema for `POST /v1/orders` validating customer, items, and payment.

      - Parses incoming order JSON, validates nested `Address` and `OrderItem`
    models from `models.py`, and verifies COD totals via `@model_validator`.


      - Centralizes order input contracts so route handlers never parse raw dicts.
    """

    customer_name: str = Field(min_length=2, max_length=60)
    phone: str = Field(pattern=r"^[6-9][0-9]{9}$")
    # Uses nested `Address` model from `models.py`.
    address: Address
    # Uses nested `OrderItem` model from `models.py`.
    items: list[OrderItem] = Field(min_length=1)
    payment_mode: Literal["PREPAID", "COD"]
    cod_amount: Decimal | None = None

    @model_validator(mode="after")
    def validate_payment(self) -> "OrderCreate":
        """Verify COD amount matches item total, and reject COD on PREPAID orders."""
        total = sum(
            (item.qty * item.unit_price for item in self.items),
            Decimal("0.00"),
        )

        if self.payment_mode == "COD":
            if self.cod_amount is None:
                raise ValueError("COD amount is required for COD orders.")
            if self.cod_amount != total:
                raise ValueError("COD amount must equal the total order amount.")
        elif self.cod_amount is not None:
            raise ValueError("COD amount must not be provided for PREPAID orders.")

        return self


class OrderSummary(BaseModel):
    """Compact public response model returned by `POST /v1/orders` and `GET /v1/orders`.

      - Exposes only `order_id`, `status` (`OrderStatus`), and computed `total`.


      - List endpoints stay lightweight and avoid leaking internal fields like
    `shipment_in_transit` or redundant payload details across large result sets.
    """

    order_id: str
    status: OrderStatus
    total: Decimal


class OrderResponse(BaseModel):
    """Detailed public response model returned by `GET /v1/orders/{order_id}`.

      - Serializes full customer, `Address`, `OrderItem` list, payment details,
    `status` (`OrderStatus` from `models.py`), and `total`.


      - Separates the internal `StoredOrder` dataclass (`repository.py`) from the
    public API response contract and populates complete Swagger UI schemas.
    """

    order_id: str
    customer_name: str
    phone: str
    address: Address
    items: list[OrderItem]
    payment_mode: Literal["PREPAID", "COD"]
    cod_amount: Decimal | None
    status: OrderStatus
    total: Decimal


class TrackingResult(BaseModel):
    """Response model for a single healthy courier tracking lookup (`models.py`).

      - Holds normalized `courier` name, current shipment `status`, and `last_update`.


      - Ensures every partner courier payload (SwiftKart, BluePost, DashLine) is
    validated into a uniform response structure inside `TrackingResponse`.
    """

    courier: str
    status: str
    last_update: str


class TrackingError(BaseModel):
    """Error item model capturing an individual courier timeout or HTTP failure.

      - Records which `courier` failed and the human-readable `reason`.


      - Supports graceful degradation (partial results) so one down courier never
    breaks tracking results from the other healthy couriers.
    """

    courier: str
    reason: str


class TrackingResponse(BaseModel):
    """Aggregated response schema returned by `GET /v1/orders/{order_id}/tracking`.

      - Bundles `order_id`, successful `results` (`list[TrackingResult]`), failed
    `errors` (`list[TrackingError]`), and a `partial` boolean flag.


      - Gives callers and Swagger UI a single predictable contract for multi-courier
    fan-out results, clearly indicating whether data is complete or partial.
    """

    order_id: str
    # Uses `TrackingResult` model defined above in `models.py`.
    results: list[TrackingResult]
    # Uses `TrackingError` model defined above in `models.py`.
    errors: list[TrackingError]
    partial: bool


class WebhookEvent(BaseModel):
    """Pydantic schema validating signed courier payloads at `POST /v1/webhooks/courier`.

      - Validates non-empty `event_id` (for idempotency), `awb` identifier,
    `status` (`OrderStatus` from `models.py`), and `occurred_at` timestamp.


      - Ensures webhook updates only carry valid `OrderStatus` values matching
    `OrderSummary` and `OrderResponse`, preventing downstream serialization errors.
    """

    event_id: str = Field(min_length=1)
    awb: str = Field(min_length=1)
    status: OrderStatus
    occurred_at: str = Field(min_length=1)
