# Plan — GH-35 P4c: Cart, checkout profile and order proposals (fast lane)

Size M. Branch `feat/cart-proposals-GH-35`, PR #45. One builder, tests first. No manual-test path, no MT-.

## Approach
1. Cart per conversation (brief §7, D-018): `ToolContext.conversation_id`; lazy cart; eval runner (no conversation) → `cart_unavailable`.
2. Pricing: `Totals`, `price(lines)`; shipping 1999 below 20000, 0 at/above; empty cart 0/0/0.
3. Tools (C-003): `add_to_cart`, `update_cart_item`, `remove_from_cart`, `view_cart`, `get_checkout_profile` (no phone), `create_order_proposal(address_id, payment_method_id)`; quantity 1–10; store and archive checks; `insufficient_stock`; quoted-data results with per-line and total amounts.
4. Proposal (`app/orders/proposals.py`): DB values only in one transaction; own address and card; line snapshot (unit_price_minor, variant_version, stock_at_proposal); address snapshot; `expires_at` = now (to the second) + 5 min; status PROPOSED; CHECK allows every §12.1 state; `expire_if_due`, `is_confirmable` for GH-36.
5. Canonical JSON (`app/orders/canonical.py`, no dependency): RFC 8785 over str/int/bool/None/list/dict, floats rejected; hex SHA-256 (C-005, Q-010).
6. Summary in `texts.py` (PATTERN-005), Romanian, amounts in "lei" (D-025 Romanian content): `Comanda ta: {lines}. Total: {total} lei. Plata cu cardul {Brand} care se termină în {last4}. Livrare la {full_name}, {street}, {city}, județul {county}, {postal_code}. Confirmi comanda?`
7. Orchestrator: a successful proposal ends the turn with the summary verbatim (no guard, like the refusal) then `ProposalCreated`; `_learn` allows every `*_minor` amount from cart/proposal results; product ids from cart lines; `CartUpdated` after a cart change.
8. WebSocket (C-002): `ui.cart_updated {cart}`, `proposal.created {proposal}` (no hash), read from the DB at send time; order delta, show_*, cart_updated, proposal.created, turn.done.
9. Q-017: `product_variants.archived_at`; a variant referenced by a proposal is archived on admin DELETE (hidden from search, get_product, /products, admin, worker, cart tools), otherwise hard delete; product DELETE with a referenced variant → 409 `product_referenced`; `cart_items` cascade, `proposal_items` restrict, `payment_method_id` SET NULL.
10. Prompt: a short Checkout section (brief §10.5).

## Tests
Test 3 (`test_pricing.py`), test 9 (`test_proposals.py`), hash (`test_canonical.py` RFC 8785 vectors, recompute from DB, any change changes the hash), snapshot and exact summary, tools never accept a price, test 16 (`test_checkout_isolation.py`), cart tools, guard (summary verbatim, cart totals allowed after view_cart, invented total rejected), WS event order, Q-017 admin and search, migration 0007 drift and constraints.

## Existing assertions that change (gate B)
`test_prompt.py::test_no_checkout_or_card_rules` → replaced by a test that the checkout rules are present. `test_tool_definitions.py` lists extended (6 tools, `quantity`).

## PROPOSALs
C-002 (two events), C-003 (six tools; proposal ends the turn verbatim), C-005 + Q-010 (RFC 8785, fields, in-repo encoder), Q-017 (archive referenced variants; 409 on product delete).

## Assumptions
A1 cart per conversation; A2 quantity 1–10; A3 empty cart 0; A4 summary lists items, quantities, total, card, address (no subtotal/shipping); A5 no cart in the eval runner; A6 earlier proposals not cancelled here; A7 archived variants hidden except in proposal history; A8 no phone in the checkout profile.

## Risks
Cancelled turn after a cart change sends no `ui.cart_updated`; canonical encoder correct only for its value set (type-guarded); GH-36 must treat archived variants as invalid; two PROPOSED proposals can coexist until GH-36.

## Knowledge used
D-010, D-014, D-018, D-021, D-024, D-025, PATTERN-001–008, PATTERN-012, C-002, C-003, C-005; candidates PATTERN-014, 017, 023 (awareness); brief §7, §10.2–§10.5, §12.1, §12.2, §12.6, §17 tests 3, 9, 16.

## Gate B
Approved — 2026-11-30 — the user: "yes". PROPOSALs C-002, C-003, C-005 + Q-010, Q-017 approved; the `test_no_checkout_or_card_rules` change approved; A1–A8 approved; knowledge used confirmed.
