# GH-37 — Plan (fast lane) · Gate B approved 2026-12-01 (all recommended, incl. D-021 amendment)

Medium-large, one builder. No UI. Manual-test path (`backend/app/payments/**`) → MT-007.

## Approach
1. **Migration 0009** (PATTERN-014). `orders`: id bigint identity; user_id FK users CASCADE indexed; proposal_id FK order_proposals RESTRICT UNIQUE (test 14 backstop); status text CHECK IN ('PLACING','PLACED','PAYMENT_FAILED'); subtotal_minor, shipping_minor, total_minor >= 0; address_snapshot jsonb; payment_method_brand, payment_method_last4; stripe_payment_intent_id text UNIQUE nullable; confirmation_emailed_at, placed_at, created_at. `order_items`: id; order_id FK CASCADE; variant_id FK product_variants RESTRICT indexed; product_name_snapshot; quantity > 0; unit_price_minor >= 0; UNIQUE(order_id, variant_id).
2. **Placing inside `confirm_proposal`** (same transaction, after revalidate, before `transition(PLACING)`): decrement `variant.stock` per item (variants already locked FOR UPDATE by revalidate); insert Order (PLACING) + OrderItems from proposal_items, product names, card brand/last4. `Outcome.order_id`. Variant `version` unchanged (D-014, PATTERN-010).
3. **Payment in `confirm_verify` after the PLACING commit** (A2). `PaymentsProvider.create_payment_intent(*, amount_minor, customer_id, payment_method_id, idempotency_key, order_id) -> PaymentIntentInfo(id, status, client_secret)`. Stripe: currency `ron`, confirm=True, saved card, automatic_payment_methods {enabled, allow_redirects:"never"}, metadata {order_id, proposal_id}, request option idempotency_key=str(proposal_id); no off_session. `PaymentDeclined(PaymentsError)` for CardError. Store PI id, commit. Response 200 `{proposal_id, status, order_id, payment:{status, client_secret?}}` (client_secret only for requires_action; never over WS). Missing `app.state.payments` → 503 `payments_unavailable` before the challenge is consumed.
   - A3 decline at creation: PAYMENT_FAILED, stock restored, WS `order.payment_failed`, 200 with that status; later webhook a no-op.
   - A4 other Stripe error: order stays PLACING, 502 `payments_error`; never marked failed (Observation: reconciliation in P6).
4. **Webhook** (C-004), after signature check: `payment_intent.succeeded` / `payment_intent.payment_failed`; other types unchanged (ack, ignored). Find order by `metadata.order_id`, lock FOR UPDATE, act only while PLACING (replays no-op); fill PI id if NULL; unknown order → ack. Succeeded: order + proposal → PLACED (proposal via `transition`), placed_at, commit, then email. Failed: order + proposal → PAYMENT_FAILED, stock += qty (variants locked by id). WS push after commit. Shared functions in `app/orders/placing.py`: mark_placed, mark_failed, send_confirmation_email, order_view.
5. **Email** (A1, A5): new `app/mail/` (PATTERN-012): `MailProvider.send(to, subject, text)`; `SmtpMailProvider` (stdlib smtplib via asyncio.to_thread, no new dependency); `mail_from_env` (`MAIL_PROVIDER=smtp` → SMTP else None); `app.state.mail` in main.py. Romanian plain text, `ORDER_EMAIL_SUBJECT`/`ORDER_EMAIL_BODY` in texts.py, amounts via `lei()`: order number "#<id>" (A7), items, total, address, card last4, delivery estimate. `confirmation_emailed_at` set only after a successful send; send failure → webhook 500 so Stripe redelivers; no provider → skipped with a log, 200.
6. **Delivery estimate** (A6): constant `DELIVERY_ESTIMATE = "2–4 zile lucrătoare"` in placing.py, comment Q-002; never in a prompt.
7. **WS push** (A8): module-level registry in assistant.py user_id → live connections (register in `_start_session`, remove in `_shutdown`); `notify_user(user_id, event)` under each `send_lock`. `order.placed {v, order_id, status, total_minor}`, `order.payment_failed {v, order_id}`, no turn_id. Observation for Q-011 (multi-instance needs LISTEN/NOTIFY).
8. **Tool `get_order_status(order_id: int | None = None)`** (PATTERN-002/003): caller's latest or named order as quoted data, source `"order"`: `{order_id, status, items[{name, quantity, unit_price_minor}], subtotal_minor, shipping_minor, total_minor, delivery_estimate}`; errors not_found (also other user's), no_orders. Add `"order"` to `PRICED_SOURCES`.
9. **REST** `app/api/orders.py` under `/me` (ticket names, C-001 updated): `GET /me/orders` newest first `{id, status, total_minor, created_at, placed_at}`; `GET /me/orders/{id}` full view (items, address, card brand/last4, delivery estimate); other user's → 404.

## Approved test changes (gate B)
- `test_migrations.py`: head 0008 → 0009; add orders, order_items to tables.
- `test_schema.py`: additive registry entries for the two tables.
- `test_tool_definitions.py`: add `get_order_status` to NAMES and the argument table (`{order_id}`, required `[]`).
- `test_confirmation.py:586`: verify response becomes `{"proposal_id", "status": "PLACING", "order_id", "payment": {"status": "succeeded"}}` (approved assertion change).
- `test_confirmation.py` `http` fixture installs a `StubPaymentsProvider` on `app.state.payments`.
- `tests/stubs.py`: stub `create_payment_intent` returns the same PI for the same key, configurable status/decline; `StubMailProvider`. `conftest.py`: autouse guard failing on real `smtplib.SMTP` (PATTERN-019).

## Tests first
Verify success (order, items, stock down, one PI call with key str(pid), amount total, ron); test 14 (second verify 409, one order, one PI; direct double call same PI); 3DS requires_action → client_secret, stays PLACING; decline → PAYMENT_FAILED, stock restored, WS event; no provider → 503, challenge unused, AWAITING_BIOMETRIC; succeeded webhook → PLACED, placed_at, one email with all fields incl. "2–4 zile lucrătoare", emailed_at, WS only to owner, replay no second email; failed webhook → stock restored exactly once; email failure → 500, redelivery sends; get_order_status cases + guard accepts total; test 16 orders routes; migration up/down, drift.

## Ledger
- D-021 amended (approved at gate B): customer emails are Romanian, amounts in lei. Remove its Confirmed line per rule, then set `- **Confirmed:** 2026-12-01` (user confirmed).
- C-001, C-002, C-003, C-004 shape/evidence edits (approved).
- Candidate PATTERN-027: webhook state changes — lock row, act only from expected state, side effects after commit, tracked by timestamp.
- MT-007: real Stripe test-mode order via Stripe CLI: pm_card_visa succeeds + Mailpit email; 3DS card → requires_action; declined card restores stock.
- Q-002 note: also blocks DELIVERY_ESTIMATE. `.env.example`: MAIL_PROVIDER, MAIL_FROM placeholders. docs/API.md. AGENTS.md §3 line (P4e).

## Out of scope
Cancellation (GH-38), screens and 3DS UI (GH-40), admin order routes, production mail (P7).
