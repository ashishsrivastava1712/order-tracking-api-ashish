"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

Application service layer (`OrderService`) sitting between FastAPI route handlers
in `main.py` and `InMemoryOrderRepository` (`repository.py`). Keeps HTTP routing
decoupled from domain orchestration and storage details.
"""

from tracking_api.models import OrderCreate
from tracking_api.repository import InMemoryOrderRepository, StoredOrder


class OrderService:
    """Coordinates order lifecycle operations and webhook idempotency reservation.

    Instantiated per request by `deps.py get_order_service` and called by
    `main.py` route handlers to delegate domain operations to the repository.
    """

    def __init__(self, repository: InMemoryOrderRepository) -> None:
        """Store the injected `InMemoryOrderRepository` instance.

        Accepting the repository via constructor injection allows unit tests to
        swap storage without modifying route handlers.
        """
        self.repository = repository

    def create_order(self, order: OrderCreate) -> StoredOrder:
        """Create a new order validated by `OrderCreate` (`models.py`).

        Called by `main.py create_order`; delegates to `repository.create_order()`.
        """
        return self.repository.create_order(order)

    def get_order(self, order_id: str) -> StoredOrder:
        """Fetch `StoredOrder` by `order_id` or raise `OrderNotFound` (`404`).

        Called by `main.py get_order` and `get_order_tracking`; delegates to
        `repository.get_order()`.
        """
        return self.repository.get_order(order_id)

    def list_orders(
        self,
        status: str | None = None,
        limit: int = 10,
        offset: int = 0,
    ) -> tuple[list[StoredOrder], int]:
        """Return paginated orders and total matching count before slicing.

        Called by `main.py list_orders`; delegates to `repository.list_orders()` so
        the endpoint can populate `OrderSummary` items and `X-Total-Count`.
        """
        return self.repository.list_orders(
            status=status,
            limit=limit,
            offset=offset,
        )

    def cancel_order(self, order_id: str) -> None:
        """Cancel an eligible order using repository domain rules.

        Called by `main.py cancel_order`; delegates to `repository.cancel_order()`,
        which raises `OrderNotFound` (`404`) or `InvalidOrderState` (`409`).
        """
        self.repository.cancel_order(order_id)

    def ensure_bookable(self, order_id: str) -> StoredOrder:
        """Verify an order exists (`404`) and is eligible for courier booking (`409`).

        Called by `main.py book_order_shipment` before calling `CourierGateway` so
        invalid orders fail fast without making an upstream courier call.
        """
        return self.repository.ensure_bookable(order_id)

    def mark_shipped(self, order_id: str, awb: str) -> StoredOrder:
        """Save the booked courier AWB and transition the order to `SHIPPED`.

        Called by `main.py book_order_shipment` after `CourierGateway.book_shipment`
        succeeds; delegates to `repository.mark_shipped()`.
        """
        return self.repository.mark_shipped(order_id, awb)

    def reserve_webhook_event(self, event_id: str) -> bool:
        """Reserve `event_id` once so duplicate webhook deliveries are skipped.

        Called by `main.py receive_courier_webhook` before queuing `BackgroundTasks`;
        delegates to `repository.reserve_webhook_event()`.
        """
        return self.repository.reserve_webhook_event(event_id)
