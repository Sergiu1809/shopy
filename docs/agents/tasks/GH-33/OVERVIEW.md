---
ticket: GH-33
type: task
parent:
covers: []
delivered_in:
title: "P4a: Addresses, Stripe cards and the webhook endpoint"
status: in-progress
lane: fast
branch: feat/payments-GH-33
pr: https://github.com/Sergiu1809/shopy/pull/41
design_refs: []
summary: "P4a: Addresses, Stripe cards and the webhook endpoint"
created: 2026-11-30 11:30
updated: 2026-11-30 11:30
---

# GH-33 — P4a: Addresses, Stripe cards and the webhook endpoint

## Goal
P4 Checkout ticket. Ticket: https://github.com/Sergiu1809/shopy/issues/33

## Context brief 🧾
- **Acceptance criteria (approved, ticket text, created 2026-11-30 with the developer's OK):**
  Goal: A customer can save delivery addresses and cards so an order has somewhere to go and something to pay with. (brief §7, §13, §14, §16, §19 P4; D-016)
  
  Acceptance criteria:
  - Migration: payment_methods (user_id, stripe_payment_method_id, brand, last4, exp_month, exp_year, is_primary); users.stripe_customer_id used.
  - Addresses: GET/POST/PATCH/DELETE /me/addresses, one default per user.
  - Cards: POST /me/payment-methods/setup-intent (creates the Stripe Customer on first use, returns the client secret); the card is saved from the webhook or a confirm call; GET, set primary, DELETE (detaches in Stripe). Only token, brand, last4, expiry stored; never added by voice.
  - Payments provider interface with a Stripe test-mode implementation and a stub for CI (PATTERN-012).
  - POST /webhooks/stripe verifies the signature; unsigned or invalid events are rejected (test 23).
  - Seed (Q-015): each demo customer gets a test Customer and a test card when a Stripe test key is set; skipped with a clear message otherwise; inserts only what is missing.
  - Tests: test 16 (a customer cannot read another's addresses or cards), test 17 (422), test 23.
  
  Out of scope: the Settings screen (P4 UI ticket); orders and payment intents (P4d).
  Design: no UI.
  Open questions: Q-015 (answered by this ticket as proposed).
- **Constraints, where the code is, verify with:** filled by the planner.

## Resume here ⏯
**Gate C.** Built (4b7d3cf red, 572c6d0, 7122b48, 48dbb7b), reviewed once (pass). Developer merges PR #41; GH-34 (PR #42) is stacked on it. MT-005 is the developer's.

## Summary of work so far
- 2026-11-30 — Ticket created with the P4 set (GH-33 to GH-40); started in the fast lane with GH-33, GH-34 and GH-39 in parallel.

## Links
- Ticket: https://github.com/Sergiu1809/shopy/issues/33
- PR: https://github.com/Sergiu1809/shopy/pull/41
