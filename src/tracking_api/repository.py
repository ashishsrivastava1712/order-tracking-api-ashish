"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

In-memory storage layer (`InMemoryOrderRepository`) managing order records,
ID generation (`ORD-1001`), webhook `event_id` deduplication, and state guards.
Keeps domain invariants and storage isolated from FastAPI HTTP handlers.
"""

from dataclasses import dataclass
from decimal import Decimal

from tracking_api.errors import InvalidOrderState, OrderNotFound
from tracking_api.models import OrderCreate, OrderStatus

# --------------------------------------------------
# 1. INTERNAL DOMAIN ENTITY
# --------------------------------------------------


@dataclass
class StoredOrder:
    """Internal entity representing one persisted order in memory.

    Stores internal flags (`awb`, `shipment_in_transit`) that must not leak
    through public `OrderSummary` or `OrderResponse` schemas (`models.py`).
    """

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


# --------------------------------------------------
# 2. IN-MEMORY REPOSITORY
# --------------------------------------------------


class InMemoryOrderRepository:
    """Dictionary-backed order store used by `OrderService` and `webhooks.py`.

    Centralizes order persistence, sequential ID generation, and lifecycle rules
    so `OrderNotFound` and `InvalidOrderState` invariants hold across all callers.
    """

    def __init__(self) -> None:
        """Initialize order storage, sequential order ID counter, and seen events."""
        self._orders: dict[str, StoredOrder] = {}
        self._next_order_number = 1001
        self._processed_event_ids: set[str] = set()

    def create_order(self, order: OrderCreate) -> StoredOrder:
        """Persist a new `OrderCreate` (`models.py`) record with status `CREATED`.

        Called by `OrderService.create_order`. Computes exact `Decimal` order total
        from line items and assigns the next `ORD-XXXX` identifier.
        """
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
        """Return `StoredOrder` by `order_id` or raise `OrderNotFound` (`404`).

        Called by `OrderService.get_order` and internal state-transition methods.
        """
        if order_id not in self._orders:
            raise OrderNotFound(order_id)
        return self._orders[order_id]

    def list_orders(
        self,
        status: str | None = None,
        limit: int = 10,
        offset: int = 0,
    ) -> tuple[list[StoredOrder], int]:
        """Return paginated orders filtered by optional `status` and total count.

        Called by `OrderService.list_orders`. Returns the total filtered count before
        slicing so `main.py list_orders` can set `X-Total-Count`.
        """
        filtered = list(self._orders.values())
        if status is not None:
            filtered = [order for order in filtered if order.status == status]
        return filtered[offset : offset + limit], len(filtered)

    def cancel_order(self, order_id: str) -> None:
        """Cancel an order unless `shipment_in_transit` is True (`409`).

        Called by `OrderService.cancel_order`; raises `InvalidOrderState` when
        a parcel is already in transit to prevent conflicting cancellations.
        """
        order = self.get_order(order_id)
        if order.shipment_in_transit:
            raise InvalidOrderState(
                "Cannot cancel an order with a shipment in transit."
            )
        order.status = "CANCELLED"

    def ensure_bookable(self, order_id: str) -> StoredOrder:
        """Check that `order_id` exists (`404`) and is still in `CREATED` state (`409`).

        Called by `OrderService.ensure_bookable` before booking a courier shipment.
        """
        order = self.get_order(order_id)
        if order.status != "CREATED" or order.shipment_in_transit:
            raise InvalidOrderState(
                f"Cannot book shipment for order in status {order.status}."
            )
        return order

    def mark_shipped(self, order_id: str, awb: str) -> StoredOrder:
        """Attach courier `awb`, mark status `SHIPPED`, and lock against cancellation.

        Called by `OrderService.mark_shipped` after `CourierGateway.book_shipment`.
        """
        order = self.get_order(order_id)
        order.awb = awb
        order.status = "SHIPPED"
        order.shipment_in_transit = True
        return order

    def get_order_by_awb(self, awb: str) -> StoredOrder:
        """Find an order matching `awb` or `order_id`, else raise `OrderNotFound`.

        Called by `update_order_from_webhook` so both booked AWBs and fallback
        order IDs resolve cleanly.
        """
        for order in self._orders.values():
            if order.awb == awb or order.order_id == awb:
                return order
        raise OrderNotFound(awb)

    def reserve_webhook_event(self, event_id: str) -> bool:
        """Record `event_id` once and return False if it was already processed.

        Called by `OrderService.reserve_webhook_event` to enforce idempotent
        webhook handling when couriers retry deliveries.
        """
        if event_id in self._processed_event_ids:
            return False
        self._processed_event_ids.add(event_id)
        return True

    def update_order_from_webhook(
        self,
        awb: str,
        new_status: OrderStatus,
    ) -> StoredOrder:
        """Update order status from a verified webhook (`WebhookEvent` in `models.py`).

        Called by `webhooks.py process_webhook_event`; updates `shipment_in_transit`
        according to whether the parcel is actively moving.
        """
        order = self.get_order_by_awb(awb)
        order.status = new_status
        order.shipment_in_transit = new_status in ("IN_TRANSIT", "OUT_FOR_DELIVERY")
        return order
