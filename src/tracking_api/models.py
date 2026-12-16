"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

Defines all Pydantic request, response, tracking, and webhook schemas shared
across `main.py`, `services.py`, `repository.py`, and `webhooks.py`. Separates
public API contracts from internal `StoredOrder` state.
"""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

# --------------------------------------------------
# 1. ORDER INPUT & OUTPUT SCHEMAS
# --------------------------------------------------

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
    """Customer delivery address nested inside `OrderCreate` and `OrderResponse`.

    Enforces `line1`, `city`, and 6-digit Indian `pincode` validation rules.
    """

    line1: str = Field(min_length=3, max_length=120)
    city: str = Field(min_length=2)
    pincode: str = Field(pattern=r"^[1-9][0-9]{5}$")


class OrderItem(BaseModel):
    """Product line item validating `sku`, `qty` (`1..20`), and `unit_price`.

    Uses `Decimal` with 2 decimal places for exact monetary calculations inside
    `OrderCreate.validate_payment` and `repository.py`.
    """

    sku: str = Field(min_length=1)
    qty: int = Field(gt=0, le=20)
    unit_price: Decimal = Field(gt=0, decimal_places=2)


class OrderCreate(BaseModel):
    """Request schema for `POST /v1/orders` (`main.py create_order`).

    Validates customer contact details, nested `Address` and `OrderItem` lists,
    and cross-field COD payment rules via `validate_payment`.
    """

    customer_name: str = Field(min_length=2, max_length=60)
    phone: str = Field(pattern=r"^[6-9][0-9]{9}$")
    address: Address
    items: list[OrderItem] = Field(min_length=1)
    payment_mode: Literal["PREPAID", "COD"]
    cod_amount: Decimal | None = None

    @model_validator(mode="after")
    def validate_payment(self) -> "OrderCreate":
        """Verify `cod_amount` matches item total for COD and is absent for PREPAID.

        Runs automatically after field validation so Pydantic returns HTTP `422`
        when COD amounts diverge from the computed item sum.
        """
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
    """Compact public response returned by `POST /v1/orders` and `GET /v1/orders`.

    Keeps list payloads lightweight while hiding internal `StoredOrder` fields
    such as `shipment_in_transit` and `awb`.
    """

    # Keep OrderSummary compact so internal flags never leak
    order_id: str
    status: OrderStatus
    total: Decimal


class OrderResponse(BaseModel):
    """Detailed public order response returned by `GET /v1/orders/{order_id}`.

    Built by `main.py build_order_response` from `StoredOrder` (`repository.py`).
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


# --------------------------------------------------
# 2. TRACKING & WEBHOOK SCHEMAS
# --------------------------------------------------


class TrackingResult(BaseModel):
    """Normalized tracking response from one healthy courier partner.

    Populated from `CourierGateway.get_tracking` (`couriers.py`) results.
    """

    courier: str
    status: str
    last_update: str


class TrackingError(BaseModel):
    """Error entry capturing an individual courier timeout or HTTP failure.

    Allows `TrackingResponse` to surface partial-failure details without failing
    the entire tracking lookup.
    """

    courier: str
    reason: str


class TrackingResponse(BaseModel):
    """Aggregated multi-courier response returned by `GET /v1/orders/{order_id}/tracking`.

    Bundles successful `TrackingResult` items, failed `TrackingError` items, and
    the `partial` flag returned by `CourierGateway.get_tracking`.
    """

    order_id: str
    results: list[TrackingResult]
    errors: list[TrackingError]
    partial: bool


class WebhookEvent(BaseModel):
    """Signed courier payload validated at `POST /v1/webhooks/courier`.

    Parsed manually in `webhooks.py read_verified_webhook_event` after HMAC
    verification and passed to `process_webhook_event`.
    """

    event_id: str = Field(min_length=1)
    awb: str = Field(min_length=1)
    status: OrderStatus
    occurred_at: str = Field(min_length=1)


# --------------------------------------------------
# 3. SHIPMENT BOOKING SCHEMAS
# --------------------------------------------------

CourierName = Literal["swiftkart", "bluepost", "dashline"]


class ShipmentBookRequest(BaseModel):
    """Request body for `POST /v1/orders/{order_id}/shipments` selecting a courier."""

    courier: CourierName = "swiftkart"


class ShipmentBookResponse(BaseModel):
    """Response body returned (`201 Created`) after booking a courier shipment.

    Returned by `main.py book_order_shipment` with the assigned `awb` and
    `SHIPPED` status.
    """

    order_id: str
    courier: CourierName
    awb: str
    status: OrderStatus
