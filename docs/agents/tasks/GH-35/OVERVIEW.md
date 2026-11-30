---
ticket: GH-35
type: task
parent:
covers: []
delivered_in:
title: "P4c: Cart, checkout profile and order proposals"
status: in-progress
lane: fast
branch: feat/cart-proposals-GH-35
pr: https://github.com/Sergiu1809/shopy/pull/45
design_refs: []
summary: "P4c: Cart, checkout profile and order proposals"
created: 2026-11-30 16:20
updated: 2026-11-30 16:20
---

# GH-35 — P4c: Cart, checkout profile and order proposals

## Goal
P4 Checkout ticket. Ticket: https://github.com/Sergiu1809/shopy/issues/35

## Context brief 🧾
- **Acceptance criteria (approved, ticket text):**
  Goal: The assistant can build a cart and turn it into an exact, priced proposal. (brief §7, §10.2, §12.2; D-010, PATTERN-001, C-003, C-005)
  
  Acceptance criteria:
  - Migration: carts, cart_items, order_proposals (status, ambiguous_count, snapshot, proposal_hash, summary_text, expires_at), proposal_items (unit_price_minor, variant_version, stock_at_proposal).
  - Variant deletes once referenced (Q-017): answered at planning; recommended archive (soft delete) for referenced variants.
  - Tools: add_to_cart, update_cart_item, remove_from_cart, view_cart, get_checkout_profile, create_order_proposal (IDs and quantities only, PATTERN-002).
  - Pricing module: subtotal, shipping 1999 below 20000 and 0 at 20000 and above, total (test 3).
  - Proposal: DB values only; summary_text a deterministic Romanian template (items, quantities, total, card brand + last4, address); proposal_hash = SHA-256 of canonical JSON (Q-010: RFC 8785 as proposed); expires_at = created + 5 min (test 9).
  - WebSocket: ui.cart_updated and proposal.created events (C-002 payloads in docs/API.md).
  - Tests: test 3, test 9; tools never accept a price; test 16 for carts.
  
  Out of scope: confirmation and payment (P4d, P4e).
  Design: no UI (cart drawer in the P4 UI ticket).
  Open questions: Q-010, Q-017.
- **Constraints, where the code is, verify with:** filled by the planner.

## Resume here ⏯
**Gate C.** Built (2e8b8bc red, ed83827, 0716200, d3dbfc0 summary wording), reviewed once (pass). Developer merges #45; then GH-36 (confirmation).

## Summary of work so far
- 2026-11-30 — Started in the fast lane after GH-33, GH-34 and GH-39 merged.

## Links
- Ticket: https://github.com/Sergiu1809/shopy/issues/35
- PR: https://github.com/Sergiu1809/shopy/pull/45
