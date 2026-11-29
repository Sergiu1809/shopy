---
ticket: GH-15
type: task
parent:
covers: []
delivered_in:
title: "P2c: Admin index status and reindex"
status: in-review
lane: full
branch: feat/index-admin-GH-15
pr: https://github.com/Sergiu1809/shopy/pull/19
design_refs: []
summary: "POST /admin/reindex, POST /admin/products/{id}/reindex, GET /admin/index-status over the GH-13 outbox and kb_chunks; docs/API.md examples"
created: 2026-11-29 14:35
updated: 2026-11-29 14:35
---

# GH-15 — P2c: Admin index status and reindex

## Goal
The admin sees which products are indexed and can trigger a reindex, over the outbox
and index that GH-13 keeps current (brief §11, §14, §19 P2). This closes P2.
Ticket: https://github.com/Sergiu1809/shopy/issues/15

## Context brief 🧾
- **Acceptance criteria (approved, GH-15; ticket text + gate A answers 2026-11-29, user: "accept tot", every recommendation accepted):**
  - [ ] **`POST /admin/reindex`** (B1 (a)): enqueues every source through the existing `enqueue_full_reindex(session)`: every product, every product's reviews, every policy, with reason `full`. Response `202 Accepted` with `{"enqueued": <number of outbox rows>}`; no job ID. It always enqueues, even when rows are already pending (duplicates allowed, GH-13 N4); the worker skips unchanged text, so a repeat makes no paid call. No request body (N5: a body sent is ignored). No rate limit (N4).
  - [ ] **`POST /admin/products/{id}/reindex`** (B2 (a), B3 (a)): enqueues two rows, the product (`product`) and its reviews (`reviews`, source_id = product id), both with reason `full`, through the existing `enqueue`. Response `202 Accepted` with `{"enqueued": 2}`. An unknown product gives 404 `not_found` "Product not found."; the path ID follows GH-6 (1…2^63−1, otherwise 422). It doesn't change `products.version` and doesn't lock the product row. No migration (the reason CHECK stays as it is). No request body (N5), no rate limit (N4).
  - [ ] **`GET /admin/index-status`** (B4 (a)):
    - **Paging** as `GET /admin/products`: `limit` 1–100 (default 50), `offset` (default 0), ordered by product `id`, with `total` (the number of products). No filters (N2).
    - **Each item:** `product_id`, `name`, `current_version` (`products.version`), `indexed_version` (`kb_chunks.source_version` of the product's `product` chunk; `null` = never indexed), `up_to_date` (`indexed_version == current_version`), then
      - `product`: `{pending, given_up, last_error}` for the `product` source;
      - `reviews`: `{chunks, pending, given_up, last_error}` for the `reviews` source (`chunks` = its number of `kb_chunks` rows; reviews have no version, GH-13 N2).
    - **Row states** (GH-13 worker): pending = `done_at` NULL and `attempts` < 5 (this includes rows blocked by the cap or missing config: attempts 0, `last_error` set); given up = `done_at` NULL and `attempts` ≥ 5.
    - **`given_up`** counts a given-up row only while no later row of the same source (by `enqueued_at`, `id`) has finished (`done_at` set).
    - **`last_error`**: the `last_error` of the newest row that isn't done (pending or given up) for that source; `null` when every row of the source is done. Returned verbatim, max 500 characters, no secrets (GH-13 gate C, N1 kept) (N7).
    - **`summary`** over everything, not the page: `{products, up_to_date, outdated, not_indexed, pending_rows, given_up_rows}`. `outdated` = has a product chunk whose version differs from the current one; `not_indexed` = no product chunk. `pending_rows` and `given_up_rows` count every source type, including policies and the rows of deleted products (given-up rows under the same "no later finished row" rule).
    - No per-policy list (N1), no `last_indexed_at` (N3).
  - [ ] **Admin only** (PATTERN-007): the three routes sit on the `/admin` router; `tests/test_admin_access.py` covers them on its own (401 no token, 403 customer, `require_admin` in the dependencies).
  - [ ] **P2 done-when** (brief §19; N6 list): one API-level test: PATCH product A → `GET /admin/index-status` shows only A outdated with a pending row → the worker runs (stub provider) → A is up to date again and no other product changed. GH-13 test 20 already covers the unit level.
  - [ ] **`docs/API.md`**: a new "Admin · index" section with request and response examples for the three routes, and the 202 status in the conventions. C-001 needs no PROPOSAL (its Shape lists the brief §14 routes, these included); only its Evidence line gains the routes, which removes its Confirmed line until gate B re-confirms it.
  - [ ] **Manual test** (N6): none. No path in `.github/manual-test-paths` changes; the PR says "Manual test: not needed".
- **Out of scope:** any admin UI (Q-008); a per-policy status list (N1, suggestion only); filters on index-status (N2, suggestion only); `last_indexed_at` (N3); rate limits on the admin routes (N4); a new outbox reason value or any migration (B3); forcing a paid re-embedding of unchanged text (D-006: the hash skip stays); closing or resetting given-up rows (a new row is the retry, GH-13 N5).
- **Tickets covered:** GH-15 (Fixes)
- **Constraints that apply:**
  - D-004 — one Postgres database; the outbox table is the queue.
  - D-006 — reindex only through outbox rows; unchanged text makes no paid call; price and stock are never indexed.
  - D-019 — no embedding call in the API; the worker gates every paid call against the cap.
  - D-021 — English in API messages and docs.
  - D-024 — bigint IDs; path IDs 1…2^63−1.
  - C-001 — one error envelope (401/403/404/422); examples in `docs/API.md`; Evidence update, re-confirmed at gate B.
  - PATTERN-006 — query and path parameters validated by Pydantic/FastAPI.
  - PATTERN-007 — router-level `require_admin`; brief test 15.
  - PATTERN-008 — SQLAlchemy with bound parameters only.
  - PATTERN-010 — enqueue in the request's transaction; never call the embedding API from a handler.
  - PATTERN-012 / PATTERN-019 (candidate) — the stub provider in tests; the real OpenAI client is never built.
  - PATTERN-015 (candidate) — API tests with httpx `AsyncClient` + `ASGITransport`.
  - Q-008 — no admin UI. Q-013 — cap default 1 EUR (not blocking). Q-017 — products are hard-deleted, so their outbox rows can name missing sources.
- **Where the code is:** `backend/app/api/admin.py` (the `/admin` router with router-level `require_admin`; `_product` for the 404, `ProductId`, the `list_products` paging parameters to copy), `backend/app/indexing/outbox.py` (`enqueue`, `enqueue_full_reindex`; gains `MAX_ATTEMPTS`), new `backend/app/indexing/status.py` (row states, `read_index_status`), new `backend/app/schemas/indexing.py` (response models; `ProductPage` in `backend/app/schemas/catalog.py` is the paging model mirrored), `backend/app/models/indexing.py` (`KbChunk`, `ReindexOutbox`), `backend/worker/process.py` (`MAX_ATTEMPTS` re-exported, claim order `(enqueued_at, id)`), tests in `backend/tests/` (`test_admin_access.py` matrix unchanged, `test_admin_products.py` `ROUTES` +1 (A1), new `test_admin_index.py` and `test_admin_index_worker.py`; helpers in `indexing_data.py`, `stubs.py`, fixtures `indexing_db`/`indexing_sessionmaker` in `conftest.py`), `docs/API.md`, `docs/agents/CONTRACTS.md` (C-001 Evidence).
- **Ownership:** one builder (no parallel workers): test author first (both new test files red, the A1 `ROUTES` edit), then the builder for every code and doc file in PLAN.md → Files.
- **Verify with:** the new tests `cd backend && uv run pytest tests/test_admin_index.py tests/test_admin_index_worker.py tests/test_admin_access.py tests/test_admin_products.py tests/test_worker.py`, then the full suite: `cd backend && uv sync && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest` (DB tests need Docker) · `python3 docs/agents/tools/ledger-lint.py`

## Resume here ⏯
In review: PR #19 marked ready on 2026-11-29. Merging is the developer's; then move GH-15 to done in STATE (first commit of the next ticket). P2 is complete with it.

## Summary of work so far
- 2026-11-29 — Product owner coverage report; gate A answered ("accept tot"): every recommendation (B1–B4, N1–N7) accepted; no subtasks.
- 2026-11-29 — planner: PLAN.md (size M, lower end); gate B approved ("aprob tot") with A1–A10; C-001 re-confirmed (b7a9bfc).
- 2026-11-29 — tests first: 53 tests, red; exactly the A1 assertion changed; found the admin access matrix checked only `/admin/__probe` (2024032). The user approved fixing it in this PR (05ead78).
- 2026-11-29 — builder: matrix fix (5e82641), MAX_ATTEMPTS move (40dcffe), index status read (c8e572a), routes (1450a93), API docs and C-001 evidence (006991e), architecture and layout (b2695db); 1039 passed; 0 assertions changed; no mechanical fixes.
- 2026-11-29 — review round 1: pass, no findings.
- 2026-11-29 — gate C: PR #19 marked ready; GH-15 in review.

## Approach
See `PLAN.md`. Three routes on the `/admin` router: `POST /admin/reindex` (`enqueue_full_reindex`, 202 `{"enqueued": n}`), `POST /admin/products/{id}/reindex` (`_product` 404 check, two `enqueue` rows with reason `full`, 202 `{"enqueued": 2}`), `GET /admin/index-status` (`read_index_status` in new `app/indexing/status.py`: six bound-parameter reads; pending/given-up as SQL expressions over `MAX_ATTEMPTS`, given up only without a later finished row by `(enqueued_at, id)`; `last_error` via `DISTINCT ON`). Response models in new `app/schemas/indexing.py`. `MAX_ATTEMPTS` moves to `app/indexing/outbox.py` (worker re-exports). Tests on the rolled-back session plus one committed-database test with the stub worker for the P2 done-when. One builder. Size M (lower end).

## Cumulative file manifest 📁
| Action | Path | Purpose / what changed |
|---|---|---|
| add | docs/agents/tasks/GH-15/OVERVIEW.md | Context brief from gate A |
| add | docs/agents/tasks/GH-15/PLAN.md, TESTS.md, log_2026-11-29_1730.md | plan (gate B), acceptance points → tests, session log |
| modify | docs/agents/STATE.md, docs/agents/tasks/GH-14/OVERVIEW.md | GH-14 done; GH-15 row |
| add | backend/tests/test_admin_index.py, test_admin_index_worker.py | tests first |
| modify | backend/tests/test_admin_products.py | A1: `ROUTES` gains the per-product reindex route |
| modify | backend/tests/test_admin_access.py | in-delivery fix: the matrix walks included routers |
| add | backend/app/indexing/status.py, backend/app/schemas/indexing.py | index status read and response models |
| modify | backend/app/api/admin.py | three routes |
| modify | backend/app/indexing/outbox.py, backend/worker/process.py | `MAX_ATTEMPTS` defined in the outbox module, re-exported by the worker (A3) |
| modify | docs/API.md, docs/agents/CONTRACTS.md | Admin · index section, 202 convention; C-001 Evidence, Confirmed 2026-11-29 |
| modify | AGENTS.md, docs/agents/ARCHITECTURE.md | layout and architecture lines |

## Manual verification 🔧
None: no manual-test path changes; the stub-provider tests cover the behaviour (N6).

## Decisions log 🧭
- **2026-11-29 — In-delivery fix (user: "da, reparăm în PR-ul ăsta")** — `tests/test_admin_access.py` lists only top-level `app.routes`; with FastAPI 0.163.2 included routers are one `_IncludedRouter` entry, so brief test 15 checked only `/admin/__probe`, never the GH-6 routes. The builder makes `admin_routes()` and the route lookup walk included routers. Reproduction: `test_admin_index.py::test_admin_matrix_includes_the_product_routes` (2024032). Widens the matrix; weakens nothing. Rejected: a separate ticket.
- **2026-11-29 — B1 `POST /admin/reindex` answers `202 {"enqueued": n}` and always enqueues every source** — Why: reuses `enqueue_full_reindex` unchanged; duplicates are allowed (GH-13 N4) and the hash skip makes a repeat cost rows, not paid calls. Rejected: 200; counts per source type (changes the helper); skipping sources with a pending row.
- **2026-11-29 — B2 The per-product reindex enqueues the product and its reviews; `202 {"enqueued": 2}`; 404 for an unknown product** — Why: reviews have no write route, so this is the only way to refresh one product's review chunks short of a full reindex. Rejected: the product only.
- **2026-11-29 — B3 Reason `full` for the per-product reindex** — Why: an on-demand rebuild, not an edit; the worker never reads the reason; no migration. Rejected: `update` (looks like an edit); a new `manual` value (migration 0004).
- **2026-11-29 — B4 index-status: paged as `/admin/products`, per-product `product` and `reviews` blocks, a global `summary`; `last_error` from the newest row that isn't done; a given-up row counts only while no later row of that source finished** — Why: 200 products need paging and an at-a-glance total; given-up rows are never closed, so without the rule one old failure would show forever. Rejected: the literal minimal shape (no reviews, no summary, no given-up split).
- **2026-11-29 — N1–N7 defaults accepted as proposed:**
  - N1: no per-policy list; policy rows count in the summary.
  - N2: no filters on index-status.
  - N3: no `last_indexed_at`.
  - N4: no rate limit on the reindex routes.
  - N5: no request body on the POSTs.
  - N6: no manual test; one API-level test for the P2 done-when.
  - N7: `last_error` returned verbatim (≤ 500 characters, no secrets); a future admin UI renders it as plain text (PATTERN-009).

## Open questions / blockers
- [ ] Q-013 — daily cap vs monthly budget (default 1 EUR/day; not blocking).

## Links
- Ticket: https://github.com/Sergiu1809/shopy/issues/15
- PR: https://github.com/Sergiu1809/shopy/pull/19
