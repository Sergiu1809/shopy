# Plan — GH-33 P4a: Addresses, Stripe cards and the webhook endpoint (fast lane)

Size M. Branch `feat/payments-GH-33`, PR #41. One builder, tests first.

## Approach
1. `PaymentMethod` model (pm id unique, brand, last4 CHECK 4 digits, exp_month 1–12, exp_year, is_primary; one primary per user, partial unique index); migration `0005_payment_methods`.
2. `backend/app/payments/` (manual-test path → MT-005): `PaymentsProvider` Protocol (create_customer, create_setup_intent, retrieve_setup_intent_card, detach, attach_test_card, construct_event); `StripePaymentsProvider` on the official `stripe` SDK in `asyncio.to_thread`; errors without provider text; provider only for `sk_test_` keys, `sk_live_` fails at startup; `app.state.payments`.
3. Addresses: `GET/POST/PATCH/DELETE /me/addresses`, `POST /me/addresses/{id}/default`; first is default; deleting the default promotes the lowest id; others' ids → 404.
4. Cards: `POST /me/payment-methods/setup-intent` (Customer created once, row lock), **`POST /me/payment-methods {setup_intent_id}`** saves the card from Stripe's own data (succeeded, same Customer; idempotent), `GET` (no Stripe ids), `POST …/{id}/primary`, `DELETE` (detach first; 502 keeps the row). No provider → 503 `payments_unavailable`. No agent tool (D-016).
5. `POST /webhooks/stripe`: raw body + signature verified (400 `invalid_signature`), missing secret 503, valid events acknowledged and ignored (C-004).
6. Seed (Q-015): each customer gets a test Customer and `pm_card_visa`, only what is missing; skipped with a message without a test key.
7. Docs: API.md, ARCHITECTURE, Stripe external Evidence, AGENTS.md §3, Q-015, MT-005.

## Tests
Constraints; address CRUD and default; test 16 (addresses, cards, another Customer's SetupIntent); test 17 (422 parametrized); Customer created once; confirm saves/idempotent/unsucceeded 409; list hides Stripe ids; primary; delete detaches, promotes, 502 keeps row; 503 without provider; test 23 (missing, invalid, tampered, old timestamp, valid) with the real signature check and a synthetic secret; provider selection and the real-client guard; seed cards (add, rerun, existing users, skipped).

## PROPOSALs
- C-001: add `POST /me/payment-methods {setup_intent_id}` (not in brief §14). Approved at gate B; the builder edits C-001 Shape and Evidence.
- Q-015 answered as proposed (approved at gate B).

## Assumptions
A1 card saved by a confirm call, not the webhook; A2 first default/primary, promotion on delete, default only via `/default`; A3 address field limits (postal code 6 digits); A4 `sk_test_` only; A5 webhook status codes; A6 502 on Stripe failure; A7 409 for an unsucceeded SetupIntent; A8 every customer in users.json gets `pm_card_visa`; A9 sync SDK in a thread.

## Risks
Stripe SDK surface by major version (pinned at build); seed Stripe calls inside the DB transaction can orphan a test Customer (harmless); migration number shared with GH-34; card delete vs future proposals (P4c FK).

## Knowledge used
D-016, C-001 (+ PROPOSAL), C-004, PATTERN-006/007/008/012/013, PATTERN-014/015/019 (candidates, followed), Q-015, Q-014 (awareness), brief §7, §8, §13, §14, §16, §17, §18.

## Gate B
Approved — 2026-11-30 — the user: "RON, not lei, it should be RON everywhere on the interface, now go on and build". Plan, assumptions and knowledge used approved as recommended; currency on the interface = RON (D-025).
