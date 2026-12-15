"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

Provides `OrderService` as the business-logic facade between FastAPI route
handlers (`main.py`) and data persistence (`InMemoryOrderRepository`).

Separating HTTP concerns from order orchestration keeps endpoints thin and
makes business workflows easy to extend or unit-test without spinning up HTTP.
"""

from tracking_api.models import OrderCreate
from tracking_api.repository import InMemoryOrderRepository, StoredOrder


class OrderService:
    """Business-logic facade orchestrating customer order operations.

      - Exposes clean domain methods (`create_order`, `get_order`, `list_orders`,
    `cancel_order`) that coordinate operations against the injected repository.


      - Follows the **Service Layer Pattern**: prevents HTTP route handlers in
    `main.py` from tightly coupling to data-access code, making future workflows
    (like fraud checks or notifications) easy to add in one place.
    """

    def __init__(self, repository: InMemoryOrderRepository) -> None:
        """Store the injected `InMemoryOrderRepository` instance."""
        self.repository = repository

    def create_order(self, order: OrderCreate) -> StoredOrder:
        """Create a new order validated by `OrderCreate` (`models.py`)."""
        return self.repository.create_order(order)

    def get_order(self, order_id: str) -> StoredOrder:
        """Fetch full internal order record (`StoredOrder`) by `order_id`."""
        return self.repository.get_order(order_id)

    def list_orders(
        self,
        status: str | None = None,
        limit: int = 10,
        offset: int = 0,
    ) -> tuple[list[StoredOrder], int]:
        """Return paginated orders and total matching count via the repository."""
        return self.repository.list_orders(
            status=status,
            limit=limit,
            offset=offset,
        )

    def cancel_order(self, order_id: str) -> None:
        """Cancel an eligible order using repository domain rules."""
        self.repository.cancel_order(order_id)

    def reserve_webhook_event(self, event_id: str) -> bool:
        """Reserve an inbound webhook `event_id` so duplicate deliveries are skipped."""
        return self.repository.reserve_webhook_event(event_id)
