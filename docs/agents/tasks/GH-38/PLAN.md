# GH-38 — Plan (fast lane) · Gate B approved 2026-12-01 (all recommended, A8 explicitly)

Size L, one builder, backend only. Stacked on GH-37. Manual-test path (`backend/app/payments/**`) → new MT- entry (real test-mode refund + Face ID cancellation).

## Approved choices
- A1 `order_proposals.order_id` nullable FK → orders ON DELETE RESTRICT, indexed; CHECK `(kind = 'cancellation') = (order_id IS NOT NULL)`. Model FK uses `use_alter=True` (orders ↔ order_proposals cycle).
- A2 Cancellation items: copy the order's `order_items` into `proposal_items` (variant_id, quantity, unit_price_minor; variant_version and stock_at_proposal from the live variant only to fill columns). Totals/address from the order. `payment_method_id` NULL (refund goes to the PaymentIntent).
- A3 Hash (C-005): same shape plus `"order_id": "<id>"` only on cancellations; order-proposal hashes byte-identical (existing vectors untouched).
- A4 Reuse §12.1 proposal states and `TRANSITIONS` unchanged: AWAITING_BIOMETRIC → PLACING at verify, PLACING → PLACED once refunded; refund error leaves it PLACING. No change to PROPOSAL_STATES, kind CHECK or TRANSITIONS.
- A5 `ORDER_STATES` + SHIPPED (test helper only), CANCELLING, CANCELLED. PLACED → CANCELLING inside verify transaction; CANCELLING → CANCELLED after successful refund.
- A6 `orders.cancelled_at`, `stripe_refund_id` (unique, nullable), `cancellation_emailed_at` — all nullable.
- A7 `create_cancellation_proposal(order_id)`: other user's → `not_found`; not PLACED → `order_not_cancellable`. Cancellation revalidation (clear yes, screen tap, verify) = order still PLACED, else INVALIDATED with `changes [{field:"order_status", was:"PLACED", now}]` and speech `CANCELLATION_REFUSED`. New proposal invalidates open ones in the conversation (existing GH-36 A5 behaviour).
- A8 Stock returned when the order reaches CANCELLED (like `mark_failed`). User confirmed.
- A9 Texts (texts.py, `lei()`):
  - `CANCELLATION_SUMMARY = "Anulez comanda #{order_id}: {lines}. Suma de {total} lei se returnează pe cardul {brand} care se termină în {last4}. Confirmi anularea?"` (lines as in the order summary, "N bucată/bucăți Nume")
  - `CANCELLATION_REFUSED = "Comanda #{order_id} nu mai poate fi anulată, pentru că nu mai este în starea plasată."`
  - `CANCELLATION_EMAIL_SUBJECT = "Comanda #{order_id} a fost anulată"`
  - body: "Bună, {full_name}!\n\nComanda ta #{order_id} a fost anulată. Suma de {total} lei a fost returnată pe cardul {brand} care se termină în {last4}.\n\nProduse:\n{lines}\n"
  - ambiguous / fallback / Face ID / no / expired texts reused.

## Approach
- New `app/orders/cancellation.py`: `create_cancellation_proposal` (lock order FOR UPDATE, owner + PLACED, invalidate open proposals, write `OrderProposal(kind="cancellation", order_id)`, items copied, hash via `snapshot(..., order_id=...)`), `cancellation_summary`, `order_changes`, `start_cancellation` (PLACED → CANCELLING), `refund(session, payments, order_id, proposal_id)` mirroring `pay` (no transaction open during Stripe; key `cancel-<proposal_id>`), `mark_cancelled` (lock, CANCELLING only, stock back, `cancelled_at`, `stripe_refund_id`, proposal PLACING → PLACED), `send_cancellation_email` (once via `cancellation_emailed_at`; MailError logged, not raised).
- `proposals.py`: `snapshot(..., order_id=None)` adds the key only when set; `recompute_hash` passes `proposal.order_id`; `proposal_view` adds `kind`, `order_id`.
- `confirmation.py`: `revalidate` and `confirm_proposal` branch on `proposal.kind`; `Outcome.kind`; `_invalidated_speech` handles `order_status`.
- `payments/provider.py`: `RefundInfo(id, status)`; `create_refund(*, payment_intent_id, idempotency_key, order_id)` on Protocol and Stripe (`client.v1.refunds.create`, in a thread, errors → `PaymentsError` without quoting Stripe). Export from `payments/__init__.py`.
- `tools.py`: `create_cancellation_proposal(order_id: Id)` (required), handler, errors from `CheckoutError`; reword `submit_confirmation_utterance` description to cover both kinds.
- `orchestrator.py`: `PROPOSAL_TOOLS = {"create_order_proposal", "create_cancellation_proposal"}` for the turn-ending branch (summary verbatim, `proposal.created`).
- `prompt.py`: to cancel, call `create_cancellation_proposal` (use `get_order_status` first if id unknown); never say an order was cancelled; answering rule applies to cancellations.
- `assistant.py`: `order_cancelled(order_id, status, total_minor)` event.
- `api/proposals.py` verify: on cancellation kind → refund instead of pay, then email, then `notify_user(order.cancelled)`. Response 200 `{proposal_id, status: "CANCELLED"|"CANCELLING", order_id, refund:{status}}`; refund error → 502 `payments_error`, order stays CANCELLING. 503 check stays first.
- Migration `0010_cancellation.py` (hand DDL, PATTERN-014/020): A1 + A6 columns, FK, index, kind CHECK, order status CHECK swap.
- `tests/stubs.py`: `StubPaymentsProvider.create_refund` (recorded, idempotent by key, optional failure).

## Approved test changes
1. `test_migrations.py` head `["0009"]` → `["0010"]`.
2-4. `test_schema.py`: add `order_proposals.order_id` (BIGINT, nullable), `orders.cancelled_at`, `stripe_refund_id`, `cancellation_emailed_at` to columns and nullable sets; FK `("order_proposals","order_id","orders"): RESTRICT`.
5. `test_tool_definitions.py`: append `create_cancellation_proposal` to NAMES; parametrize `("create_cancellation_proposal", {"order_id"}, ["order_id"])`.
6. ORDER_STATES gains SHIPPED, CANCELLING, CANCELLED.
Any other existing-assertion change: stop and report.

## Tests first (`tests/test_cancellation.py`)
1 tool on PLACED → kind cancellation, items/total, exact summary, hash = snapshot with order_id. 2 test 13: SHIPPED (set by SQL), PLACING, CANCELLED → `order_not_cancellable`; other user's → `not_found`. 3 WS: summary verbatim + `proposal.created` with kind and order_id. 4 classifier: yes → AWAITING_BIOMETRIC; no → CANCELLED proposal, order still PLACED; 2 ambiguous → SCREEN_FALLBACK. 5 shipped between yes and verify → INVALIDATED, 409 with order_status change, no refund. 6 Face ID bound to cancellation hash; changed hash → `proposal_hash_mismatch`. 7 success: one refund key `cancel-<pid>` with the order's PI; order CANCELLED, cancelled_at, stripe_refund_id; stock back; proposal PLACED; confirmation row holds assertion; one Romanian email with "lei"; `order.cancelled` pushed. 8 refund failure → 502, order CANCELLING, no email, no event. 9 existing hash vectors untouched. 10 late `payment_intent.succeeded` on CANCELLED order changes nothing.

## Ledger and docs
C-001, C-002 (`proposal.created.proposal` + kind, order_id; `order.cancelled {order_id, status, total_minor}`; `order_status` changes), C-003 (new tool; submit covers both kinds), C-005 (optional order_id) — approved. C-004 unchanged. CONTRACTS External Stripe: refunds built. docs/API.md examples. AGENTS.md §3 "P4f adds cancellation (GH-38)". New MT- entry. Optional candidate pattern: money moves "X-ING, commit, provider call, X-ED".

## Out of scope / observations
Admin SHIPPED (P6), UI, refund webhooks, partial refunds, cancelling PLACING/PAYMENT_FAILED, evals. Observations: refund failure leaves CANCELLING with no retry; cancellation email has no retry.
