"""
Milestone: M3 - Order Endpoints
Author: Ashish Srivastava
Date: 2026-12-12

Manages in-memory order storage (`StoredOrder` records inside `InMemoryOrderRepository`).

Encapsulating storage lookups, sequential `ORD-1001` ID generation, filtering,
pagination slicing, and cancellation state checks behind a dedicated repository
keeps HTTP routes clean and lets us swap memory storage for a database later
without changing endpoint handlers.
"""

from dataclasses import dataclass
from decimal import Decimal

from tracking_api.models import OrderCreate, OrderStatus


@dataclass
class StoredOrder:
    """Internal entity representing one persisted order inside repository memory.

      - Combines the validated `OrderCreate` payload (`models.py`) with server-owned
    metadata (`order_id`, `status`, `total`, `awb`, `shipment_in_transit`).


      - `@dataclass` removes `__init__`/`__repr__` boilerplate and keeps internal
    mutable persistence state strictly separate from public Pydantic API DTOs.
    """

    order_id: str
    order: OrderCreate
    status: OrderStatus
    total: Decimal
    awb: str = ""
    shipment_in_transit: bool = False

    def __post_init__(self) -> None:
        """Lifecycle hook run after `__init__` to default `awb` to `order_id`."""
        if not self.awb:
            self.awb = self.order_id


class InMemoryOrderRepository:
    """Repository class managing order storage, lookup, listing, and cancellation.

      - Stores `StoredOrder` objects in an in-memory dictionary keyed by `order_id`
    and handles creation, filtering, pagination, and cancellation state rules.


      - Follows the **Repository Pattern**: isolates data access mechanics from API
    routes so replacing memory storage with PostgreSQL later affects one class.
    """

    def __init__(self) -> None:
        """Initialize an empty order dictionary and starting ID counter (`1001`)."""
        self._orders: dict[str, StoredOrder] = {}
        self._next_order_number = 1001

    def create_order(self, order: OrderCreate) -> StoredOrder:
        """Persist a validated `OrderCreate` (`models.py`) and compute authoritative total.

        Parameters:
        - `order`: Validated `OrderCreate` schema from `models.py`.
        """
        order_id = f"ORD-{self._next_order_number}"
        self._next_order_number += 1

        # Compute total on the server using exact `Decimal` arithmetic.
        total = sum(
            (item.qty * item.unit_price for item in order.items),
            Decimal("0.00"),
        )

        stored_order = StoredOrder(
            order_id=order_id,
            order=order,
            status="CREATED",
            total=total,
        )
        self._orders[order_id] = stored_order
        return stored_order

    def get_order(self, order_id: str) -> StoredOrder:
        """Retrieve `StoredOrder` by `order_id`, or raise `KeyError` if missing."""
        if order_id not in self._orders:
            raise KeyError(f"Order {order_id} not found")
        return self._orders[order_id]

    def list_orders(
        self,
        status: str | None = None,
        limit: int = 10,
        offset: int = 0,
    ) -> tuple[list[StoredOrder], int]:
        """Return filtered/paginated orders alongside total match count (`X-Total-Count`).

        Parameters:
        - `status`: Optional order status string filter (`None` returns all).
        - `limit`: Max page size (`1..100`).
        - `offset`: Zero-based slice start index.
        """
        filtered_orders = list(self._orders.values())
        if status is not None:
            filtered_orders = [
                order for order in filtered_orders if order.status == status
            ]

        total_count = len(filtered_orders)
        paginated_orders = filtered_orders[offset : offset + limit]
        return paginated_orders, total_count

    def cancel_order(self, order_id: str) -> None:
        """Cancel an order unless its shipment is currently marked in transit."""
        order = self.get_order(order_id)
        if order.shipment_in_transit:
            raise ValueError("Cannot cancel an order with a shipment in transit.")
        order.status = "CANCELLED"
