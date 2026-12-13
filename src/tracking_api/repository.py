"""
Milestone: M5 - Domain Exceptions
Author: Ashish Srivastava
Date: 2026-12-13

Manages in-memory order persistence while enforcing domain rules with explicit
exceptions (`OrderNotFound`, `InvalidOrderState`).

Isolating storage mechanics and state-transition guards here ensures business
logic stays decoupled from FastAPI HTTP codes, while `errors.py` translates each
domain exception uniformly into HTTP `404` or `409`.
"""

from dataclasses import dataclass
from decimal import Decimal

from tracking_api.errors import InvalidOrderState, OrderNotFound
from tracking_api.models import OrderCreate, OrderStatus


@dataclass
class StoredOrder:
    """Internal entity representing one persisted order in memory.

      - Holds `OrderCreate` (`models.py`) data together with generated `order_id`,
    mutable lifecycle `status` (`OrderStatus`), `total`, and `shipment_in_transit`.


      - Keeps internal storage fields clean and separate from external Pydantic API models.
    """

    order_id: str
    order: OrderCreate
    status: OrderStatus
    total: Decimal
    awb: str = ""
    shipment_in_transit: bool = False

    def __post_init__(self) -> None:
        """Default air-waybill (`awb`) to `order_id` automatically after construction."""
        if not self.awb:
            self.awb = self.order_id


class InMemoryOrderRepository:
    """In-memory order repository raising domain-specific exceptions (`errors.py`).

      - Creates, retrieves, filters/paginates, and cancels orders while enforcing
    domain rules (`OrderNotFound` on missing IDs, `InvalidOrderState` on conflicts).


      - Decouples data storage and invariant enforcement from FastAPI HTTP routing.
    """

    def __init__(self) -> None:
        """Initialize an empty order storage map and sequential numeric counter."""
        self._orders: dict[str, StoredOrder] = {}
        self._next_order_number = 1001

    def create_order(self, order: OrderCreate) -> StoredOrder:
        """Create and persist a new order from `OrderCreate` (`models.py`)."""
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
        """Retrieve `StoredOrder` by `order_id` or raise `OrderNotFound` (`404`)."""
        if order_id not in self._orders:
            raise OrderNotFound(order_id)
        return self._orders[order_id]

    def list_orders(
        self,
        status: str | None = None,
        limit: int = 10,
        offset: int = 0,
    ) -> tuple[list[StoredOrder], int]:
        """Filter orders optionally by `status` and slice `[offset : offset + limit]`."""
        filtered_orders = list(self._orders.values())
        if status is not None:
            filtered_orders = [
                order for order in filtered_orders if order.status == status
            ]

        total_count = len(filtered_orders)
        paginated_orders = filtered_orders[offset : offset + limit]
        return paginated_orders, total_count

    def cancel_order(self, order_id: str) -> None:
        """Cancel an eligible order or raise `InvalidOrderState` (`409`) if in transit."""
        order = self.get_order(order_id)
        if order.shipment_in_transit:
            raise InvalidOrderState(
                "Cannot cancel an order with a shipment in transit."
            )
        order.status = "CANCELLED"
