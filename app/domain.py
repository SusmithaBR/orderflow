"""Pure business rules: order state machine and pricing. No I/O, so it is easy to unit test."""
from decimal import ROUND_HALF_UP, Decimal

# Allowed status transitions. Anything not listed is rejected.
TRANSITIONS: dict[str, set[str]] = {
    "CREATED": {"PAID", "CANCELLED"},
    "PAID": {"SHIPPED", "CANCELLED"},
    "SHIPPED": {"DELIVERED"},
    "DELIVERED": set(),
    "CANCELLED": set(),
}

# Orders in these states still hold reserved stock; cancelling them releases it.
RESERVING = {"CREATED", "PAID"}

GST_RATE = Decimal("0.18")
BULK_THRESHOLD = Decimal(10000)
BULK_DISCOUNT = Decimal("0.05")


class InvalidTransition(ValueError):
    pass


def check_transition(current: str, new: str) -> None:
    if current not in TRANSITIONS:
        raise InvalidTransition(f"unknown status {current}")
    if new not in TRANSITIONS[current]:
        raise InvalidTransition(f"cannot move order from {current} to {new}")


def order_total(lines: list[tuple[Decimal, int]]) -> Decimal:
    """Subtotal, 5% discount above Rs 10,000, then 18% GST; rounded to paise."""
    subtotal = sum((Decimal(price) * qty for price, qty in lines), Decimal(0))
    if subtotal > BULK_THRESHOLD:
        subtotal -= subtotal * BULK_DISCOUNT
    total = subtotal * (1 + GST_RATE)
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
