# STATE — Shopy

<!-- graffino-agentic:team:begin v1 -->
> What exists and what is in flight. **An index, not a narrative:** at most 150 lines,
> each table row at most 220 characters (`ledger-lint.py` checks both). Detail lives in the ticket folders and the ledger.
> Updated by every session that starts, pauses or finishes a ticket.
<!-- graffino-agentic:team:end -->

Updated 2026-11-30.

## The product
Shopy: a Romanian voice shopping assistant (iPhone PWA + admin) for one demo store.
P0 done (GH-1); P1a done (GH-3); P1b done (GH-4); P1c done (GH-5); P1d done (GH-6); P2 done (GH-13, GH-14, GH-15); P3a done (GH-20); P3b done (GH-21, GH-26, GH-27); P3 done (GH-22, GH-23); P4 in flight: GH-33 to GH-40. Structure: `docs/agents/ARCHITECTURE.md`.

## In flight
| Ticket | Title | Status | Branch | PR | Folder |
|---|---|---|---|---|---|
| GH-23 | P3c: Assistant screen with text input, plus sign up and log in | 2026-11-30 | #32 |
| GH-33 | P4a: Addresses, Stripe cards and the webhook endpoint | fast lane: plan next | feat/payments-GH-33 | #41 | docs/agents/tasks/GH-33/ |
| GH-34 | P4b: Passkeys: WebAuthn registration | fast lane: plan next | feat/passkeys-GH-34 | #42 | docs/agents/tasks/GH-34/ |
| GH-39 | Design: checkout screens | fast lane: plan next | chore/checkout-design-GH-39 | #43 | docs/agents/tasks/GH-39/ |

## Recently done (last 10)
| Ticket | Title | Done | PR |
|---|---|---|---|
| GH-22 | Design: Sign up and Log in screens | 2026-11-30 | #31 |
| GH-21 | P3b: Agent turn, with GH-26 (WebSocket) and GH-27 (evals) | 2026-11-30 | #25, #29, #30 |
| GH-20 | P3a: Agent backend: conversations, LLM provider, read tools and caps | 2026-11-29 | #24 |
| GH-15 | P2c: Admin index status and reindex | 2026-11-29 | #19 |
| GH-14 | P2b: Hybrid search | 2026-11-29 | #17 |
| GH-13 | P2a: Reindex outbox, worker, chunking and embeddings | 2026-11-29 | #16 |
| GH-6 | P1d: Admin product CRUD API | 2026-11-26 | #12 |
| GH-5 | P1c: Catalog and seed | 2026-11-26 | #11 |
| GH-8 | Design: phone mockups, Assistant home and Settings | 2026-11-19 | #9 |

## Knowledge
- Ledger: 24 decisions (1 superseded) · 15 patterns (2 candidates) · 5 contracts · 16 open questions.
- Backfill: none (new repo, seeded from the brief on 2026-11-17).
