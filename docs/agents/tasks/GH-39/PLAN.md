# Plan — GH-39 Design: checkout screens (fast lane)

Design only. Branch `chore/checkout-design-GH-39`, PR #43. One builder. No blocking question.

## Approach
GH-22 method: one HTML file per DS- ID, token block copied verbatim from `web/src/styles/tokens.css`, states as labelled sections, 390 px and 1280 px frames, light/dark; input outlines `--color-text-muted`, `--color-border` dividers only; colour always with icon + text; 44 px targets; focus ring. English UI; Romanian content tagged "Example – from server".
1. DS-shopy-onboarding-passkey (new): default ("Set up Face ID", "Create passkey", "Not now"), registering, success, NotAllowedError, unsupported, server/network error, blocked-at-checkout variant.
2. DS-shopy-confirm-sheet (new; bottom sheet on phone, dialog on desktop): proposal (items, subtotal, shipping or Free ≥ 200 RON, total, card, address, verbatim summary, countdown), ambiguous (1 of 2), screen fallback, awaiting Face ID, placing, 3DS area, placed, payment failed, invalidated (what changed), expired, Face ID failed, long content; cancellation variant (GH-38).
3. Cart drawer under DS-shopy-assistant (`DS-shopy-assistant-cart.html`): cart button with count, drawer/sheet, empty/one/many/long, stepper, remove, totals, updating, error; "Ask the assistant to place the order"; missing address/card → Settings; missing passkey → onboarding.
4. DS-shopy-orders (new): list with status badges (Placing, Placed, Payment failed, Shipped, Cancelled), empty, loading, error, many.
5. DS-shopy-order-detail (new): items, totals, address, card, status timeline, delivery estimate placeholder (Q-002), per-status, "To cancel, ask the assistant", 404, loading.
6. DS-shopy-settings (update): input outlines fixed; addresses; cards with a marked Stripe Payment Element area; preferences; passkeys (last-passkey warning). Status approved → draft until reconfirmed.

## Verification
Scratchpad Playwright + system Chrome screenshots 390/1280 × light/dark (Q-009: scratchpad only, not committed), no horizontal scroll; contrast script incl. badges and scrim; label/name/dialog checks; registry YAML parses; ledger-lint.

## Assumptions
A1 cart drawer under DS-shopy-assistant; A2 cancellation variant in the confirm sheet; A3 no cancel button on orders (voice only); A4 "Not now" allowed, checkout blocked until a passkey; A5 currency in the English UI.

## Risks
Stripe Payment Element and 3DS only as marked placeholders; P4 event payloads not written yet (GH-40 matches the final ones); the cart drawer must fit the built assistant layout.

## Knowledge used
DESIGN.md guardrails and tokens (Q-008 answered); GH-22 mocks (precedent, for awareness); D-012, D-015, D-016 applied; D-013, D-014, D-017 inform states; PATTERN-009; D-021; Q-002 open.

## Gate B
Approved — 2026-11-30 — the user: "RON, not lei, it should be RON everywhere on the interface, now go on and build". Plan, assumptions and knowledge used approved as recommended; currency on the interface = RON (D-025).
