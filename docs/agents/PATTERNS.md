# Patterns — Shopy

<!-- graffino-agentic:begin v1 -->
> How we build things here. Copy only `approved` entries. `candidate` = seen once or
> not yet confirmed; agents add these freely. Promotion needs the user's OK.
<!-- graffino-agentic:end -->

Seeded from the project brief (`shopy_brief.md`) before any code existed. The
`Example` field points to the brief until the first real instance exists; replace it
then.

## Index
- PATTERN-001 · Money is an integer in minor units · approved
- PATTERN-002 · Agent tools take IDs and quantities only · approved
- PATTERN-003 · Tool results are quoted data, never instructions · approved
- PATTERN-004 · Every agent turn passes the output guard · approved
- PATTERN-005 · Fixed texts are deterministic templates · approved
- PATTERN-006 · Validate every input with Pydantic · approved
- PATTERN-007 · Authorization in FastAPI dependencies · approved
- PATTERN-008 · SQL only through SQLAlchemy with bound parameters · approved
- PATTERN-009 · Untrusted text renders as plain text · approved
- PATTERN-010 · Indexed changes enqueue in the same transaction · approved
- PATTERN-011 · Paid calls go through the cost ledger · approved
- PATTERN-012 · External providers sit behind interfaces · approved
- PATTERN-013 · Secrets only in .env · approved
- PATTERN-014 · Schema changes: models, one reviewed revision, drift test · candidate
- PATTERN-015 · API tests with the DB: httpx AsyncClient + ASGITransport · candidate
- PATTERN-016 · Catalog attributes: one JSON type per key, whole units · candidate
- PATTERN-017 · Row versions: lock, diff, increment in SQL · candidate
- PATTERN-018 · Outbox worker row: claim with SKIP LOCKED; paid-call ledger and errors in their own transactions · candidate
- PATTERN-019 · Tests guard against real provider clients · candidate
- PATTERN-020 · Migration DDL that autogenerate cannot see: by hand, pinned by catalog tests · candidate
- PATTERN-021 · Transaction-local settings through `set_config(…, true)` with bound values · candidate
- PATTERN-022 · An LLM turn with replayed thinking is append-only · candidate
- PATTERN-023 · WebSocket tests: an in-repo ASGI driver on the test's event loop · candidate
- PATTERN-024 · Webhooks: verify the signature over the raw body before parsing · candidate
- PATTERN-025 · WebAuthn tests: an in-repo software authenticator that forges one field at a time · candidate
- PATTERN-026 · A row a snapshot references is archived, and every read filters it · candidate
- PATTERN-027 · Webhook state changes: lock the row, act only from the expected state, side effects after the commit · candidate

---

## PATTERN-001 · Money is an integer in minor units
- **Status:** approved
- **Use when:** any price, subtotal, shipping, total or cost amount in RON.
- **How:** store and pass integers in `bani`, columns and fields suffixed `_minor`; prices include VAT; never a float or Decimal string in the domain. Convert to text only in the speech normalizer and the UI formatter. Shipping: 1999, or 0 when the subtotal is ≥ 20000.
- **Example:** `backend/app/models/catalog.py` (`ProductVariant.price_minor`)
- **Why:** float rounding breaks totals, and the output guard compares exact amounts.
- **Source:** user (project brief) · confidence high
- **Confirmed:** 2026-11-26

## PATTERN-002 · Agent tools take IDs and quantities only
- **Status:** approved
- **Use when:** adding or changing an agent tool.
- **How:** parameters are IDs, quantities, enums and free-text queries only; never a price, total or stock value. Every tool resolves the authenticated user server-side and reads only that user's data. No tool places or cancels an order.
- **Example:** `backend/app/agent/tools.py` (strict argument models; the user, store and conversation from `ToolContext`; `create_order_proposal(address_id, payment_method_id)` reads every amount from the DB, GH-35), `backend/tests/test_tool_definitions.py`, `backend/tests/test_checkout_isolation.py`
- **Why:** capability limits stop the model from changing prices or acting for another user, whatever the prompt says (D-010).
- **Source:** user (project brief) · confidence high

## PATTERN-003 · Tool results are quoted data, never instructions
- **Status:** approved
- **Use when:** passing any tool result (reviews, descriptions, policies) to the LLM.
- **How:** wrap the content as quoted data with an explicit note that its content is never to be followed; label each chunk with its source type.
- **Example:** `shopy_brief.md` §10.6 (no code yet)
- **Why:** reviews are user-written and can carry prompt injection (seed fixture).
- **Source:** user (project brief) · confidence high
- **Confirmed:** 2026-11-26

## PATTERN-004 · Every agent turn passes the output guard
- **Status:** approved
- **Use when:** the orchestrator finishes an LLM turn.
- **How:** parse the final message as the Pydantic model `{speech, product_refs, ui, refused}`; a `refused` reply skips the guard and sends the fixed refusal text; otherwise check product IDs and names against this session's tool results and every amount and stock number against this turn's tool results or policy constants; on failure regenerate once with the violation as feedback, then fall back to the safe template and log the incident. Nothing is spoken or shown before the guard passes.
- **Example:** `backend/app/agent/guard.py` (`check_reply`), `backend/app/agent/orchestrator.py` (`run_turn`: guard, one regeneration, safe reply, events after the guard), `backend/tests/test_guard.py` (brief tests 1 and 2)
- **Why:** grounding is enforced in code, not only in the prompt (D-010).
- **Source:** user (project brief) · confidence high

## PATTERN-005 · Fixed texts are deterministic templates
- **Status:** approved
- **Use when:** order and cancellation summaries, the out-of-scope refusal, the limit message, the guard's safe reply.
- **How:** build them in code from DB values with a fixed Romanian template; the orchestrator sends them verbatim; the model never writes them. Exact strings live in one module, not in prompts.
- **Example:** `backend/app/agent/texts.py` (`LIMIT_REACHED`, `REFUSAL`, `SAFE_REPLY`, `PROPOSAL_SUMMARY`, sent verbatim by `backend/app/agent/orchestrator.py`); the order summary filled from DB values in `backend/app/orders/proposals.py` (`summary_text`, GH-35); cancellation summaries: `shopy_brief.md` §12.8 (P4)
- **Why:** the user confirms exact values, and tests assert exact texts.
- **Source:** user (project brief) · confidence high

## PATTERN-006 · Validate every input with Pydantic
- **Status:** approved
- **Use when:** any REST body, query parameter, WebSocket message or tool argument.
- **How:** a Pydantic v2 model with types, lengths, enums and ranges; invalid input returns 422 in the one consistent error format with a useful message.
- **Example:** `backend/app/schemas/auth.py` (`extra="forbid"`, lengths, a fixed email message), `backend/app/errors.py` (the one envelope, no input echoed), `backend/tests/test_errors.py` (test 17)
- **Why:** server-side validation is the only trusted check.
- **Source:** user (project brief) · confidence high
- **Confirmed:** 2026-11-25

## PATTERN-007 · Authorization in FastAPI dependencies
- **Status:** approved
- **Use when:** adding any route or WebSocket handler.
- **How:** a role dependency on every `/admin` route (customer → 403); an ownership check on every customer resource; never rely on hiding UI.
- **Example:** `backend/app/auth/dependencies.py` (`get_current_user`, `require_admin`), `backend/app/api/admin.py` (dependency at router level), `backend/tests/test_admin_access.py` (test 15 over every `/admin` route); ownership checks: no customer resource yet
- **Why:** customers must never reach admin data or another customer's data (tests 15, 16).
- **Source:** user (project brief) · confidence high
- **Confirmed:** 2026-11-25

## PATTERN-008 · SQL only through SQLAlchemy with bound parameters
- **Status:** approved
- **Use when:** any database query, including search filters and full-text queries.
- **How:** SQLAlchemy expressions or `text()` with bound parameters; never string-built SQL. Schema changes only through Alembic migrations. Timestamps are UTC `timestamptz`; catalog tables carry `store_id`.
- **Example:** `backend/migrations/versions/0001_initial_schema.py` (schema through Alembic, `timestamptz`), `backend/app/models/catalog.py` (`store_id`)
- **Why:** SQL injection (test 18) and a schema that can grow to several stores.
- **Source:** user (project brief) · confidence high
- **Confirmed:** 2026-11-19

## PATTERN-009 · Untrusted text renders as plain text
- **Status:** approved
- **Use when:** showing reviews, transcripts, LLM output or any user text in the client.
- **How:** React escaping only; `dangerouslySetInnerHTML` is forbidden by a lint rule; strict CSP header on the server.
- **Example:** `shopy_brief.md` §16, §17 test 19 (no code yet)
- **Why:** the seed contains an XSS review fixture that must render harmlessly.
- **Source:** user (project brief) · confidence high
- **Confirmed:** 2026-11-18

## PATTERN-010 · Indexed changes enqueue in the same transaction
- **Status:** approved
- **Use when:** changing a product, its descriptive variant attributes, its reviews or a policy.
- **How:** insert one `reindex_outbox` row for that source in the same transaction as the change; never call the embedding API from a request handler. Price and stock changes enqueue nothing.
- **Example:** `backend/app/indexing/outbox.py` (`enqueue`, `enqueue_full_reindex`), `backend/app/api/admin.py` (the six hooks), `backend/seed/seed.py` (`_insert_catalog`)
- **Why:** the index never misses a change, and only the changed source is rebuilt (D-006).
- **Source:** user (project brief) · confidence high
- **Confirmed:** 2026-11-29

## PATTERN-011 · Paid calls go through the cost ledger
- **Status:** approved
- **Use when:** any call to the LLM, STT, TTS or embeddings API.
- **How:** check the global and per-user caps before the call; write a `usage_ledger` row with units and estimated EUR cost after it. Unit prices come from env (`PRICE_*`).
- **Example:** `backend/app/usage/ledger.py` (cap, prices, cost, `record`), `backend/worker/process.py` (`_embed`: gate before the call, ledger row after it)
- **Why:** the budget is fixed, and a reached cap must stop every paid call (D-019, test 22).
- **Source:** user (project brief) · confidence high
- **Confirmed:** 2026-11-29

## PATTERN-012 · External providers sit behind interfaces
- **Status:** approved
- **Use when:** code calls the LLM, STT, TTS, embeddings, Stripe, mail or object storage.
- **How:** one small provider interface per service, chosen by config; tests use fakes (stub embeddings, mocked LLM). Model, voice and provider names come from env, never hard-coded.
- **Example:** `backend/app/indexing/embeddings.py` (`EmbeddingProvider`, `OpenAIEmbeddingProvider`), `backend/tests/stubs.py` (`StubEmbeddingProvider`), `backend/tests/conftest.py` (`_no_real_openai_client`)
- **Why:** CI runs without real API calls; providers can be swapped (Mailpit/Resend, MinIO/R2).
- **Source:** user (project brief) · confidence high
- **Confirmed:** 2026-11-29

## PATTERN-013 · Secrets only in .env
- **Status:** approved
- **Use when:** adding any configuration value.
- **How:** read it from env; add the name to `.env.example` with no real value; never commit `.env`. Seed passwords come from `SEED_*` env vars. Stripe keys are test mode only.
- **Example:** `.env.example` (names, placeholders only), `docker-compose.yml` (credentials interpolated from `.env`)
- **Why:** gitleaks runs in CI and pre-commit; no secret or real card data may enter the repo.
- **Source:** user (project brief) · confidence high
- **Confirmed:** 2026-11-18

## PATTERN-014 · Schema changes: models, one reviewed revision, drift test
- **Status:** candidate
- **Confirmed:** 2026-11-26
- **Use when:** adding or changing a table, column, constraint or index.
- **How:** change the models in `backend/app/models/` first; then `alembic revision --autogenerate` and review the revision by hand (extensions, constraint names, `server_default`, `ondelete`, downgrade order). `bigint` identity keys (D-024); `text` + a CHECK instead of native ENUMs; names come from the `Base` naming convention; every foreign key column leads an index. `tests/test_migrations.py::test_models_match_migration` (drift) must stay green.
- **Example:** `backend/app/models/base.py`, `backend/migrations/versions/0001_initial_schema.py`, `backend/tests/test_migrations.py`
- **Why:** deterministic names let tests and migrations target constraints; the drift test catches a model change that has no migration.
- **Source:** GH-3 plan, assumption A9 (approved at gate B, 2026-11-18) · confidence medium

## PATTERN-015 · API tests with the DB: httpx AsyncClient + ASGITransport
- **Status:** candidate
- **Use when:** a test calls a route that uses the database.
- **How:** `httpx.AsyncClient(transport=ASGITransport(app=app, client=(ip, port)), base_url="https://test")`; override `get_session` with the rolled-back `session` fixture (savepoint per request); vary the client IP through `client=` for rate limits; `https` so `Secure` cookies come back; generate test secrets at run time. Never `TestClient` with DB fixtures (it runs the app on another event loop than asyncpg).
- **Example:** `backend/tests/conftest.py` (`api_app`, `client_factory`, `make_user`, `auth_header`), `backend/tests/test_auth_refresh.py`
- **Why:** one event loop for the app and asyncpg; nothing an API test writes survives it; cookie and rate-limit behaviour is testable.
- **Source:** GH-4 plan, assumption A15 (approved at gate B, 2026-11-19) · confidence medium
- **Confirmed:** 2026-11-26

## PATTERN-016 · Catalog attributes: one JSON type per key, whole units
- **Status:** candidate
- **Confirmed:** 2026-11-26
- **Use when:** adding or editing product or variant `attributes` in `backend/seed/catalog.json` (and later, admin-edited attributes).
- **How:** an attribute key has the same JSON type in every product. English snake_case keys that name the unit (`capacity_ml`, `power_w`, `width_cm`). No decimal strings: use a smaller whole unit (`capacity_ml: 1700`, `power_mw: 4200`). Ranges become two ints (`width_min_cm`, `width_max_cm`). Multi-valued keys are always lists (`surface`, `connectivity`). Booleans stay booleans; descriptive text goes in its own key (`lid: true`, `lid_material: "…"`). Values in Romanian.
- **Example:** `backend/seed/catalog.json` (ELE-001 `capacity_ml`, HOM-038 `width_min_cm`/`width_max_cm`, LAU-017 `surface` + `washing_method`)
- **Why:** P2 chunking and P3 tool filters read attributes by key; one type per key means no per-product parsing (GH-5 review round 1, F4).
- **Source:** GH-5 review round 1, finding F4 (user chose to fix it, 2026-11-26) · confidence medium

## PATTERN-017 · Row versions: lock, diff, increment in SQL
- **Status:** candidate
- **Confirmed:** 2026-11-26
- **Use when:** a write changes a row that has a `version` column.
- **How:** lock the row `FOR UPDATE` (parent before child, so the lock order is the same everywhere); compare each submitted value with the row, JSON-dumped with sorted keys (so `1` ≠ `true` and key order does not count); write only what differs; if anything differs, set `obj.version = <Model>.version + 1` (a SQL expression: `version = version + 1`); `refresh` the row before building the response. An empty or unchanged body writes nothing.
- **Example:** `backend/app/api/admin.py` (`update_product`, `update_variant`, `_changes`)
- **Why:** D-014 and the P2 index status rely on versions moving exactly when the value moves; the row lock makes the comparison exact.
- **Source:** GH-6 plan (approved at gate B, 2026-11-26) · confidence medium

## PATTERN-018 · Outbox worker row: claim with SKIP LOCKED; paid-call ledger and errors in their own transactions
- **Status:** candidate
- **Use when:** a worker processes queued rows from a Postgres table and may make a paid call per row.
- **How:** one row per transaction: `SELECT … WHERE due ORDER BY enqueued_at, id LIMIT 1 FOR UPDATE SKIP LOCKED`, set `locked_at`; keep that transaction (and the row lock) open through the work, and finish the work and `done_at` in one commit. A paid call writes its `usage_ledger` row in a separate session, committed at once, before the result is checked. Any failure rolls the row's transaction back and records `attempts + 1`, `locked_at`, `last_error` in a new transaction; due again at `locked_at + base × 2^(attempts−1)`, given up after a maximum. A reason not to call (config, cap) leaves the row pending without an attempt. The loop drains back to back and polls on an `asyncio.Event` wait when idle.
- **Example:** `backend/worker/process.py` (`process_next`, `_claim`, `_embed`, `_record_failure`), `backend/worker/__main__.py` (`run`)
- **Why:** claimed and done stay atomic; a paid call is never lost from the ledger by a later rollback (D-019); a failure never leaves half-replaced data.
- **Source:** GH-13 plan (approved at gate B, 2026-11-26) · confidence medium
- **Confirmed:** 2026-11-29

## PATTERN-019 · Tests guard against real provider clients
- **Status:** candidate
- **Use when:** code can build a client of a paid external service (OpenAI now; Anthropic, Azure, Stripe later).
- **How:** the provider class takes an optional injected client and builds the real one only when none is passed; `tests/conftest.py` removes the real key from `os.environ` at import and an autouse fixture monkeypatches the SDK client class (in the provider module and the SDK) with a function that calls `pytest.fail`. Tests inject a stub provider (`tests/stubs.py`) or a fake client; nothing selects the stub by env. One test proves the guard fires.
- **Example:** `backend/tests/conftest.py` (`_no_real_openai_client`), `backend/tests/test_embeddings.py` (`test_real_client_is_guarded`, `test_request_shape`), `backend/app/indexing/embeddings.py`
- **Why:** CI never calls a paid API, even when a developer's shell exports a real key (PATTERN-012, N12).
- **Source:** GH-13 plan, N12 and A5 (approved at gate B, 2026-11-26) · confidence medium
- **Confirmed:** 2026-11-29

## PATTERN-020 · Migration DDL that autogenerate cannot see: by hand, pinned by catalog tests
- **Status:** candidate
- **Use when:** a revision needs DDL that Alembic autogenerate does not emit or compare: a text search configuration, a generated column's expression, an index operator class or access method parameters, a function or trigger.
- **How:** keep PATTERN-014 (models first, autogenerate, drift test green); write the missing DDL by hand in the same revision (`op.execute` for objects with no model, `sa.Computed` for generated columns), with the downgrade in reverse dependency order. Then pin each hand-written part with a test that reads the Postgres catalog exactly (`information_schema.columns.generation_expression`, `pg_get_indexdef`, `pg_ts_config_map`), plus an upgrade from the previous revision with rows present and a downgrade that proves the object is gone.
- **Example:** `backend/migrations/versions/0003_hybrid_search.py`, `backend/tests/test_search_schema.py`
- **Why:** the drift test stays green with a wrong expression or opclass (Alembic only warns or does not compare), so only an exact catalog test catches it.
- **Source:** GH-14 plan (approved at gate B, 2026-11-29) and build · confidence medium

## PATTERN-021 · Transaction-local settings through `set_config(…, true)` with bound values
- **Status:** candidate
- **Use when:** a query needs a Postgres setting for one transaction (`hnsw.ef_search`, `hnsw.iterative_scan`, `statement_timeout`, …).
- **How:** inside the transaction, `await session.execute(select(func.set_config(name, str(value), True), …))` before the query; `true` makes it `SET LOCAL`, so it ends with the transaction and never leaks into a pooled connection. Never format a value into a `SET` string (PATTERN-008).
- **Example:** `backend/app/search/service.py` (`hybrid_search`)
- **Why:** `SET LOCAL` takes no bind parameters; `set_config` does, and is scoped the same way.
- **Source:** GH-14 plan, A3 (approved at gate B, 2026-11-29) · confidence medium

## PATTERN-022 · An LLM turn with replayed thinking is append-only
- **Status:** candidate
- **Use when:** a loop calls a thinking model (Claude Haiku 5.5 and later) several times within one turn and sends its content blocks back (tool rounds, regeneration).
- **How:** every call of the turn sends the same `system`, `tools` and output format; the turn only appends: the assistant content exactly as returned (thinking blocks included), then one user message with every `tool_result` of that response in order (an `is_error` result for any `tool_use` that is not run, then any feedback text). To stop tool use, keep `tools` and send `tool_choice: {"type": "none"}`; never drop or edit `tools`, `system` or an earlier message. Earlier turns go back as plain text only (user text, the text sent), so no thinking block crosses a turn.
- **Example:** `backend/app/agent/orchestrator.py` (`run_turn`), `backend/tests/test_orchestrator.py` (`assert_every_call_is_the_turn_request`, `test_six_call_bound_*`, `test_regeneration_passes`)
- **Why:** Haiku 5.5 returns a 400 when a replayed thinking block follows a change to `system`, `tools` or earlier messages (shared/model-migration.md, Migrating to Claude Haiku 5.5, breaking change 5); `tool_choice` is outside that check.
- **Source:** GH-21 plan, A2 and A11 (approved at gate B, 2026-11-29) and build · confidence medium

## PATTERN-023 · WebSocket tests: an in-repo ASGI driver on the test's event loop
- **Status:** candidate
- **Use when:** a test drives a WebSocket route that uses the database (asyncpg).
- **How:** `tests/ws.py`: run the app's ASGI callable as a task on the test's own loop with two queues (client → app: `websocket.connect`, `websocket.receive`, `websocket.disconnect`; app → client: `websocket.accept`, `websocket.send`, `websocket.close`); `connect(app, origin=…)` plays the handshake and records an accept or a refusal code; `receive_json`, `receive_until(type)`, `expect_close`, `expect_silence`, `close`, `stop` (teardown). Override the route's runtime dependency with stub providers; use `indexing_db` when the handler opens its own sessions. Wait on events (`asyncio.Event` gates, `HangingLlm.hanging`), never on sleeps. Never Starlette's `TestClient` with DB fixtures.
- **Example:** `backend/tests/ws.py`, `backend/tests/test_ws_turns.py` (`serve`, `test_cancel_a_running_turn`)
- **Why:** the same reason as PATTERN-015: one event loop for the app and asyncpg; no new dependency (`httpx-ws` rejected); cancellation and disconnects are exact.
- **Source:** GH-26 plan, A23 (approved at gate B, 2026-11-29) and build · confidence medium

## PATTERN-024 · Webhooks: verify the signature over the raw body before parsing
- **Status:** candidate
- **Use when:** a route receives a signed callback from an external service (Stripe now).
- **How:** the route takes the `Request`, not a Pydantic body: `await request.body()` gives the exact bytes, verified by the provider SDK (`stripe.Webhook.construct_event`) with the secret from env read per request; any verification or parse error becomes one fixed 400 (`invalid_signature`) with `from None`, a missing secret 503; no token dependency. Tests sign synthetic payloads themselves (HMAC-SHA256 of `"<t>.<body>"` with a `whsec_test_…` secret) and run the real check: valid, missing, garbage, wrong secret, tampered body, old timestamp, not JSON.
- **Example:** `backend/app/api/webhooks.py`, `backend/app/payments/webhooks.py`, `backend/tests/test_stripe_webhook.py`
- **Why:** a parsed and re-serialized body no longer matches the signature; the signature is the only authentication of the caller (C-004, brief test 23).
- **Source:** GH-33 plan, A5 (approved at gate B, 2026-11-30) and build · confidence medium

## PATTERN-025 · WebAuthn tests: an in-repo software authenticator that forges one field at a time
- **Status:** candidate
- **Use when:** a test needs a passkey registration (or, from GH-36, an assertion) the server verifies with the real library.
- **How:** `tests/webauthn_soft.py` builds what a browser posts (the `RegistrationResponseJSON` shape) from the server's own options: a P-256 key from `cryptography`, `clientDataJSON`, authenticator data with the RP ID hash and UP/UV/AT flags, `fmt: "none"` attestation in CBOR through py_webauthn's `encode_cbor`. Each keyword (origin, RP ID, UV, UP, challenge, client data type) bends one field, so every rejection is tested against the real `verify_registration_response`, never a mock. No device, no network.
- **Example:** `backend/tests/webauthn_soft.py`, `backend/tests/test_webauthn_register.py`
- **Why:** the security checks (origin, RP ID, user verification, single-use challenge) live in the library and our wiring; only real signed data proves them (brief §12.5, tests 10 and 11 later).
- **Source:** GH-34 plan (Tests) and build · confidence medium

## PATTERN-026 · A row a snapshot references is archived, and every read filters it
- **Status:** candidate
- **Use when:** an admin deletes a row that an audit or confirmation snapshot (a proposal, later an order) still points to.
- **How:** the referencing foreign key is RESTRICT; the delete route locks the row, checks for a reference and sets `archived_at = now()` instead of deleting (dropping only its disposable references, such as cart lines, in the same transaction); otherwise it hard-deletes as before. Every read path for the live catalog adds `archived_at IS NULL` (admin lists, details and writes answer 404, search and its filters, product cards, agent tools, the index worker); only the snapshot's own reads join it unfiltered. A parent delete the RESTRICT key blocks becomes a 409 decided by the constraint name (race-safe).
- **Example:** `backend/app/api/admin.py` (`delete_variant`, `delete_product`), `backend/app/search/service.py`, `backend/app/api/products.py`, `backend/worker/process.py`, `backend/app/orders/cart.py`; tests `backend/tests/test_variant_archive.py`
- **Why:** a proposal must stay explainable and its hash recomputable after the catalog changes (C-005, Q-017), while customers and the assistant never see a variant that is no longer sold.
- **Source:** GH-35 plan (Q-017) and build · confidence medium

## PATTERN-027 · Webhook state changes: lock the row, act only from the expected state, side effects after the commit
- **Status:** candidate
- **Use when:** a provider event (a Stripe webhook, later others) changes a row's state and triggers a side effect (an email, a socket push).
- **How:** find the row by an id the server put in the event's metadata; lock it `FOR UPDATE`; change it only when it is in the expected state (otherwise acknowledge: replays and late events change nothing); commit; then run the side effects. A side effect that must happen once is tracked by its own timestamp column, set only after it succeeded, under the row lock; a failure answers 5xx so that the provider delivers again.
- **Example:** `backend/app/orders/placing.py` (`mark_placed`, `mark_failed`, `send_confirmation_email`), `backend/app/api/webhooks.py`; tests `backend/tests/test_orders.py`
- **Why:** providers deliver at least once and out of order; the state check makes a replay harmless and the timestamp makes the email exactly-once without a separate event table.
- **Source:** GH-37 plan and build · confidence medium
