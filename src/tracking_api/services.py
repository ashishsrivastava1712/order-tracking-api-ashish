"""
Milestone: M8 - Signed Webhooks and Background Processing
Author: Ashish Srivastava
Date: 2026-12-15

Provides `OrderService` as the business-logic facade between FastAPI route
handlers (`main.py`) and data persistence (`InMemoryOrderRepository`).

Separating HTTP concerns from order orchestration keeps endpoints thin and
makes business workflows easy to extend or unit-test without spinning up HTTP.

Right now the service mostly passes calls to the repository. It still has its own
file so that later rules (fraud checks, emails) have one clear home, and the
endpoints never need to change when the storage changes.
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

    It is built by `deps.py get_order_service` for each request.
    """

    def __init__(self, repository: InMemoryOrderRepository) -> None:
        """Store the injected `InMemoryOrderRepository` instance.

        The repository is passed in (not created here) so tests can give a fake one.
        """
        self.repository = repository

    def create_order(self, order: OrderCreate) -> StoredOrder:
        """Create a new order validated by `OrderCreate` (`models.py`).

        Called by `main.py create_order`. Calls `repository.create_order()`.
        """
        return self.repository.create_order(order)

    def get_order(self, order_id: str) -> StoredOrder:
        """Fetch full internal order record (`StoredOrder`) by `order_id`.

        Called by the get-order and tracking endpoints in `main.py`. The repository
        raises an error if the order does not exist.
        """
        return self.repository.get_order(order_id)

    def list_orders(
        self,
        status: str | None = None,
        limit: int = 10,
        offset: int = 0,
    ) -> tuple[list[StoredOrder], int]:
        """Return paginated orders and total matching count via the repository.

        `status` optionally filters by order status. `limit` is the page size and
        `offset` is how many items to skip. The second value of the tuple is the
        total count before paging, so clients can build page links.
        Called by `main.py list_orders`.
        """
        return self.repository.list_orders(
            status=status,
            limit=limit,
            offset=offset,
        )

    def cancel_order(self, order_id: str) -> None:
        """Cancel an eligible order using repository domain rules.

        Called by `main.py cancel_order`. Returns nothing; the repository raises an
        error if the order is missing or cannot be cancelled.
        """
        self.repository.cancel_order(order_id)

    def ensure_bookable(self, order_id: str) -> StoredOrder:
        """Verify an order exists (`404`) and is eligible for courier booking (`409`)."""
        return self.repository.ensure_bookable(order_id)

    def mark_shipped(self, order_id: str, awb: str) -> StoredOrder:
        """Save the booked courier AWB and mark the order `SHIPPED`."""
        return self.repository.mark_shipped(order_id, awb)

    def reserve_webhook_event(self, event_id: str) -> bool:
        """Reserve an inbound webhook `event_id` so duplicate deliveries are skipped.

        Couriers may send the same webhook twice. Returns True the first time an id
        is seen and False for repeats. Called by the webhook endpoint (`webhooks.py`
        / `main.py`) before it does any work.
        """
        return self.repository.reserve_webhook_event(event_id)
