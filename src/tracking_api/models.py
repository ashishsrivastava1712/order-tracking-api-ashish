"""
Milestone: M2 - Pydantic Models and Validation
Author: Ashish Srivastava
Date: 2026-12-12

Defines strict Pydantic v2 schemas (`Address`, `OrderItem`, `OrderCreate`)
acting as the API's validation boundary before business logic runs.

Inheriting from Pydantic `BaseModel` instructs FastAPI to parse incoming JSON,
enforce `Field(...)` constraints, convert decimal strings into exact `Decimal`
values, and reject invalid mobile numbers, PIN codes, or mismatched COD totals
with structured HTTP `422` errors before touching services or storage.
"""

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator


class Address(BaseModel):
    """Customer delivery address schema referenced inside `OrderCreate` (`models.py`).

      - Validates `line1` length, `city` length, and 6-digit Indian `pincode` regex.


      - Grouping address fields into a reusable nested sub-model keeps `OrderCreate`
    clean and lets Swagger UI display an explicit nested `address` JSON structure.
    """

    line1: str = Field(min_length=3, max_length=120)
    city: str = Field(min_length=2)
    # Regex ensures an Indian 6-digit PIN code that does not start with `0`.
    pincode: str = Field(pattern=r"^[1-9][0-9]{5}$")


class OrderItem(BaseModel):
    """Single SKU line item schema referenced inside `OrderCreate.items` (`models.py`).

      - Validates SKU non-empty text, quantity bounds (`1..20`), and currency price.


      - Using `Decimal` instead of `float` avoids binary floating-point rounding bugs
    (like `0.1 + 0.2 == 0.30000000000000004`) when summing order totals.
    """

    sku: str = Field(min_length=1)
    qty: int = Field(gt=0, le=20)
    unit_price: Decimal = Field(gt=0, decimal_places=2)


class OrderCreate(BaseModel):
    """Request body schema used by `POST /v1/orders` to validate new orders.

      - Combines customer identity, nested `Address` (`models.py`), `list[OrderItem]`
    (`models.py`), payment mode (`Literal["PREPAID", "COD"]`), and optional `cod_amount`.


      - Enforces cross-field business invariants at the API boundary so the service
    and repository layers only ever receive mathematically valid orders.
    """

    customer_name: str = Field(min_length=2, max_length=60)
    # Regex validates 10-digit Indian mobile numbers starting with 6, 7, 8, or 9.
    phone: str = Field(pattern=r"^[6-9][0-9]{9}$")
    # Refers to `Address` schema defined above in `models.py`.
    address: Address
    # Refers to `OrderItem` schema defined above in `models.py` (at least 1 item).
    items: list[OrderItem] = Field(min_length=1)
    # `Literal` restricts input strictly to exact allowed string constants.
    payment_mode: Literal["PREPAID", "COD"]
    cod_amount: Decimal | None = None

    @model_validator(mode="after")
    def validate_payment(self) -> "OrderCreate":
        """Cross-field validator executed after individual field checks succeed.


              - Runs on the populated `self` instance so multiple fields (`items`,
        `payment_mode`, and `cod_amount`) can be validated together consistently.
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
