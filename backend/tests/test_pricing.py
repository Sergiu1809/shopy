"""The pricing module, brief test 3 (GH-35; brief §12.2; PATTERN-001).

Shipping is 19,99 lei below a 200,00 lei subtotal and 0 at exactly 200,00 lei and
above; an empty cart costs nothing (A3). Pure: no database.
"""

from __future__ import annotations

import pytest

from app.orders.pricing import Totals, price


@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ([], Totals(0, 0, 0)),  # A3
        ([(19999, 1)], Totals(19999, 1999, 21998)),
        ([(1, 1)], Totals(1, 1999, 2000)),
        ([(20000, 1)], Totals(20000, 0, 20000)),  # exactly 200,00 lei: free
        ([(10000, 2)], Totals(20000, 0, 20000)),
        ([(9999, 2)], Totals(19998, 1999, 21997)),
        ([(9999, 1), (10001, 1)], Totals(20000, 0, 20000)),
        ([(24999, 3), (15000, 1)], Totals(89997, 0, 89997)),
        ([(0, 1)], Totals(0, 1999, 1999)),
    ],
)
def test_totals(lines: list[tuple[int, int]], expected: Totals) -> None:
    assert price(lines) == expected


def test_totals_are_integers() -> None:
    totals = price([(19999, 1)])

    for value in (totals.subtotal_minor, totals.shipping_minor, totals.total_minor):
        assert type(value) is int
