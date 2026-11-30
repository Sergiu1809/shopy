"""Order pricing in bani (PATTERN-001; brief §12.2, test 3; GH-35).

Shipping is 19,99 lei below a 200 lei subtotal and free from 200 lei; an empty cart
costs nothing (GH-35 A3). The output guard also allows the two constants as amounts
(GH-21 N3).
"""

from collections.abc import Iterable
from dataclasses import dataclass

# Shipping for an order under the free-shipping threshold: 19,99 lei.
SHIPPING_FEE_MINOR = 1999
# Orders of at least 200 lei ship free.
FREE_SHIPPING_THRESHOLD_MINOR = 20000


@dataclass(frozen=True)
class Totals:
    subtotal_minor: int
    shipping_minor: int
    total_minor: int


def price(lines: Iterable[tuple[int, int]]) -> Totals:
    """Totals of `(unit_price_minor, quantity)` lines; no line, no shipping."""
    listed = list(lines)
    subtotal = sum(unit * quantity for unit, quantity in listed)
    if not listed or subtotal >= FREE_SHIPPING_THRESHOLD_MINOR:
        shipping = 0
    else:
        shipping = SHIPPING_FEE_MINOR
    return Totals(subtotal, shipping, subtotal + shipping)
