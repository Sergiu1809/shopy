"""Shipping constants in bani (PATTERN-001; brief §12.2, the seed shipping policy).

The output guard allows them as amounts (GH-21 N3); P4 prices orders with them.
"""

# Shipping for an order under the free-shipping threshold: 19,99 lei.
SHIPPING_FEE_MINOR = 1999
# Orders of at least 200 lei ship free.
FREE_SHIPPING_THRESHOLD_MINOR = 20000
