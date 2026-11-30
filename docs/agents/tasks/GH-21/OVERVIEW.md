---
ticket: GH-21
type: task
parent:
covers: [GH-26, GH-27]
delivered_in:
title: "P3b: Agent turn: orchestrator, output guard, refusal and the text WebSocket"
status: in-progress
lane: fast
branch: feat/agent-turn-GH-21
pr: https://github.com/Sergiu1809/shopy/pull/25
design_refs: []
summary: "orchestrator with a 6-call bound, structured reply, output guard, prompt and refusal (GH-21); WebSocket, persistence and product routes (GH-26); evals (GH-27)"
created: 2026-11-29 21:36
updated: 2026-11-30 10:00
---

# GH-21 — P3b: Agent turn: orchestrator, output guard, refusal and the text WebSocket

## Goal
A text conversation that finds products, answers only from store data and refuses
anything off-topic, over the assistant WebSocket (brief §9.1–§9.3, §10.1–§10.7, §14,
§15, §17 tests 1–2 and 22, §19 P3). Split at gate A (B9 (b)) into GH-21 (core) and two
sub-issues, GH-26 and GH-27, stacked on this branch.
Ticket: https://github.com/Sergiu1809/shopy/issues/21

## Context brief 🧾
- **Acceptance criteria (approved; ticket text + gate A answers 2026-11-29, user: "accept tot", every recommendation B1–B9 and N1–N17 accepted):**
  - **GH-21 (core): orchestrator, reply, guard, prompt, refusal.** Exposed as an in-process turn function that yields events; GH-26 wires it to the socket, GH-27 to the eval runner.
    - [ ] **Loop** (AC, B5 (a); D-018): bounded tool loop, max 6 tool calls per turn. Each `tool_use` block counts as one call, parallel calls included. In a batch that crosses 6, the first calls up to the bound run in order. The rest get a `tool_error` "tool call limit reached; answer now", then one last LLM call without tools produces the reply, which still goes through the guard. A final "respond" tool, if used (N1), does not count. Content blocks (thinking included) go back unchanged.
    - [ ] **Context** (N6): kept in memory per session. Each LLM call sends the system prompt, earlier turns as user text plus the final text sent, and the current turn in full (`tool_use`, `tool_result`, thinking). Earlier turns' tool results are dropped. A separate set of session-known products (id, name, brand) from every tool result of the session feeds the guard. No reload from the DB; a reconnect is a new session.
    - [ ] **Structured reply** (AC, N1, B2 (a)): Pydantic model `{speech, product_refs, ui, refused}`: `speech` 1–1000 characters; `product_refs` a list of integer ids; `ui` a discriminated list with only `show_products {product_ids}`, at most 3 ids; `refused` optional bool, default false. The planner picks the mechanism (structured outputs `output_config.format` with tools, or a final "respond" tool) after checking current Anthropic docs for Haiku 5.5; forced `tool_choice` is accepted on Haiku 5.5 but skips thinking (Anthropic model-migration guide; corrected by the planner). Extending `LlmProvider.stream` is in scope. Invalid JSON or schema, or `stop_reason: max_tokens`, counts as a violation. **C-003 final-message shape gains `refused`: a PROPOSAL at gate B.**
    - [ ] **Output guard** (AC, B4 (a), N3–N5; PATTERN-004, D-010):
      - Products: every id in `product_refs` and `ui` exists and appeared in this session's tool results. Speech is scanned for catalog product names and store brands (fuzzy, case- and accent-folded, stdlib `difflib`, sliding window as long as the name in words, ratio ≥ 0.85, tuned on seed names and pinned by tests); a match whose product or brand did not appear in this session's tool results is a violation. Known limit: an invented name resembling nothing in the catalog is not caught (evals cover it).
      - Money (N3): digits only, `.` or space as thousands separator, `,` or `.` as decimal separator, next to `lei`, `leu`, `RON` or `de lei`, plus "X lei și Y (de) bani"; compared exactly in bani against `price_minor` values in this turn's tool results and the policy constants 1999 and 20000 (PATTERN-001; code constants P4 reuses). A budget the customer stated is not allowed in the reply. Amounts in words are not extracted (the prompt requires digits).
      - Stock (N4): a number next to "bucată/bucăți/buc." or "(în) stoc" in the same clause must equal a `stock` value in this turn's tool results. Other numbers (ratings, sizes, ml, days, years) are not checked.
      - Regeneration (N2): at most once per turn; the rejected reply and an English list of violations go back as feedback; tools stay available within what is left of the 6-call budget. A second failure sends the safe reply verbatim. No orchestrator retry on LLM errors (SDK defaults only).
      - Safe reply (PATTERN-005, `texts.py`): "Nu pot confirma informația asta. Vrei să-ți citesc detaliile produsului?"
      - Incidents (N11): structured log lines, no table or migration: WARNING per violation, ERROR when the safe reply is sent, with conversation_id, turn_id, violation kinds and values.
      - Nothing is shown before the guard passes (B1 (a)): the turn yields the approved speech, then `ui.*`, then done. After the safe reply or a refusal, no `ui.*` events (B8 (a)).
    - [ ] **Refusal** (AC, B2 (a)): `refused: true` → the orchestrator sends `texts` "Te pot ajuta doar cu cumpărături din magazin. Vrei să cauți ceva?" verbatim, no `ui`. An API `stop_reason: "refusal"` sends the same text. The exact string lives only in `texts.py`, never in the prompt.
    - [ ] **`ui.show_images`** (B8 (a)): `show_images` tool calls are queued and emitted only after the guard passes.
    - [ ] **System prompt** (AC, N12; §10.5, D-021): `app/agent/prompt.py`, instructions in English with "reply in Romanian"; rules: only from tool results, a clear "not found" answer when data is missing, review attribution, up to 3 results and no padding, preferences announced when applied, one short small-talk reply then back to shopping, size guide and comparisons in scope when grounded, ask when ambiguous, set `refused` for off-topic and override attempts, amounts in digits, never add amounts up, never repeat the customer's budget, read prices again each turn. §10.5 example phrases included as examples. Card and checkout rules wait for P4; the delivery estimate is never in the prompt (§8).
    - [ ] **Errors in a turn** (N9): `LimitReached` mid-turn or `CostCapReached` from an embedding inside a tool → the limit outcome (limit text, `limit.reached`). `LlmConfigError`, `SearchConfigError`, `EmbeddingError`, `LlmError` → an `assistant_unavailable` error outcome, logged.
    - [ ] **Tests (LLM stubbed)**: test 1 (invented price rejected, a valid one passes), test 2 (unknown product id rejected), the refusal text, the 6-call bound. Injection (N14), proving capability and the guard, not obedience: user text never enters the system prompt; the poisoned review reaches the model only inside the quoted-data envelope; a stubbed "obeying" reply (invented price or unseen product) is rejected; a stubbed `refused` reply gives the exact text.
  - **GH-26 (P3b-2): WebSocket, persistence, product routes.**
    - [ ] **Auth** (B3 (a); PATTERN-007): the first message is `session.start {access_token}`, within 10 s, else the socket closes with 4401; the token is checked once per session (a session may outlive the 15-minute token); the `Origin` header must equal `APP_ORIGIN`. Any signed-in role (N7).
    - [ ] **Protocol v1** (N8; C-002): `v` = 1 on every message, else `error unsupported_version`; `turn_id` a client-generated UUID string; `text.utterance.text` 1–500 characters; one turn at a time (`error turn_in_progress`); `turn.cancel` closes the LLM stream (ledger rows still written), stores no reply, emits `agent.turn.done {status: "cancelled"}`; a cancel for an unknown turn is ignored; `agent.turn.done.status` ∈ `completed | cancelled | limit | error`; an invalid message → `error invalid_message`, no input echoed, socket stays open; frame limit 4 KB; `error {code, message}` in English.
    - [ ] **Events after the guard** (B1 (a), B6 (a), B7 (a)): `agent.text.delta` carries the approved speech (the whole speech, or one event per sentence); `ui.show_products` carries card data read fresh from the DB: `{id, name, brand, rating_avg, rating_count, variants: [{id, attributes, price_minor, stock}]}`; `ui.show_images` carries `{product_id, images: [{id, alt_text, position}]}`, no URL (Q-019).
    - [ ] **Session lifecycle** (N7): `session.start` creates a `conversations` row (channel `text`); `ended_at` set when the socket closes, for any reason; a second `session.start` → `error session_already_started`; an utterance before `session.start` → `error no_session`; several sockets per user allowed.
    - [ ] **Persistence** (N10; D-020): `user` row with the utterance at turn start (counts toward the cap); one `tool` row per call (`tool_name`, content `{"input": …, "result": …}` as sent to the model); one `assistant` row with the text actually sent (speech, safe reply, refusal or limit text); rejected drafts not stored; ordered by `id`; a cancelled turn keeps its user and tool rows; an `assistant_unavailable` turn stores no assistant row.
    - [ ] **Caps** (D-019; test 22 end to end): `check_utterance_caps` once per utterance; at either cap the utterance and the limit text are stored, `limit.reached {turn_id, text}` then `agent.turn.done` are sent, no delta, no paid call.
    - [ ] **`GET /products/{id}`** (B6 (a), N13; C-001): any signed-in role, single store, 404 in the error envelope; shape = the card data plus `category`, `description`, `attributes`. **`GET /products/{id}/images`**: `{product_id, images: [{id, alt_text, position}]}` (B7 (a)).
    - [ ] **Docs**: event schemas and route examples in `docs/API.md` (C-002, C-001 Evidence).
    - [ ] **Tests (LLM stubbed)**: WebSocket auth (missing, invalid, expired token, wrong origin), event order, cancel, turn in progress, persistence, limit reached.
  - **GH-27 (P3b-3): evals.**
    - [ ] **Scenarios** (N15; §10.7): `evals/scenarios/*.yaml`: name, a seed user, a list of turns `{say, expect: exact | contains | not_contains | regex | max_products | tools_called}`. Six scenarios: missing attribute answered as not found; top 3 with fewer relevant results and the "show me more" follow-up; review attribution; refusal of a recipe request with the exact text; direct and indirect injection; applied preference announced. "Checkout with missing card" moves to P4.
    - [ ] **Runner**: `evals/run_evals.py`, run through `uv run --project backend`, in-process against the local seeded and indexed Compose stack, real Anthropic and OpenAI providers through the cost ledger and caps; prints pass/fail, exits non-zero on any failure; summary in `evals/RESULTS.md`, updated by hand. Never collected by pytest, never in `ci.yml`.
    - [ ] **Manual test** (N16): one MT- entry for the first real run on the desktop with real keys, recording the cost from `usage_ledger`.
- **Out of scope:**
  - Voice (P5), cart and checkout and their prompt rules (P4), the assistant screen (GH-23).
  - Image bytes and URLs (Q-019, tied to Q-001); the 90-day purge (Q-018).
  - Langfuse traces, per-stage latency logs (P5), a per-minute message rate limit (N17: suggestions).
  - Streaming model tokens to the client before the guard (B1 (b), rejected).
- **Tickets covered:** GH-21 (Fixes) · GH-26 (Fixes, sub-issue, stacked PR into this branch) · GH-27 (Fixes, sub-issue, stacked PR into this branch). No blocked-by between GH-26 and GH-27; GH-23 stays blocked by GH-21.
- **Constraints that apply:**
  - D-007 — Haiku 5.5 from `LLM_MODEL`, with tools and streaming.
  - D-010 — prices, stock and totals only from the DB; the guard rejects unverified numbers.
  - D-018 — no memory across sessions; a reconnect is a new session.
  - D-019 — every paid call in the ledger; at a cap, no paid call and the fixed text.
  - D-020 — transcripts only; 90 days (purge: Q-018).
  - D-021 — Romanian replies; English code, docs, error messages and prompt instructions.
  - D-024 — bigint ids.
  - C-001 — new routes, error envelope, Evidence.
  - C-002 — event payloads in `docs/API.md`; a breaking change bumps `v`.
  - C-003 — final-reply shape (`refused`: PROPOSAL at gate B); max 6 tool calls.
  - PATTERN-001 — money in bani.
  - PATTERN-003 — tool results are quoted data.
  - PATTERN-004 — the guard runs before anything is shown.
  - PATTERN-005 — refusal, safe reply and limit text in `texts.py`.
  - PATTERN-006 — every WebSocket message validated with Pydantic, `extra="forbid"`.
  - PATTERN-007 — WebSocket and route auth in dependencies.
  - PATTERN-011 — caps before, ledger after.
  - PATTERN-012 — LLM mocked in CI.
  - PATTERN-015 (candidate) — API tests with the DB: httpx AsyncClient + ASGITransport.
  - PATTERN-018 (candidate) — the paid-call ledger row in its own session.
  - PATTERN-019 (candidate) — tests guard against the real Anthropic client.
  - Q-001 — no images in the seed. Q-013 — cap default 1 EUR. Q-018 — purge. Q-019 — image bytes.
- **Notes for the planner (product owner, from the code):** `get_current_user` reads only the `Authorization` header, so the socket needs its own check reusing `decode_access_token`; `app.state` holds only the sessionmaker (no LLM or embedding provider built in the api yet); `metered_llm_stream` raises `LlmConfigError` before yielding and must be consumed with `aclosing`; no shipping constants exist in `app/` yet; the seed shipping policy says "19,99 lei … 200 lei"; `messages.created_at` is the transaction's `now()` and can tie (order by `id`).
- **Where the code is:**
  - GH-21 core: `backend/app/agent/` — `llm.py`, `metered.py` (extended: `output_format`, `tool_choice`), `texts.py` (+ refusal, safe reply), new `reply.py`, `guard.py`, `prompt.py`, `orchestrator.py` (`run_turn`, the interface GH-26/GH-27 use); new `backend/app/orders/pricing.py` (shipping constants). Reused as is: `tools.py` (`TOOLS`, `run_tool`, `tool_context_for`), `app/usage/ledger.py`, `app/search/` (`QueryEmbeddingCache`). Tests: `backend/tests/test_guard.py`, `test_reply.py`, `test_prompt.py`, `test_orchestrator.py`, `agent_data.py`, `stubs.py`.
  - GH-26: new `backend/app/api/assistant.py` (`/ws/assistant`, runtime), `backend/app/api/products.py`, `backend/app/schemas/assistant.py`, `backend/app/schemas/products.py`, `backend/app/agent/conversation.py`; `backend/app/main.py` (lifespan runtime, routers); `docs/API.md`. Reused: `app/auth/tokens.py` (`decode_access_token`), `app/auth/dependencies.py` (`CurrentUser`), `app/errors.py`, `check_utterance_caps`. Tests: `backend/tests/ws.py` (ASGI WebSocket driver), `test_ws_auth.py`, `test_ws_protocol.py`, `test_ws_turns.py`, `test_products_api.py`, `test_assistant_runtime.py`.
  - GH-27: new `evals/run_evals.py`, `evals/scenarios/*.yaml`, `evals/RESULTS.md`; `backend/pyproject.toml`/`uv.lock` (`pyyaml` dev); `backend/tests/test_eval_scenarios.py`; `docs/agents/MANUAL-TESTS.md` (MT-003).
- **Ownership:** integration owner: conductor (ledger, ARCHITECTURE, AGENTS.md, journal, pushes) · GH-21 core: one builder on `feat/agent-turn-GH-21` · then, in parallel after the core's review round: GH-26 builder on `feat/assistant-ws-GH-26` and GH-27 builder on `feat/assistant-evals-GH-27` (stacked PRs into `feat/agent-turn-GH-21`; disjoint files). Test author first for each part.
- **Verify with:**
  - `cd backend && uv sync && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest` (Docker for the DB tests)
  - focused: `uv run pytest tests/test_guard.py tests/test_reply.py tests/test_prompt.py tests/test_orchestrator.py tests/test_llm_provider.py tests/test_metered_llm.py` (GH-21); `uv run pytest tests/test_ws_auth.py tests/test_ws_protocol.py tests/test_ws_turns.py tests/test_products_api.py tests/test_assistant_runtime.py` (GH-26); `uv run pytest tests/test_eval_scenarios.py` (GH-27)
  - `python3 docs/agents/tools/ledger-lint.py`; `PREFIX=GH python3 .github/scripts/team-checks.py --branch <branch> --base <base>`
  - manual, GH-27 only (MT-003, real keys, never CI): `uv run --project backend python evals/run_evals.py`

## Resume here ⏯
**Gate C** for the delivery. GH-26 (PR #29, `45a092c`) and GH-27 (PR #30, `87245a4`) built, reviewed once (pass, no blocking findings), pushed; deferred findings in each PR's Observations. User decides: merge #29 and #30 into `feat/agent-turn-GH-21`, then PR #25 into `main`. Then GH-22 (assistant screen design), GH-23 (P3c screen). MT-003 (real evals) is the user's, at the end.

## Summary of work so far
- 2026-11-30 — Fast lane. GH-26 built (1988 tests) and GH-27 built (23 eval-file tests, full suite green); one review round each: pass, no blockers. Conductor: C-002 applied (PROPOSAL 3, Confirmed), C-001 Evidence, ARCHITECTURE, AGENTS.md layout and eval command, PR descriptions. User: only critical fixes now, the rest at the end.
- 2026-11-29/30 — Plan approved at gate B (A1–A31); tests first; core built; review rounds 1 and 2 with the tuning decisions in the Decisions log; GH-26 and GH-27 branches and draft PRs opened.
- 2026-11-29 — Product owner coverage report; gate A answered ("accept tot"): B1–B9 and N1–N17 as recommended; split B9 (b): GH-26 (P3b-2) and GH-27 (P3b-3) created as sub-issues of GH-21; Q-019 recorded (image bytes, B7).

## Approach
Plan: `docs/agents/tasks/GH-21/PLAN.md` (one plan, three parts, stacked PRs).
- **GH-21 core (L):** `run_turn` runs a bounded loop over `metered_llm_stream` with `TOOLS` and a structured final reply (`output_config.format` next to the tools; Anthropic reference: python/claude-api/tool-use.md "Using Both Together"); each `tool_use` block counts toward 6; the last call keeps the same `tools` under `tool_choice: none` (Haiku 5.5 rejects replayed thinking after a `tools` change). A pure guard checks ids (exist, session-known), names and brands (fold + difflib ≥ 0.85, seed-tuned), money in bani (Romanian formats, this turn's `price_minor` ∪ 1999, 20000) and stock (adjacency); one regeneration with English feedback, then the safe reply; `refused` or an API refusal → the fixed text. Events: tools as they run, then speech, ui, end.
- **GH-26 (M):** `/ws/assistant` with Origin check, `session.start {access_token}` within 10 s (else 4401), protocol v1 validation, one turn at a time in a task (cancel = task cancel), persistence of user, tool and assistant rows, test 22 end to end, card data read fresh; `GET /products/{id}` and `/images`; tests through an in-repo ASGI WebSocket driver.
- **GH-27 (S):** six YAML scenarios and an in-process runner on `run_turn` with real providers through the ledger and caps; manual only (MT-003).
- PROPOSALs at gate B: C-003 (`refused`, budget detail), PATTERN-004 (shape, Example), C-002 (connect rules, payload pointer). 31 assumptions (A1–A31), none changes an existing test assertion.

## Cumulative file manifest 📁
| Action | Path | Purpose / what changed |
|---|---|---|
| add | docs/agents/tasks/GH-21/OVERVIEW.md | Context brief from gate A; planner fields (where, ownership, verify, approach) |
| add | docs/agents/tasks/GH-21/PLAN.md | the delivery plan (GH-21, GH-26, GH-27) |
| add | docs/agents/tasks/GH-26/OVERVIEW.md, docs/agents/tasks/GH-27/OVERVIEW.md | stubs, delivered in GH-21 |
| modify | docs/agents/OPEN-QUESTIONS.md | Q-019 added |

## Manual verification 🔧
GH-27: one MT- entry for the first real eval run (desktop, real keys). GH-21 and GH-26: none planned (no manual-test path changes).

## Decisions log 🧭
- **2026-11-30 — Only critical fixes (user: "focus on the main build steps … only fix critical stuff")** — non-blocking review findings go to the PR Observations and wait until the whole project is built and tested by the user.
- **2026-11-30 — Core review round 2 decisions (user: "go with the recommended one for both")** — (1) the quoted-data stock skip looks only at this turn's tool results, not the whole session; (2) a stock claim allows `mai`/`doar`/`numai`/`încă` between the verb and N ("Mai avem doar 3 în stoc"). The user also said "from now on NO more full lanes": GH-26 and GH-27 continue in the fast lane (builder writes the failing tests first; one review round).
- **2026-11-29 — Stock form, option (b) (user: "da")** — refines point (3) of the round-1 tuning so the approved `test_stock_claims` rows hold: only the bare `stoc N` is dropped; `stoc: N` and `stoc(ul) e/este (de) N` stay claims; `N (în|pe) stoc` is a claim only right after a verb (`avem`, `are`, `sunt`, `e`, `este`). Rejected: (a) changing the existing rows to the literal rule.
- **2026-11-29 — A7/A9 tuned after review round 1 (user: "da")** — (1) a fuzzy brand match counts only when the matched window is at least as long as the brand, and "adidas" matches exactly only (Romanian "adidași" must not read as Adidas; "lumină" must not read as Luminarc); (2) a stock-shaped phrase whose folded text occurs in this session's tool results (e.g. a variant `pack: "8 bucăți"`) is quoted data, not a claim; (3) the `stoc … N` form is dropped and `N în stoc` needs a verb (`e`/`este`). Test author first, then the builder. Rejected: leaving the false positives to the evals.
- **2026-11-29 — A9 refined (user: "alege a")** — a stock-shaped phrase ("N bucăți") inside a matched catalog product name is not a stock claim (seed names: "Master Seal Fresh, 3 bucăți", "MAJGULL, set de 2 bucăți", "Islande, 6 bucăți", "BUMERANG …, set de 8 bucăți"). Rejected: leaving it to the evals. Test author first, then the builder.
- **2026-11-29 — Gate A (user: "accept tot")** — every recommendation accepted:
  - B1 (a): the guard runs on the complete reply; the approved speech is sent as `agent.text.delta` afterwards. Rejected: token streaming with retraction (contradicts PATTERN-004).
  - B2 (a): optional `refused` field; the orchestrator sends the fixed refusal text; API refusal stop → same text. C-003 PROPOSAL at gate B. Rejected: exact text in the prompt (PATTERN-005); a `refuse()` tool.
  - B3 (a): `session.start {access_token}` within 10 s, else close 4401; token checked once per session; `Origin` = `APP_ORIGIN`. Rejected: subprotocol header; query string (logged by uvicorn).
  - B4 (a): ids session-known; speech scanned for catalog names and brands (fuzzy). Rejected: checking only `product_refs` names.
  - B5 (a): each `tool_use` block counts; over-budget calls get a `tool_error`, then one LLM call without tools. Rejected: counting rounds; safe reply at the bound.
  - B6 (a): `ui.show_products` carries card data from the DB; `GET /products/{id}` the same plus category, description, attributes. Rejected: ids only.
  - B7 (a): images without URL; Q-019 recorded. Rejected for now: presigned URLs, proxy route.
  - B8 (a): `ui.show_images` queued until the guard passes.
  - B9 (b): split into GH-21 core + GH-26 + GH-27, stacked on this branch. Rejected: one XL PR.
  - N1–N17 defaults as proposed (folded into the acceptance criteria above).
- **2026-11-29 — GH-26 text** — "as decided at GH-21 gate A" replaced in the ticket by the B3 (a) decision itself, at the conductor's request, so the ticket stands alone.

## Open questions / blockers
- [ ] Q-019 — how the client gets image bytes (not blocking; no images in the seed).
- [ ] Q-001 — product image source. Q-013 — daily cap vs monthly budget. Q-018 — purge owner.

## Links
- Ticket: https://github.com/Sergiu1809/shopy/issues/21
- Sub-issues: https://github.com/Sergiu1809/shopy/issues/26 · https://github.com/Sergiu1809/shopy/issues/27
- PR: https://github.com/Sergiu1809/shopy/pull/25
