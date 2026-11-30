# Contracts — Shopy

<!-- graffino-agentic:begin v1 -->
> Promises across a boundary. **Provided:** this repo owns the contract; the text
> lives here only. **Consumed:** a link to the provider's entry plus the fields this
> repo relies on. **External:** what we rely on from a third-party service.
> Changing a provided contract is a PROPOSAL (AGENTS.md → The gate) and the plan
> lists the consumers' files too. Status: `approved` · `proposed` · `superseded-by`.
<!-- graffino-agentic:end -->

Seeded from `shopy_brief.md` §21 before any code existed. Each `Evidence` moves to
the producer's `path:line` once it is written.

## Index
- C-001 · REST API · provided
- C-002 · WebSocket assistant protocol · provided
- C-003 · Agent tool schemas · provided
- C-004 · Stripe webhook handling · provided
- C-005 · Proposal hash canonicalization · provided

---

## Provided

### C-001 · REST API
- **Status:** approved
- **Interface:** HTTP REST, OpenAPI at `/docs` and `/openapi.json`; examples in `docs/API.md`.
- **Consumers:** the web client (`/app` and `/admin`).
- **Shape:** routes listed in brief §14 (auth, me, payment methods, webauthn, proposals, orders, products, webhooks, health, admin), plus `POST /me/payment-methods {setup_intent_id}` (GH-33: saves the card of a succeeded SetupIntent of the caller's own Stripe Customer, read from Stripe; 201, or 200 when already saved). GH-36 adds `POST /proposals/{id}/screen-confirm`, `POST /proposals/{id}/webauthn/options` and `POST /proposals/{id}/webauthn/verify`. GH-37: verify writes the order and pays: 200 `{proposal_id, status: "PLACING" | "PAYMENT_FAILED", order_id, payment: {status, client_secret?}}` (`payment.status` is the PaymentIntent's, or `declined`; `client_secret` only for `requires_action`), 503 `payments_unavailable` (checked before the challenge is spent), 502 `payments_error` (the order stays PLACING); `GET /me/orders` (newest first, `[{id, status, total_minor, created_at, placed_at}]`) and `GET /me/orders/{id}` (`{id, status, items [{variant_id, name, quantity, unit_price_minor}], subtotal_minor, shipping_minor, total_minor, address, payment_method {brand, last4}, delivery_estimate, created_at, placed_at}`; another user's order is 404 `not_found`). Errors: every error response (422, other 4xx, 429) uses one envelope, `{"error": {"code": "<machine code>", "message": "<English text>", "fields": [{"field": "<name>", "message": "<text>"}]}}`, with `fields` only when relevant (409 `proposal_invalidated` also carries `changes`, GH-36); the submitted input is never sent back. 422 for invalid input, 403 for a customer on `/admin`.
- **Rules:** JWT access token (15 min) in the Authorization header; rotating refresh token in an httpOnly Secure cookie. CORS restricted to `APP_ORIGIN`. Auth routes are rate limited.
- **Evidence:** `backend/app/main.py` (`GET /health`, CORS, lifespan `JWT_SECRET` check), `backend/app/api/auth.py` and `backend/app/api/me.py` (auth routes, `GET /me`, `GET/PUT /me/preferences` with `backend/app/schemas/preferences.py`, GH-20), `backend/app/api/admin.py` (`/admin` router; products and variants, GH-6; reindex and index status, GH-15), `backend/app/api/products.py` and `backend/app/schemas/products.py` (`GET /products/{id}`, `GET /products/{id}/images`, GH-26), `backend/app/auth/` (tokens, cookie, rate limits, role dependencies), `backend/app/api/addresses.py` with `backend/app/schemas/addresses.py` (`/me/addresses`, GH-33), `backend/app/api/payment_methods.py` with `backend/app/schemas/payments.py` (`/me/payment-methods`, GH-33), `backend/app/api/webhooks.py` (`POST /webhooks/stripe`, GH-33), `backend/app/api/webauthn.py` with `backend/app/schemas/webauthn.py` (`POST /webauthn/register/options`, `POST /webauthn/register/verify`, GH-34), `backend/app/api/me.py` (`GET /me/passkeys`, `DELETE /me/passkeys/{id}`, GH-34), `backend/app/api/proposals.py` with `backend/app/orders/confirmation.py` (screen confirm and the Face ID step, GH-36), `backend/app/api/orders.py` and `backend/app/orders/placing.py` (`/me/orders`, placing and paying at verify, GH-37), `backend/app/errors.py` (envelope; `ApiError.extra`, GH-36), `docs/API.md` (examples); other routes: `shopy_brief.md` §14, §16 (not built yet)
- **Source:** user (project brief) · confidence high

### C-002 · WebSocket assistant protocol
- **Status:** approved
- **Interface:** WebSocket `/ws/assistant`, versioned by the `v` field.
- **Consumers:** the web client assistant screen.
- **Shape:** JSON messages with `type`, `v` and `turn_id` where applicable; audio as binary frames preceded by a JSON header. Client → server: `session.start`, `audio.utterance`, `text.utterance`, `turn.cancel`, `ui.screen_completed`. Server → client: `transcript.final`, `agent.text.delta`, `agent.audio.chunk`, `agent.turn.done`, `ui.show_products`, `ui.show_images`, `ui.cart_updated`, `ui.open_screen`, `proposal.created`, `proposal.ambiguous`, `proposal.screen_fallback`, `proposal.invalidated`, `proposal.expired`, `confirmation.required`, `order.placed`, `order.payment_failed`, `order.cancelled`, `limit.reached`, `error`. Payload schemas: `docs/API.md` → Assistant WebSocket (protocol v1); P3 implements `session.start`, `text.utterance`, `turn.cancel` → `agent.text.delta`, `agent.turn.done` (`status` ∈ completed | cancelled | limit | error), `ui.show_products`, `ui.show_images`, `limit.reached`, `error {code, message}`. GH-35 adds `ui.cart_updated {cart: {lines: [{variant_id, product_id, name, brand, attributes, quantity, unit_price_minor, line_total_minor}], subtotal_minor, shipping_minor, total_minor}}` after a turn that changed the cart, and `proposal.created {proposal: {id, status, lines, subtotal_minor, shipping_minor, total_minor, address, payment_method {id, brand, last4} | null, summary_text, expires_at}}` (never the hash), both read from the database when sent; order in a turn: `agent.text.delta`, `ui.show_*`, `ui.cart_updated`, `proposal.created`, `agent.turn.done`. GH-36: a turn that answered an open proposal sends its fixed text as `agent.text.delta`, then one of `proposal.ambiguous {proposal_id, ambiguous_count}`, `proposal.screen_fallback {proposal_id}`, `proposal.invalidated {proposal_id, changes}`, `proposal.expired {proposal_id}`, `confirmation.required {proposal_id, expires_at}` (none for a cancel), then `agent.turn.done`. GH-37: outside any turn (no `turn_id`), to every open session of the order's owner: `order.placed {order_id, status, total_minor}` when the succeeded webhook places the order, `order.payment_failed {order_id}` on a decline (at verify or by webhook); never a client secret. One api instance only (an in-process registry; Q-011).
- **Rules:** The `Origin` header must equal `APP_ORIGIN`. The first message is `session.start {access_token}` within 10 s of connecting, else the socket closes with 4401; the token is checked once per session. `v` = 1 on every message. One turn at a time. Nothing is sent before the output guard passes (PATTERN-004). A breaking change bumps `v`.
- **Evidence:** `backend/app/api/assistant.py`, `backend/app/schemas/assistant.py`, `docs/API.md` (GH-26; `ui.cart_updated` and `proposal.created`, GH-35; the proposal status events, GH-36; `notify_user`, `order.placed`, `order.payment_failed`, GH-37)
- **Source:** user (project brief) · confidence high

### C-003 · Agent tool schemas
- **Status:** approved
- **Interface:** LLM tool definitions; source of truth `backend/app/agent/tools.py`.
- **Consumers:** the LLM (Claude Haiku) through the orchestrator; evals in `evals/`.
- **Shape:** the tools in brief §10.2: `search_products`, `get_product`, `get_reviews`, `search_product_info`, `get_policy`, `show_images`, `add_to_cart`, `update_cart_item`, `remove_from_cart`, `view_cart`, `get_checkout_profile`, `create_order_proposal`, `submit_confirmation_utterance`, `get_order_status`, `create_cancellation_proposal`, `open_screen`. Final message: `{speech, product_refs, ui, refused}` (brief §10.3; GH-21 B2), sent as structured output (`output_config.format`, schema `REPLY_FORMAT`) and parsed by `AgentReply` in `backend/app/agent/reply.py`: `speech` 1–1000 characters; `product_refs` integer ids; `ui` at most one `{type: "show_products", product_ids}` with 1–3 ids; `refused` optional bool, default false — when true the orchestrator sends the fixed refusal text (PATTERN-005). Built in GH-35: `add_to_cart(variant_id, quantity)`, `update_cart_item(variant_id, quantity)` (quantity 1–10 per line), `remove_from_cart(variant_id)`, `view_cart()`, `get_checkout_profile()` (addresses without phone, cards as brand and last4, preferences), `create_order_proposal(address_id, payment_method_id)`; cart and proposal results are quoted data with per-line and total `*_minor` amounts; errors `cart_unavailable`, `cart_empty`, `not_found`, `not_in_cart`, `quantity_limit`, `insufficient_stock`, `address_not_found`, `payment_method_not_found`. Built in GH-36: `submit_confirmation_utterance(proposal_id)`: the server classifies the turn's own utterance (`ToolContext.utterance`, never a model argument; D-011); quoted data `order_confirmation` `{proposal_id, classification, status, event, speech, ambiguous_count?, expires_at?, changes?}`; errors `not_found`, `proposal_not_open`, `no_utterance`; a success ends the turn with `speech` (fixed text) verbatim. A new proposal invalidates the open ones of its conversation. Built in GH-37: `get_order_status(order_id?)`: the caller's latest order, or the named one, as quoted data `order` `{order_id, status, items [{name, quantity, unit_price_minor}], subtotal_minor, shipping_minor, total_minor, delivery_estimate}`; errors `not_found` (also another user's order), `no_orders`; its `*_minor` amounts may be stated.
- **Rules:** parameters are IDs, quantities, enums and free-text queries (PATTERN-002), never a price, total or stock value; the only price-valued argument is `search_products.filters.max_price_minor` (GH-20 B4); no tool places or cancels an order; a successful `create_order_proposal` or `submit_confirmation_utterance` ends the turn: its `summary_text` is sent verbatim, never through the guard and never written by the model (brief §10.4 point 4), and no further call is made; the reply may state any `*_minor` amount of a cart or proposal result of the turn; max 6 tool calls per turn: each `tool_use` block counts, parallel calls included; calls beyond the bound get a `tool_error` and the turn ends with one call under `tool_choice: none` (GH-21 B5).
- **Evidence:** `backend/app/agent/tools.py` (`TOOLS`: the six read tools of GH-20 and the six cart, checkout and proposal tools of GH-35, `submit_confirmation_utterance` of GH-36, `get_order_status` of GH-37, strict argument models, `run_tool`, quoted-data envelope); `backend/app/orders/cart.py`, `backend/app/orders/proposals.py` (GH-35); `backend/app/agent/confirmation_classifier.py`, `backend/app/orders/confirmation.py` (GH-36); `backend/app/agent/reply.py` (`REPLY_FORMAT`, `AgentReply`, `parse_reply`: the final message, GH-21); `backend/app/agent/orchestrator.py` (`run_turn`: the 6-call bound, `tool_call_limit` errors, the last call under `tool_choice: none`, GH-21; the proposal ending the turn, GH-35); `create_cancellation_proposal`, `open_screen`: `shopy_brief.md` §10.1–§10.2 (not built yet)
- **Source:** user (project brief) · confidence high

### C-004 · Stripe webhook handling
- **Status:** approved
- **Interface:** `POST /webhooks/stripe`.
- **Consumers:** Stripe (test mode) as the caller.
- **Shape:** accepted events: `payment_intent.succeeded` → order PLACED and confirmation email; `payment_intent.payment_failed` → PAYMENT_FAILED and stock restored. Other events are acknowledged and ignored.
- **Rules:** signature verified with `STRIPE_WEBHOOK_SECRET`; unsigned or invalid events are rejected (test 23). PaymentIntents use `idempotency_key = proposal_id`; a repeated event or confirmation never creates a second order (test 14).
- **Evidence:** `backend/app/api/webhooks.py` and `backend/app/payments/webhooks.py` (GH-33: signature check on the raw body, 400 `invalid_signature`, 503 without the secret); the PaymentIntent events (GH-37): `backend/app/api/webhooks.py`, `backend/app/orders/placing.py` (`mark_placed`, `mark_failed`, `send_confirmation_email`): the order is found by `metadata.order_id` and locked, moved only while PLACING (a replay or an unknown order is acknowledged and changes nothing), the email sent once after the commit and tracked by `confirmation_emailed_at`; a failed send answers 500 so that Stripe redelivers; `backend/app/payments/provider.py` (`create_payment_intent`: currency `ron`, `confirm`, no redirects, metadata `{order_id, proposal_id}`); tests `backend/tests/test_orders.py`
- **Source:** user (project brief) · confidence high

### C-005 · Proposal hash canonicalization
- **Status:** approved
- **Interface:** `proposal_hash` = SHA-256 of a canonical JSON of the proposal snapshot; the WebAuthn challenge = SHA-256(`proposal_hash` || random nonce).
- **Consumers:** the WebAuthn confirmation (D-013); the `order_confirmations` audit record.
- **Shape:** `{"items": [{"variant_id": "<id>", "quantity": n, "unit_price_minor": n}, …] (by variant id), "subtotal_minor", "shipping_minor", "total_minor", "payment_method_id": "<id>" | null, "address": {label, full_name, phone, street, city, county, postal_code}, "expires_at": "YYYY-MM-DDTHH:MM:SSZ"}`, serialized by RFC 8785 (Q-010): no whitespace, keys sorted by UTF-16 code units, `JSON.stringify` string escaping, UTF-8; ids as strings, money as integers in bani, expiry RFC 3339 UTC with seconds; floats, integers beyond ±(2^53 − 1) and other types are rejected. `proposal_hash` is the lowercase hex SHA-256.
- **Rules:** the server recomputes the hash from the DB at verification; any field change gives a new hash. The encoder lives in the repo (no dependency) and covers only the value types above.
- **Evidence:** `backend/app/orders/canonical.py` (`canonical_json`, `proposal_hash`), `backend/app/orders/proposals.py` (`snapshot`, `create_proposal`, `recompute_hash`), `backend/tests/test_canonical.py` (RFC 8785 vectors), `backend/tests/test_proposals.py` (GH-35); the WebAuthn challenge: `backend/app/orders/confirmation.py` (`challenge_for`, `confirm_proposal`: SHA-256(bytes of the hex hash ‖ 32-byte nonce), checked against the hash recomputed at verify), `backend/tests/test_confirmation.py` (GH-36)
- **Source:** user (project brief; serialization: the developer, GH-35 gate B, Q-010) · confidence high

## Consumed

_None: no other repo._

## External

### Anthropic · Messages API with tool use
- **Interface:** Messages API, streaming, tool use; model from `LLM_MODEL` (`claude-haiku-5-5`).
- **We rely on:** tool calls; structured outputs alongside tools (`output_config.format` with a JSON schema: the final reply is one JSON text block); `tool_choice: {"type": "none"}` (tools kept in the request, none called) once the tool budget is spent; the `refusal` stop reason (`stop_reason: "refusal"`, HTTP 200, with `stop_details.category`); streamed text; token usage for the cost ledger.
- **Known quirks:** output can invent numbers or products; the output guard handles it (D-010). Haiku 5.5 thinks by default (adaptive) and rejects (400) a replayed thinking block after any change to `system`, `tools` or earlier `messages`; the check is enforced by default for accounts created on or after 2026-08-31, and on older accounts only for requests that set `thinking.block_binding.prefix_mismatch_behavior` (bundled claude-api `shared/model-migration.md`, "Migrating to Claude Haiku 5.5", breaking change 5). Either way a turn stays append-only, thinking blocks sent back unchanged (PATTERN-022). Thinking counts toward `max_tokens`, so a reply can stop on `max_tokens` after thinking and before any text.
- **Evidence:** `backend/app/agent/llm.py` (`AnthropicLlmProvider`: request keys `model`, `max_tokens`, `system`, `messages`, `tools`, `output_config.format` and `tool_choice` only when given, no thinking or sampling settings; `anthropic` 2.x streaming, content blocks kept as sent, usage from `message_start`/`message_delta`, refusal reported, SDK errors reduced to class and status), `backend/app/agent/reply.py` (`REPLY_FORMAT`), `backend/app/agent/orchestrator.py` (same system, tools and format on every call; append-only turn; `tool_choice: none` after the budget; refusal and `max_tokens` handling), `backend/app/agent/metered.py` (ledger rows `llm_input`/`llm_output`)

### OpenAI · transcription and embeddings
- **Interface:** transcription API with `language=ro` (model from `STT_MODEL`, Q-004); embeddings `text-embedding-3-small` (1536 dimensions, `EMBEDDING_MODEL`).
- **We rely on:** Romanian transcripts; a fixed vector size matching `kb_chunks.embedding vector(1536)`.
- **Known quirks:** Safari records `audio/mp4`. The `openai` SDK (3.x) is built on `httpx2`, not `httpx`; its errors carry the request/response of that library. SDK error messages can quote a masked key: we keep only the class and status.
- **Evidence:** `backend/app/indexing/embeddings.py` (embeddings: one request per source, no `dimensions`, vectors checked against 1536); transcription: `shopy_brief.md` §5, §9.1 (no code yet)

### Azure AI Speech · Romanian neural TTS
- **Interface:** TTS with a Romanian neural voice (`TTS_VOICE`, Q-003), key and region from env.
- **We rely on:** sentence-by-sentence synthesis streamed to the client.
- **Evidence:** `shopy_brief.md` §5, §9.1 (no code yet)

### Stripe · test mode
- **Interface:** Customer, SetupIntent with Payment Element, PaymentIntent on-session, refunds, webhooks; `stripe` (Python), `@stripe/react-stripe-js`.
- **We rely on:** tokenized payment methods (brand, last4, expiry); 3DS through `handleNextAction`; signed webhooks (C-004).
- **Known quirks:** `stripe` 17.x (pinned `<18`): `StripeClient` services live under `client.v1.*` (the top-level names are deprecated); SetupIntent create takes `allowed_payment_method_types` (no `payment_method_types` in the typed params); the SDK is synchronous here, run in a thread. SDK error messages can name ids or a masked key: we keep only the class. `stripe.Webhook.construct_event` checks `t=…,v1=…` HMAC-SHA256 over `"<t>.<raw body>"` with a 300 s tolerance and needs no API key. The test payment method `pm_card_visa` attaches as a new `pm_…` (Visa 4242).
- **Evidence:** `backend/app/payments/provider.py` (`StripePaymentsProvider`: Customer, SetupIntent with the payment method expanded, detach, `pm_card_visa` attach; `provider_from_env`: `sk_test_` only, `sk_live_` refused), `backend/app/payments/webhooks.py` (signature check), `backend/seed/seed.py` (`load_cards`, Q-015); PaymentIntent and refunds: `shopy_brief.md` §12.7, §13 (not built yet)

### WebAuthn platform authenticator · iOS Safari
- **Interface:** `navigator.credentials.create/get` with `userVerification: "required"`; `webauthn` (py_webauthn) on the server, `@simplewebauthn/browser` on the client.
- **We rely on:** Face ID or passcode as user verification; RP ID and origin from env (`WEBAUTHN_RP_ID`, `WEBAUTHN_ORIGIN`).
- **Known quirks:** needs a secure context; dev on the phone needs an HTTPS tunnel. `webauthn` 3.0.x (pinned `<4`): `generate_registration_options` and `verify_registration_response` are top-level, but `options_to_json_dict`, `parse_client_data_json`, `bytes_to_base64url` and `encode_cbor` live in `webauthn.helpers` only; `verify_registration_response` defaults to `require_user_verification=False` (we pass `True`) and accepts the browser JSON as a dict; every library error subclasses `webauthn.helpers.exceptions.WebAuthnException`, whose messages can quote client data (we return a fixed 400). iOS reports a sign count of 0 (relevant for GH-36).
- **Evidence:** `backend/app/auth/webauthn.py` (relying party from env, registration options, verification), `backend/app/api/webauthn.py` (single-use challenges, GH-34), `backend/tests/webauthn_soft.py` (software authenticator), `backend/tests/test_webauthn_register.py`; the assertion at confirmation: `shopy_brief.md` §12.5 (not built yet, GH-36); real Face ID: MT-006

### Email, storage, tracing · Resend / Mailpit, R2 / MinIO, Langfuse
- **Interface:** Resend API (prod) or SMTP to Mailpit (local); S3 API to R2 (prod) or MinIO (local); Langfuse Cloud for LLM traces.
- **We rely on:** order emails; product image storage by `storage_key`; trace upload (not in Docker Compose).
- **Evidence:** `shopy_brief.md` §5, §18 (no code yet)
