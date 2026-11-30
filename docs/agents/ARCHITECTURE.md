# Architecture — Shopy

<!-- graffino-agentic:begin v1 -->
> How this repo is built, generated from the code at backfill and kept current by
> whoever changes the structure. The code wins: when this page is wrong, fix it.
<!-- graffino-agentic:end -->

> **Status 2026-11-29:** P0 skeleton exists (GH-1): Compose services, `GET /health`,
> an idle worker, an empty web shell, CI. P1a database layer (GH-3): async SQLAlchemy
> models for 11 tables in `backend/app/models/`, Alembic revision `0001` in
> `backend/migrations/`. P1b authentication and roles (GH-4): `/auth/*` and `GET /me`
> in `backend/app/api/`, the `/admin` router with its admin dependency,
> `backend/app/auth/` (Argon2id, JWT, refresh cookie, in-process rate limits, role
> dependencies), `backend/app/schemas/`, one error envelope in `backend/app/errors.py`,
> CORS to `APP_ORIGIN`. P1d admin product routes (GH-6): products and their variants
> on the `/admin` router (`backend/app/api/admin.py`), bodies and responses in
> `backend/app/schemas/catalog.py`. P2a reindex outbox, worker, chunking and
> embeddings (GH-13, 2026-11-26): `kb_chunks`, `reindex_outbox`, `usage_ledger`
> (revision `0002`), `backend/app/indexing/`, `backend/app/usage/`, the real worker
> in `backend/worker/` and `make reindex`. P2b hybrid search (GH-14, 2026-11-29):
> revision `0003` (text search configuration `romanian_unaccent`, generated
> `kb_chunks.tsv`, HNSW cosine index) and `backend/app/search/` (no route; P3 tools
> call it). P2c admin index routes (GH-15, 2026-11-29): `POST /admin/reindex`,
> `POST /admin/products/{id}/reindex` and `GET /admin/index-status` on the `/admin`
> router, the status read in `backend/app/indexing/status.py`. P3a agent backend
> (GH-20, 2026-11-29): revision `0004` (`conversations`, `messages`; LLM ledger
> operations), `backend/app/agent/` (`llm.py` Anthropic provider, `metered.py` caps and
> ledger rows, `texts.py`, `tools.py` the six read tools), `product_info_chunks` in
> `backend/app/search/`, `GET/PUT /me/preferences`. P3b agent turn (GH-21 core,
> 2026-11-29): `reply.py`, `guard.py`, `prompt.py`, `orchestrator.py` (`run_turn`) in
> `backend/app/agent/`, shipping constants in `backend/app/orders/pricing.py`; P3b-2
> (GH-26): `/ws/assistant` (`backend/app/api/assistant.py`, protocol v1, C-002),
> `backend/app/agent/conversation.py` (message rows), `GET /products/{id}` and
> `/images` (`backend/app/api/products.py`); the evals are GH-27. P4c cart and proposals
> (GH-35, 2026-11-30): revision `0007` (`carts`, `cart_items`, `order_proposals`,
> `proposal_items`, `product_variants.archived_at`), `backend/app/orders/` (`cart.py`,
> `proposals.py`, `canonical.py`, `pricing.py` totals), six cart and checkout tools,
> `ui.cart_updated` and `proposal.created`, variant archive on delete (Q-017). Everything else on
> this page is still the target from `shopy_brief.md` §5–§6, §11, §12. Update it as
> each phase lands.

## Overview
A React PWA (customer `/app`, admin `/admin`) talks to one FastAPI service over REST
and one WebSocket per assistant session. The API runs the agent (Claude Haiku with
tools), hybrid search, the order state machine, payments and cost control. A separate
worker keeps the search index current from an outbox table. One Postgres database
holds everything. Locally all runs in Docker Compose; production is Railway or Fly.io
(Q-011) with Neon, R2 and Resend.

```text
 iPhone Safari PWA / desktop browser
  ├─ VAD + MediaRecorder ──audio──┐
  ├─ text input ──────────────────┤  WebSocket /ws/assistant (C-002)
  ├─ Web Audio player ◄───────────┤
  ├─ WebAuthn (Face ID) ──REST────┤  REST + OpenAPI (C-001)
  ├─ Stripe Payment Element ──────┼──────────────► Stripe (test)
  └─ Admin area ──REST────────────┤                  │ webhook (C-004)
                                  ▼                  ▼
                          FastAPI api ◄──────────────┘
   ├─ voice: STT ─► OpenAI      TTS ─► Azure Speech
   ├─ agent orchestrator ─► Claude Haiku (tools, C-003) ─► Langfuse traces
   │     └─ output guard · cost ledger + caps
   ├─ hybrid search ─► OpenAI embeddings
   ├─ order state machine ─► Stripe · Resend/Mailpit
   └─ images ─► MinIO / R2
                                  │
                       Postgres 16 + pgvector + unaccent
                                  │ reindex_outbox (SKIP LOCKED)
                       worker ─► OpenAI embeddings ─► kb_chunks
```

## Parts
| Part | Path | Responsibility | Talks to |
|---|---|---|---|
| web | `web/` | PWA: assistant screen, cart, confirmation sheet, settings, admin. P3c (GH-23): `App.tsx` routes (`/login`, `/signup`, `/app`), `lib/auth/session.ts` (access token in memory, single-flight refresh), `lib/http.ts` (C-001 envelope), `lib/ws/` (C-002 client), `lib/assistant/reducer.ts`, `screens/`, `styles/tokens.css` | api (REST, WS), Stripe.js |
| api | `backend/app/` | REST, WebSocket, Stripe webhook, agent, search, orders; `main.py` (lifespan, CORS, routers), `errors.py` (C-001 envelope) | db, all external services |
| routers | `backend/app/api/` | REST routers: `auth.py`, `me.py`, `addresses.py` and `payment_methods.py` (`/me/addresses`, `/me/payment-methods`, GH-33), `webhooks.py` (`POST /webhooks/stripe`), `admin.py` (router-level admin dependency; products, variants, reindex and index status) | auth, schemas, db |
| schemas | `backend/app/schemas/` | Pydantic request and response bodies (PATTERN-006) | — |
| agent | `backend/app/agent/` | built (GH-20): `llm.py` (`LlmProvider`, Anthropic streaming provider keeping every content block), `metered.py` (`check_utterance_caps`, `metered_llm_stream`: config and cap checks, two ledger rows per call), `texts.py` (fixed texts), `tools.py` (C-003: six read tools, quoted-data results); built (GH-21): `reply.py` (`REPLY_FORMAT`, `AgentReply`: the structured final message), `guard.py` (pure output guard: ids, names and brands, amounts, stock), `prompt.py` (`SYSTEM_PROMPT`), `orchestrator.py` (`AgentSession`, `run_turn`: the bounded tool loop yielding turn events); built (GH-35): the cart, checkout-profile and `create_order_proposal` tools, the proposal summary sent verbatim; to come: confirmation classifier (P4) | LLM, search, usage |
| orders | `backend/app/orders/` | built (GH-21): `pricing.py` (shipping fee and free-shipping threshold in bani); built (GH-35): `pricing.py` (`price` → `Totals`), `cart.py` (one cart per conversation, lines, `CheckoutError`), `proposals.py` (`create_proposal`, `snapshot`, `recompute_hash`, `is_confirmable`, `expire_if_due`, `proposal_view`), `canonical.py` (RFC 8785, C-005); to come: confirmation and state transitions (P4d) | db, payments, mail |
| search | `backend/app/search/` | `hybrid_search` (no route; used by the P3 tools): `schemas.py` (`SearchQuery` input, `ProductHit` output), `embedding.py` (query normalization, per-session `QueryEmbeddingCache`, cost gate and ledger row), `service.py` (full-text and vector arms, RRF k = 60, filters, grouping, live variants), `product_info.py` (`product_info_chunks`: RRF inside one product) | db, embeddings, usage |
| indexing | `backend/app/indexing/` | `outbox.py` (enqueue one source or a full reindex, in the caller's transaction), `chunking.py` (pure chunk text rules and `content_hash`), `embeddings.py` (provider interface, OpenAI provider, vector checks), `status.py` (admin index status over products, chunks and outbox rows) | db, OpenAI embeddings |
| voice | `backend/app/voice/` | STT, TTS, sentence splitter, number normalizer | OpenAI, Azure |
| payments | `backend/app/payments/` | built (GH-33): `provider.py` (`PaymentsProvider`; `StripePaymentsProvider` on the `stripe` SDK in a thread: Customer, SetupIntent, card lookup, detach, `pm_card_visa` for the seed; `provider_from_env`: `sk_test_` only, `sk_live_` fails at startup; on `app.state.payments`), `webhooks.py` (signature check on the raw body, C-004); to come: PaymentIntents and refunds (P4d) | Stripe |
| auth | `backend/app/auth/` | passwords (Argon2id), tokens (JWT, refresh cookie), rate limits (in-process, one api process: Q-014), dependencies (current user, admin); built (GH-34): `webauthn.py` (relying party from env, checked at startup; py_webauthn registration options and verification, errors as one fixed `WebAuthnInvalid`); to come: the confirmation assertion (P4d) | db |
| usage | `backend/app/usage/` | `ledger.py`: daily cost cap, `PRICE_*` unit prices, cost estimate, the usage_ledger row, the per-user daily message cap and today's utterance count | db |
| worker | `backend/worker/` | `process.py` (claim one row with SKIP LOCKED, rebuild one source, cost gate, retries), `__main__.py` (the loop, signals, provider from env), `reindex_all.py` (`make reindex`) | db, indexing, usage |
| seed | `backend/seed/` | `catalog.json` (written once, D-023) and `users.json` (demo accounts), their Pydantic formats in `schema.py`, `validate_catalog.py` (CI), `seed.py` (`make seed`: inserts only what is missing, one transaction) | db |
| evals | `evals/` | real-LLM scenarios, manual | api / agent |

## Data flow
**Voice turn** (brief §9.1)
1. VAD detects end of speech → `audio.utterance` over the WebSocket.
2. STT (`language=ro`) → `transcript.final`.
3. Orchestrator runs the LLM with tools (max 6 calls) → structured reply.
4. Output guard checks products and numbers (PATTERN-004); one retry, then a safe reply.
5. Sentences are normalized and sent to TTS → `agent.audio.chunk` + `agent.text.delta`.

**Order** (brief §12)
1. Cart → `create_order_proposal` → snapshot, totals, `proposal_hash`, summary spoken verbatim.
2. Utterance → deterministic classifier → CLEAR_YES / CLEAR_NO / AMBIGUOUS (2 strikes → screen fallback).
3. WebAuthn challenge bound to the proposal hash → Face ID → server verifies.
4. One transaction: lock variants, revalidate price and stock, decrement stock, order PLACING.
5. PaymentIntent (idempotency key = proposal ID) → webhook → PLACED + email, or PAYMENT_FAILED + stock restored.

**Reindex** (brief §11)
1. Catalog change + outbox row in one transaction.
2. Worker claims the oldest due row (`FOR UPDATE SKIP LOCKED`) and holds it through one embedding call per source; it rebuilds that source's chunks, reuses vectors of unchanged hashes (no call), swaps chunks atomically, marks done. A missing source loses its chunks.
3. Before a paid call: model, key, price and the global daily cap (no call: the row stays pending, no attempt counted). After it: one `usage_ledger` row in its own transaction. Failures count an attempt in their own transaction; backoff 30 s × 2^(attempts−1), given up after 5.
4. The admin enqueues a full reindex or one product (with its reviews) through `/admin` (202, rows only) and reads the index status: per product, its indexed version against the current one and its pending or given-up rows (GH-15).

**Search** (brief §11, D-005; GH-14)
1. The query is normalized (NFC, trimmed, whitespace collapsed) and embedded: the caller's per-session cache first; else model, key, price and the daily cap are checked (a typed error, no call), one paid call, one `usage_ledger` row in its own transaction.
2. One REPEATABLE READ transaction with `hnsw.ef_search = 100` and a strict iterative scan: the full-text arm (terms OR-ed, `ts_rank_cd`) and the vector arm (cosine) each take their top 100 of the store's product and reviews chunks, unfiltered; RRF (k = 60) per chunk.
3. Then the filters (category, brand, one variant meeting price, stock and attributes together), grouping by product (best chunk's score, ties to the lower id, at most `limit`), and live product and variant fields.

**Metered LLM call** (GH-20; D-019, PATTERN-011; `app/agent/metered.py`)
1. Configuration: `LLM_MODEL`, `ANTHROPIC_API_KEY`, both `PRICE_ANTHROPIC_*` and the cap; a problem raises `LlmConfigError` (no call).
2. The global daily cap: reached → `LimitReached` with the fixed limit text; no call, no row. The per-user message cap is checked once per utterance (`check_utterance_caps`), not here.
3. One streaming call: text deltas as they arrive, then the result.
4. Two `usage_ledger` rows (`llm_input`, `llm_output`) committed in their own session before the result is yielded; on an error or an early close, from the last usage report (none reported: no rows). Never two pairs.

**Agent turn** (GH-21; D-010, D-018, C-003, PATTERN-004; `app/agent/orchestrator.py`)
1. `run_turn(session, utterance, turn_id=…, llm=…)`: messages = the session's earlier turns as plain text (user text, the text sent) + the utterance as a user message; the system prompt is a constant.
2. Each LLM call is a metered call with the same `SYSTEM_PROMPT`, `TOOLS` and `REPLY_FORMAT` (`output_config.format`); text deltas are dropped. The turn is append-only: assistant content goes back unchanged (thinking included), all tool results of a response in one user message (PATTERN-022).
3. Tool rounds: each `tool_use` block counts; up to 6 run in order (a `ToolRan` event each; product ids and folded results join the session's knowledge; prices and stock join this turn's facts; successful `show_images` are queued); calls beyond 6 get a `tool_call_limit` error; with 6 spent the next call keeps the tools under `tool_choice: none`.
4. A final attempt: `stop_reason` `refusal` (any call) or `refused: true` → the fixed refusal text; `max_tokens`, a `tool_use`, invalid JSON or schema → a violation; otherwise the guard (`guard.check_reply`) against the session's known ids and texts, the store catalog read fresh, this turn's prices and stock and the shipping constants.
5. A violation: WARNING log each, one regeneration with English feedback (tools still allowed within the budget); a second → ERROR log and the safe reply. At most 8 LLM calls per turn.
6. Events after the guard: `Speech`, then (only for a guarded reply) `ShowProducts` and the queued `ShowImages`, then `TurnEnd("completed")`; or `TurnEnd("limit")` (`LimitReached`, `CostCapReached`) or `TurnEnd("error")` (configuration, LLM, search or embedding error, logged). History grows only on a completed turn. Caps per utterance and message rows are the caller's (GH-26).

**Assistant socket** (GH-26; C-002, D-019, D-020; `app/api/assistant.py`)
1. `Origin` ≠ `APP_ORIGIN` → close 4403 before accept; `session.start {access_token}` within 10 s, else close 4401; one `conversations` row per session, `ended_at` on every close.
2. Each frame: ≤ 4 KB, `v` = 1, a strict Pydantic union (PATTERN-006); one turn at a time, run as a task (`turn.cancel` cancels it).
3. A turn: `check_utterance_caps`, the `user` row; at a cap the limit text (row + `limit.reached`); otherwise `run_turn` events → a `tool` row per call, the `assistant` row then `agent.text.delta`, `ui.show_products` (cards read fresh), `ui.show_images` (no URL); always one `agent.turn.done`. Row writes are shielded from a cancel.

## State and storage
| What | Where | Owner | Notes |
|---|---|---|---|
| Catalog, users, carts, proposals, orders, confirmations | Postgres | api | money in minor units (PATTERN-001); Alembic only |
| Chunks and embeddings | Postgres `kb_chunks` | worker | vector(1536) with an HNSW `vector_cosine_ops` index (pgvector defaults); `tsv` generated from `text` on `romanian_unaccent` (Postgres fills it); no prices or stock |
| Reindex jobs | Postgres `reindex_outbox` | api and seed write, worker consumes | done rows stay; duplicates allowed |
| Usage and cost | Postgres `usage_ledger` | worker and search (embeddings); `app/agent/metered.py` (`llm_input`, `llm_output`, GH-20) | EUR `numeric(12,8)` |
| Product images | MinIO (local) / R2 (prod) | api | by `storage_key` |
| Conversations | Postgres `conversations` | api: GH-21 writes them | schema 0004 (GH-20) |
| Transcripts | Postgres `messages` | api: GH-21 writes them | schema 0004 (GH-20); 90 days, no audio (D-020) |
| Card data | Stripe only | Stripe | we store ID, brand, last4, expiry (D-016) |
| LLM traces | Langfuse Cloud | api | not in Compose |

## Configuration
| Name | Where set | Used by | Notes |
|---|---|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | `.env` | Compose `db` | local only, not in brief §18 |
| `DATABASE_URL`, `JWT_SECRET`, `APP_ORIGIN` | `.env` | api, worker | `JWT_SECRET` ≥ 32 bytes or the api won't start; `APP_ORIGIN` required (the one CORS origin) |
| `ANTHROPIC_API_KEY`, `LLM_MODEL` | `.env` | agent | unset: no LLM call |
| `OPENAI_API_KEY`, `STT_MODEL`, `EMBEDDING_MODEL` | `.env` | voice, search, worker | |
| `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION`, `TTS_VOICE` | `.env` | voice | |
| `STRIPE_SECRET_KEY`, `STRIPE_PUBLISHABLE_KEY`, `STRIPE_WEBHOOK_SECRET` | `.env` | payments, web | test mode only |
| `S3_ENDPOINT`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_BUCKET` | `.env` | api; Compose `minio`, `minio-init` | access/secret key double as the local MinIO root user/password |
| `MAIL_PROVIDER`, `RESEND_API_KEY`, `MAIL_FROM`, `SMTP_HOST`, `SMTP_PORT` | `.env` | orders | |
| `WEBAUTHN_RP_ID`, `WEBAUTHN_RP_NAME`, `WEBAUTHN_ORIGIN` | `.env` | auth | tunnel host in dev |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` | `.env` | agent | |
| `DAILY_COST_CAP_EUR`, `USER_DAILY_MESSAGE_CAP`, `PRICE_*` | `.env` | usage, worker, agent | cap: 1 EUR per UTC day when unset (Q-013); `USER_DAILY_MESSAGE_CAP`: 100 utterances per user per UTC day when unset or empty, invalid fails closed; `PRICE_OPENAI_EMBEDDING_EUR_PER_1M_TOKENS` never defaulted: unset means no embedding call; `PRICE_ANTHROPIC_INPUT_EUR_PER_1M_TOKENS`, `PRICE_ANTHROPIC_OUTPUT_EUR_PER_1M_TOKENS` never defaulted: unset means no LLM call |
| `SEED_ADMIN_PASSWORD`, `SEED_CUSTOMER_PASSWORD` | `.env` | seed | |

## Build, deploy, runtime
Local: `docker compose up` (db, api, worker, web, minio + one-shot `minio-init` bucket
creation, mailpit; `docker-compose.yml`; the api runs `alembic upgrade head` before
uvicorn), then `make seed` (P1; it also enqueues a full reindex), and `make reindex`
for a database seeded before P2a; an HTTPS tunnel (e.g.
`cloudflared`) for the iPhone. Local S3 is the archived `bitnamilegacy/minio` image,
pinned (no web console); production uses R2. CI: GitHub Actions — `ci.yml` on every
push (backend ruff/mypy/catalog validator/pytest, web oxlint/typecheck/vitest, ledger lint, gitleaks)
and `team-checks.yml`. Production: api, worker and static web on
Railway or Fly.io; Neon, R2, Resend, Langfuse. Commands: AGENTS.md section 2; release:
section 5.

## Boundaries
- **LLM ↔ data:** the model only calls tools with IDs and quantities (PATTERN-002); every reply passes the output guard (D-010); tool results are quoted data (PATTERN-003).
- **Order placement:** only the confirmation endpoint after a clear yes and a WebAuthn assertion bound to the proposal hash (D-011, D-012, D-013).
- **Roles:** FastAPI dependencies on every route (PATTERN-007); the role is read from the DB on every request, never from the token.
- **Card data:** never reaches the server (D-016).
- **Budget:** every paid call through the cost ledger (D-019, PATTERN-011).
- **Browser:** untrusted text as plain text, strict CSP (PATTERN-009).
