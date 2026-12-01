# STATE — Shopy

<!-- graffino-agentic:team:begin v1 -->
> What exists and what is in flight. **An index, not a narrative:** at most 150 lines,
> each table row at most 220 characters (`ledger-lint.py` checks both). Detail lives in the ticket folders and the ledger.
> Updated by every session that starts, pauses or finishes a ticket.
<!-- graffino-agentic:team:end -->

Updated 2026-11-30.

## The product
Shopy: a Romanian voice shopping assistant (iPhone PWA + admin) for one demo store.
P0 done (GH-1); P1a done (GH-3); P1b done (GH-4); P1c done (GH-5); P1d done (GH-6); P2 done (GH-13, GH-14, GH-15); P3a done (GH-20); P3 done (GH-20 to GH-27); P4 in flight: GH-33, GH-34, GH-39 done; GH-35 next, then GH-36 to GH-38, GH-40. Structure: `docs/agents/ARCHITECTURE.md`.

## In flight
| Ticket | Title | Status | Branch | PR | Folder |
|---|---|---|---|---|---|
| GH-40 | P4g: Checkout screens | 2026-12-01 | #49 |
| GH-38 | P4f: Cancellation by voice | 2026-12-01 | #48 |
| GH-37 | P4e: Placing, payment, email and order status | 2026-12-01 | #47 |
| GH-51 | P5a: Speech to text | in review | feat/speech-to-text-GH-51 | #54 | tasks/GH-51 |
| GH-52 | P5b+c: Voice replies and mic (covers GH-53) | building | feat/voice-GH-52 | #55 | tasks/GH-52 |
| GH-36 | P4d: Confirmation: classifier, state machine and the Face ID step | 2026-12-01 | #46 |


## Recently done (last 10)
| Ticket | Title | Done | PR |
|---|---|---|---|
| GH-35 | P4c: Cart, checkout profile and order proposals | 2026-12-01 | #45 |
| GH-39 | Design: checkout screens | 2026-11-30 | #43, #44 |
| GH-34 | P4b: Passkeys: WebAuthn registration | 2026-11-30 | #42 |
| GH-33 | P4a: Addresses, Stripe cards and the webhook endpoint | 2026-11-30 | #41 |
| GH-23 | P3c: Assistant screen with text input, plus sign up and log in | 2026-11-30 | #32 |
| GH-22 | Design: Sign up and Log in screens | 2026-11-30 | #31 |
| GH-21 | P3b: Agent turn, with GH-26 (WebSocket) and GH-27 (evals) | 2026-11-30 | #25, #29, #30 |
## Knowledge
- Ledger: 24 decisions (1 superseded) · 15 patterns (2 candidates) · 5 contracts · 16 open questions.
- Backfill: none (new repo, seeded from the brief on 2026-11-17).
