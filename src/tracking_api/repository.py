"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

In-memory storage layer (`InMemoryOrderRepository`) holding orders, order ID
generation (`ORD-1001`), webhook `event_id` deduplication, and state checks.
"""

from dataclasses import dataclass
from decimal import Decimal

from tracking_api.errors import InvalidOrderState, OrderNotFound
from tracking_api.models import OrderCreate, OrderStatus


@dataclass
class StoredOrder:
    """Internal entity representing one persisted order in memory."""

    order_id: str
    order: OrderCreate
    status: OrderStatus
    total: Decimal
    awb: str = ""
    shipment_in_transit: bool = False

    def __post_init__(self) -> None:
        """Default `awb` to `order_id` so webhook lookups match order IDs cleanly."""
        if not self.awb:
            self.awb = self.order_id


class InMemoryOrderRepository:
    """Dictionary-backed order store used through `OrderService` (`services.py`)."""

    def __init__(self) -> None:
        """Initialize order storage, sequential order ID counter, and seen events."""
        self._orders: dict[str, StoredOrder] = {}
        self._next_order_number = 1001
        self._processed_event_ids: set[str] = set()

    def create_order(self, order: OrderCreate) -> StoredOrder:
        """Persist a new `OrderCreate` (`models.py`) record with status `CREATED`."""
        order_id = f"ORD-{self._next_order_number}"
        self._next_order_number += 1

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
        """Return `StoredOrder` by `order_id` or raise `OrderNotFound` (`404`)."""
        if order_id not in self._orders:
            raise OrderNotFound(order_id)
        return self._orders[order_id]

    def list_orders(
        self,
        status: str | None = None,
        limit: int = 10,
        offset: int = 0,
    ) -> tuple[list[StoredOrder], int]:
        """Return paginated orders filtered by optional `status` and total count."""
        filtered = list(self._orders.values())
        if status is not None:
            filtered = [order for order in filtered if order.status == status]
        return filtered[offset : offset + limit], len(filtered)

    def cancel_order(self, order_id: str) -> None:
        """Cancel an order unless `shipment_in_transit` is True (`409`)."""
        order = self.get_order(order_id)
        if order.shipment_in_transit:
            raise InvalidOrderState(
                "Cannot cancel an order with a shipment in transit."
            )
        order.status = "CANCELLED"

    def ensure_bookable(self, order_id: str) -> StoredOrder:
        """Check that `order_id` exists (`404`) and is still in `CREATED` state (`409`)."""
        order = self.get_order(order_id)
        if order.status != "CREATED" or order.shipment_in_transit:
            raise InvalidOrderState(
                f"Cannot book shipment for order in status {order.status}."
            )
        return order

    def mark_shipped(self, order_id: str, awb: str) -> StoredOrder:
        """Attach courier `awb`, mark status `SHIPPED`, and lock against cancellation."""
        order = self.get_order(order_id)
        order.awb = awb
        order.status = "SHIPPED"
        order.shipment_in_transit = True
        return order

    def get_order_by_awb(self, awb: str) -> StoredOrder:
        """Find an order matching `awb` or `order_id`, else raise `OrderNotFound`."""
        for order in self._orders.values():
            if order.awb == awb or order.order_id == awb:
                return order
        raise OrderNotFound(awb)

    def reserve_webhook_event(self, event_id: str) -> bool:
        """Record `event_id` once and return False if it was already processed."""
        if event_id in self._processed_event_ids:
            return False
        self._processed_event_ids.add(event_id)
        return True

    def update_order_from_webhook(
        self,
        awb: str,
        new_status: OrderStatus,
    ) -> StoredOrder:
        """Update order status from a verified webhook (`WebhookEvent` in `models.py`)."""
        order = self.get_order_by_awb(awb)
        order.status = new_status
        order.shipment_in_transit = new_status in ("IN_TRANSIT", "OUT_FOR_DELIVERY")
        return order
