# Plan — GH-15 P2c: Admin index status and reindex

> Written by /plan (planner agent, 2026-11-29); the gate B calls are recorded below by /start.

## Size
**M (lower end).** Three routes on the existing `/admin` router, one read module
(`app/indexing/status.py`: six SQL statements with exact row-state rules), one response
schema file, one constant moved, about 35 tests, docs. No migration, no worker
behaviour change, no new dependency or environment variable, no contract shape change.
Smaller than GH-14 (no new SQL machinery); what keeps it above S is the given-up rule
and the tests that pin it.

## Repos · branches
`feat/index-admin-GH-15` (draft PR #19 into `main`)
Tickets covered: GH-15 (Fixes)

## Approach

### Routes (`backend/app/api/admin.py`, router-level `require_admin` already applies)
```python
@router.post("/reindex", status_code=202)
async def reindex_all(db: Session) -> ReindexOut:
    count = await enqueue_full_reindex(db)
    await db.commit()
    return ReindexOut(enqueued=count)

@router.post("/products/{product_id}/reindex", status_code=202)
async def reindex_product(product_id: ProductId, db: Session) -> ReindexOut:
    product = await _product(db, product_id)          # 404 "Product not found."; no lock (B2)
    await enqueue(db, "product", product.id, "full")  # B3: reason full
    await enqueue(db, "reviews", product.id, "full")
    await db.commit()
    return ReindexOut(enqueued=2)

@router.get("/index-status")
async def index_status(
    db: Session,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=BIGINT_MAX)] = 0,
) -> IndexStatusPage:
    return await read_index_status(db, limit=limit, offset=offset)
```
- No body parameter on either POST, so FastAPI never reads the body (N5: any body,
  even text that is not JSON, is ignored). No rate limit (N4).
- `ProductId` and the paging parameters are the existing ones (PATTERN-006, D-024):
  0, −1, 2^63, `abc` → 422; `limit` 0/101, `offset` −1/2^63 → 422.
- The per-product route never touches `products.version` or `updated_at` (it only adds
  two outbox rows). A product deleted between the check and the commit leaves two rows
  naming a missing source; the worker already handles that (deletes chunks, done).
- The module docstring gains one paragraph: the index routes (GH-15).

### Row states (`backend/app/indexing/status.py`, SQLAlchemy Core, bound values, PATTERN-008)
`MAX_ATTEMPTS = 5` moves from `worker/process.py` to `app/indexing/outbox.py` (A3);
`worker/process.py` imports it as `from app.indexing.outbox import MAX_ATTEMPTS as MAX_ATTEMPTS`
(explicit re-export: `test_worker.py` keeps importing it from `worker.process`, mypy
strict accepts it). The worker's behaviour is unchanged.
```python
o = ReindexOutbox; later = aliased(ReindexOutbox)
NOT_DONE  = o.done_at.is_(None)
PENDING   = and_(NOT_DONE, o.attempts < MAX_ATTEMPTS)
SUPERSEDED = exists().where(
    later.source_type == o.source_type, later.source_id == o.source_id,
    later.done_at.is_not(None),
    tuple_(later.enqueued_at, later.id) > tuple_(o.enqueued_at, o.id))
GIVEN_UP  = and_(NOT_DONE, o.attempts >= MAX_ATTEMPTS, ~SUPERSEDED)
```
"Later" is the worker's claim order `(enqueued_at, id)`; rows of one transaction share
`enqueued_at` (= `now()` of that transaction), so `id` breaks the tie.

### `read_index_status(db, *, limit, offset) -> IndexStatusPage` (six statements, READ COMMITTED, A9)
1. **Product summary** over every product: `products LEFT JOIN kb_chunks c ON c.source_type = 'product' AND c.source_id = products.id AND c.chunk_index = 0` (A6) →
   `count(*)`, `count(*) FILTER (c.source_version = products.version)`,
   `count(*) FILTER (c.id IS NOT NULL AND c.source_version IS DISTINCT FROM products.version)`,
   `count(*) FILTER (c.id IS NULL)` → `products, up_to_date, outdated, not_indexed`.
   `total` = `products` (one count, so they always agree, A5).
2. **Outbox summary** over every row, every source type (policies and deleted products
   included): `SELECT count(*) FILTER (PENDING), count(*) FILTER (GIVEN_UP) FROM reindex_outbox WHERE done_at IS NULL`.
3. **Page:** `products.id, name, version, c.source_version` with the same outer join,
   `ORDER BY products.id LIMIT :limit OFFSET :offset`.
4. **Row counts for the page** (skipped when the page is empty):
   `SELECT source_type, source_id, count(*) FILTER (PENDING), count(*) FILTER (GIVEN_UP) FROM reindex_outbox WHERE source_type IN ('product','reviews') AND source_id IN (:ids) AND done_at IS NULL GROUP BY 1, 2`.
5. **`last_error` for the page:** `SELECT DISTINCT ON (source_type, source_id) source_type, source_id, last_error … WHERE source_type IN (…) AND source_id IN (:ids) AND (PENDING OR GIVEN_UP) ORDER BY source_type, source_id, enqueued_at DESC, id DESC`
   (`postgresql.distinct_on`; `select().distinct(cols)` is deprecated in SQLAlchemy 2.1).
   The newest counted row's `last_error`, even when that is NULL (a fresh row that has
   not failed yet). A given-up row with a later finished row is not "not done" for this
   purpose (A2). No row → `null`.
6. **Reviews chunks for the page:** `SELECT source_id, count(*) FROM kb_chunks WHERE source_type = 'reviews' AND source_id IN (:ids) GROUP BY 1`.
Python assembles the items in page order; missing groups are 0 / `null`.
`up_to_date = indexed_version is not None and indexed_version == current_version`.

Verified on Postgres 16 (the dev `db` container, temp table): an old given-up row with
a later done row counts 0 and gives no `last_error`; a done row older than a given-up row
does not supersede it; the newest row is chosen by `enqueued_at` before `id`.

### Response models (`backend/app/schemas/indexing.py`, new; A4, A10)
```python
class ReindexOut(BaseModel):      enqueued: int
class SourceStatus(BaseModel):    pending: int; given_up: int; last_error: str | None
class ReviewsStatus(BaseModel):   chunks: int; pending: int; given_up: int; last_error: str | None
class IndexStatusItem(BaseModel): product_id: int; name: str; current_version: int
                                  indexed_version: int | None; up_to_date: bool
                                  product: SourceStatus; reviews: ReviewsStatus
class IndexSummary(BaseModel):    products: int; up_to_date: int; outdated: int
                                  not_indexed: int; pending_rows: int; given_up_rows: int
class IndexStatusPage(BaseModel): items: list[IndexStatusItem]; total: int; summary: IndexSummary
```
`last_error` is returned verbatim (≤ 500 characters, written by the worker without
secrets; N7).

### Rejected
- Status queries inside `admin.py`: it is the catalog write module; the read rules sit
  next to the outbox they describe (`app/indexing/`).
- Importing `MAX_ATTEMPTS` from `worker.process` into `app/`: `app` would depend on
  the worker package.
- One big SQL with lateral joins per source: harder to read and test than six small
  statements on ≤ 100 ids.
- REPEATABLE READ for the GET: the rolled-back test session already has an open
  transaction, so the isolation level cannot be set per request there (A9).

## Files
| Action | Path | What |
|---|---|---|
| edit | `backend/app/api/admin.py` | three routes; docstring paragraph; imports `enqueue_full_reindex`, `read_index_status`, the schemas |
| add | `backend/app/indexing/status.py` | row-state expressions, `read_index_status` |
| edit | `backend/app/indexing/outbox.py` | `MAX_ATTEMPTS = 5` (moved, with its comment: given up after 5 failed attempts) |
| edit | `backend/worker/process.py` | `MAX_ATTEMPTS` imported (re-exported) instead of defined |
| add | `backend/app/schemas/indexing.py` | the six response models |
| add | `backend/tests/test_admin_index.py` | the tests below (rolled-back session, PATTERN-015) |
| add | `backend/tests/test_admin_index_worker.py` | the P2 done-when test on a committed database with the worker |
| edit | `backend/tests/test_admin_products.py` | `ROUTES` gains `("post", "/admin/products/{product_id}/reindex")` (A1: an existing assertion changes) |
| edit | `docs/API.md` | "Built so far" line; 202 in Conventions; new "Admin · index" section |
| edit | `docs/agents/CONTRACTS.md` | C-001 Evidence names the index routes; its Confirmed line goes until gate B re-confirms |
| edit | `docs/agents/ARCHITECTURE.md` | status note (P2c, GH-15); Parts: routers (`admin.py` index routes), indexing (`status.py`); Reindex flow step 4 (admin routes) |
| edit | `AGENTS.md` | §3: "P2c adds the admin index routes (GH-15)" |
| — | `backend/tests/test_admin_access.py`, `test_worker.py`, `test_outbox_hooks.py`, `test_reindex_all.py`, migrations, `.env.example`, `docker-compose.yml` | unchanged |

## Acceptance points → tests
`test_admin_index.py` uses the `client`, `session`, `make_user`, `auth_header` fixtures
and local `catalog`/`admin` fixtures and Core-insert helpers copied from
`test_admin_products.py` (as `test_outbox_hooks.py` does); chunks are inserted with
`insert(KbChunk)` (`embedding=stub_vector(...)`), outbox rows with `insert(ReindexOutbox)`
and explicit `enqueued_at`, `attempts`, `last_error`, `done_at`. The rolled-back
database is empty at each test's start, so counts are exact; outbox rows are still
compared "newer than the starting id" as in `test_outbox_hooks.py`.

| # | Acceptance point | Test kind | Not automated? why |
|---|---|---|---|
| 1 | The three routes are admin-only: 401 without a token, 403 for a customer, `require_admin` in the dependencies | `test_admin_access.py` unchanged (its matrix enumerates `app.routes`, path ids filled with 1, no body); `test_admin_index.py::test_index_routes_are_in_the_admin_matrix` asserts the three `(method, path)` pairs are in `ADMIN_ROUTES` | — |
| 2 | OpenAPI lists the new routes | `test_admin_products.py::test_openapi_lists_every_admin_product_route` (A1: `ROUTES` + 1); `test_admin_index.py::test_openapi_lists_the_index_routes` (`/admin/reindex` post, `/admin/index-status` get) | — |
| 3 | `POST /admin/reindex` → 202 `{"enqueued": n}` (exact keys); n = products + products + policies; the new rows are exactly `(product, id, full)`, `(reviews, id, full)` per product and `(policy, id, full)` per policy | `::test_full_reindex_enqueues_every_source` (3 products, 2 policies → 8) | — |
| 4 | Always enqueues: a second call while rows are pending adds the same rows again | `::test_full_reindex_repeats` (16 new rows after two calls) | — |
| 5 | Empty catalog → 202 `{"enqueued": 0}` | `::test_full_reindex_of_nothing` | — |
| 6 | No body: a JSON body or non-JSON text is ignored on both POSTs (still 202, same rows) | `::test_reindex_ignores_a_body` parametrized over both routes and `json={"x": 1}`, `content=b"not json"` | — |
| 7 | `POST /admin/products/{id}/reindex` → 202 `{"enqueued": 2}`; rows `(product, id, full)`, `(reviews, id, full)`; `products.version` and `updated_at` unchanged; other products get no row | `::test_product_reindex_enqueues_product_and_reviews` | — |
| 8 | Unknown product → 404 `not_found` "Product not found.", the id not echoed, no row enqueued | `::test_product_reindex_unknown_is_404` | — |
| 9 | Bad path id (`0`, `-1`, `2**63`, `abc`) → 422 `validation_error` with fields, no row | `::test_product_reindex_bad_id_is_422` parametrized | — |
| 10 | index-status shape: top keys `items, total, summary`; item keys exactly as specified; `product` keys `pending, given_up, last_error`; `reviews` keys `chunks, pending, given_up, last_error`; summary keys exact | `::test_index_status_shape` | — |
| 11 | Per item: `indexed_version` from the product chunk, `null` when none; `current_version` = `products.version`; `up_to_date` true only when equal (indexed old version → false; never indexed → false) | `::test_versions_and_up_to_date` (three products: current, outdated, not indexed) | — |
| 12 | Paging as `/admin/products`: ordered by id; `limit`/`offset`; default 50; `total` = all products; offset past the end → `items: []`, total and summary still there; bad `limit`/`offset` → 422 with `query.limit`/`query.offset` | `::test_index_status_pages_by_id`, `::test_index_status_default_limit_is_50` (51 products), `::test_index_status_past_the_end`, `::test_index_status_bad_paging_is_422` (same parameters as `test_bad_paging_is_422`) | — |
| 13 | Summary over everything, not the page: `products`, `up_to_date`, `outdated`, `not_indexed` count all products with `limit=1` | `::test_summary_is_over_every_product` | — |
| 14 | Row states: pending = not done and attempts < 5 (attempts 0 with `last_error` set, i.e. blocked, counts as pending); given up = not done and attempts ≥ 5; done rows count nowhere | `::test_row_states` (rows with attempts 0/0+error/4/5/7/done) | — |
| 15 | The given-up rule: a given-up row counts until a later row (by `enqueued_at`, then `id`) of the same source finishes; a finished row that is *earlier* does not cancel it; a later row that is only pending does not cancel it; a finished row of another source (reviews vs product, other id) does not cancel it | `::test_given_up_only_while_no_later_row_finished` parametrized; one case where the later row has a lower `id` but a later `enqueued_at` | — |
| 16 | `last_error`: the newest not-done row's (by `enqueued_at` desc, then `id` desc), including NULL from a fresh row; the `cap reached` text of a blocked row; `null` when every row is done or there is none; a superseded given-up row's error is not shown (A2) | `::test_last_error_is_from_the_newest_row_not_done` parametrized | — |
| 17 | `reviews`: `chunks` = number of reviews chunks of the product; its own pending/given_up/last_error, independent of the product source | `::test_reviews_block` | — |
| 18 | Policies and deleted products appear only in the summary: a pending policy row and a given-up row of a missing product id count in `pending_rows`/`given_up_rows` (same rule), never as items | `::test_policies_and_deleted_products_only_in_summary` | — |
| 19 | `last_error` returned verbatim, 500 characters kept whole | `::test_last_error_is_verbatim` (500-character text with quotes and `<script>`) | — |
| 20 | **P2 done-when (brief §19, N6):** on a committed database (`indexing_db`), API with `get_session` → the indexing sessionmaker (A8): 3 products indexed by the worker (stub, `IndexingConfig.from_env(ENV)`); `GET /admin/index-status` → all up to date, `pending_rows` 0; `PATCH /admin/products/{A}` (name) → status: only A `up_to_date` false, `indexed_version` = old, `current_version` = old + 1, `product.pending` 1, `summary.outdated` 1, `pending_rows` 1; drain the worker → exactly one embedding call, with A's new text only; status: all up to date, no pending rows; B's and C's chunks (id, `content_hash`, `source_version`) unchanged | `test_admin_index_worker.py::test_editing_one_product_reindexes_only_it` | — |
| 21 | No manual test (N6) | — | no path in `.github/manual-test-paths` changes |
| 22 | `docs/API.md` examples, C-001 Evidence | review at gate C | doc review |

Existing tests that stay green unchanged: `test_admin_access.py` (now also over the
three routes), `test_worker.py` (imports `MAX_ATTEMPTS` from `worker.process`, still
5), `test_outbox_hooks.py`, `test_reindex_all.py`, everything else.

## Sequencing
**One builder.** The routes, the status module and the schemas share `admin.py` and the
tests share fixtures; nothing is large or disjoint enough for parallel workers. No other
ticket's files are touched.
1. Test author: `test_admin_index.py`, `test_admin_index_worker.py` red; the A1 edit to
   `ROUTES` in `test_admin_products.py`.
2. Builder: `MAX_ATTEMPTS` move → `schemas/indexing.py` → `indexing/status.py` →
   routes → docs (`docs/API.md`, `CONTRACTS.md` C-001 Evidence, `ARCHITECTURE.md`,
   `AGENTS.md`) → `ledger-lint.py --fix`.
3. Verify: `cd backend && uv sync && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest`; `python3 docs/agents/tools/ledger-lint.py`.

## docs/API.md (content for the builder)
- "Built so far": add "the admin index routes (GH-15)".
- Conventions: one bullet — `202 Accepted` means the work is queued in the outbox, not
  done; the worker rebuilds the chunks later (only text that changed costs a call).
- New section **Admin · index** after "Admin · products" (same admin note: 401/403,
  ids 1…2^63−1, 404 "Product not found."):
  - `POST /admin/reindex` — no body (one sent is ignored); every product, every
    product's reviews and every policy; `202 Accepted` `{"enqueued": 405}`; repeats
    always enqueue again.
  - `POST /admin/products/{id}/reindex` — the product and its reviews;
    `202 Accepted` `{"enqueued": 2}`; `products.version` unchanged; 404 example.
  - `GET /admin/index-status?limit=2&offset=0` — paging as `/admin/products`; the
    response example:
```json
{"items": [{"product_id": 1, "name": "Hanorac Nike Club", "current_version": 3,
            "indexed_version": 3, "up_to_date": true,
            "product": {"pending": 0, "given_up": 0, "last_error": null},
            "reviews": {"chunks": 2, "pending": 0, "given_up": 0, "last_error": null}},
           {"product_id": 2, "name": "Espressor Philips", "current_version": 2,
            "indexed_version": 1, "up_to_date": false,
            "product": {"pending": 1, "given_up": 0, "last_error": "daily cost cap reached"},
            "reviews": {"chunks": 1, "pending": 0, "given_up": 0, "last_error": null}}],
 "total": 200,
 "summary": {"products": 200, "up_to_date": 198, "outdated": 1, "not_indexed": 1,
             "pending_rows": 1, "given_up_rows": 0}}
```
  - Field notes: `indexed_version` `null` = never indexed; pending = waiting or
    retrying (fewer than 5 failed attempts; includes rows held back by the cost cap or
    missing configuration); given up = 5 failed attempts, counted only until a later
    row of that source finishes (a new reindex is the retry); `last_error` = the
    newest unfinished row's error, plain text, ≤ 500 characters; `summary` covers every
    product and every outbox row, policies and deleted products included.

## C-001 Evidence edit (re-confirm at gate B)
`backend/app/api/admin.py` (`/admin` router; products and variants, GH-6)` →
`backend/app/api/admin.py` (`/admin` router; products and variants, GH-6; reindex and
index status, GH-15)`. Shape and Rules unchanged (brief §14 already lists the routes),
so no PROPOSAL. The edit removes C-001's `Confirmed: 2026-11-26` line; gate B
re-confirms it (`Confirmed: <gate B date>`).

## Manual test plan
None (N6).

## Design (UI only)
Not applicable: no screen (Q-008).

## Risks
- **Outbox growth.** Done rows stay forever and `reindex_outbox` has no index on
  `(source_type, source_id)`. Each full reindex adds ~405 rows; the status queries
  filter `done_at IS NULL` first and only given-up rows run the `NOT EXISTS`, so demo
  scale is fine. An index or a cleanup is a later ticket if it grows (no migration here, B3).
- **A pending row older than a finished one** (a failed row in backoff while a newer row
  of the same source succeeded) still counts as pending and its error shows: the worker
  will still run it (cheap: unchanged text makes no call). Literal to B4 (the rule is
  for given-up rows only).
- **Snapshot.** The six reads run at READ COMMITTED: under a concurrent write the page
  and the summary can differ by a row (A9). Harmless for a status view.
- **`enqueue_full_reindex` on a large catalog** holds one transaction for three
  `INSERT … SELECT`; ~405 rows today.
- Hard to reverse: nothing (no migration, no data change besides outbox rows).

## Out of scope
Any admin UI (Q-008); per-policy list (N1); filters (N2); `last_indexed_at` (N3); rate
limits (N4); new reason value or migration (B3); forcing a paid re-embedding (D-006);
closing or resetting given-up rows (GH-13 N5); an outbox index or cleanup (risk above).

## Knowledge used
| Entry | What it says | Why it applies here | Call (confirm / wrong / outdated / answered) | Date |
|---|---|---|---|---|
| D-004 (confirmed 2026-11-18) | one Postgres; the outbox table is the queue | status read straight from `reindex_outbox` and `kb_chunks` | confirm | 2026-11-29 |
| D-006 (confirmed 2026-11-18) | reindex only through outbox rows; unchanged text no paid call; price/stock never indexed | both POSTs only enqueue; hash skip untouched | confirm | 2026-11-29 |
| D-019 (confirmed 2026-11-26) | no paid call outside the gated worker | no embedding call in the routes | confirm | 2026-11-29 |
| D-021 (confirmed 2026-11-18) | English API messages and docs | 404 text, docs | confirm | 2026-11-29 |
| D-024 (confirmed 2026-11-18) | bigint ids; path ids 1…2^63−1 | `ProductId`, `offset` bound | confirm | 2026-11-29 |
| C-001 (confirmed 2026-11-26) | one error envelope; examples in `docs/API.md` | 404/422 envelopes; Evidence edit → re-confirm | confirm (re-confirm after the Evidence edit) | 2026-11-29 |
| PATTERN-006 (confirmed 2026-11-25) | inputs validated by Pydantic/FastAPI | path and query parameters | confirm | 2026-11-29 |
| PATTERN-007 (confirmed 2026-11-25) | router-level admin dependency; test 15 | the routes sit on the router; matrix picks them up | confirm | 2026-11-29 |
| PATTERN-008 (confirmed 2026-11-19) | SQLAlchemy with bound parameters | `status.py` | confirm | 2026-11-29 |
| PATTERN-010 (confirmed 2026-11-29) | enqueue in the request's transaction; no embedding call in a handler | both POSTs commit their rows in their own request | confirm | 2026-11-29 |
| PATTERN-012 (confirmed 2026-11-29) | providers behind interfaces; stubs in tests | done-when test uses `StubEmbeddingProvider` | confirm | 2026-11-29 |
| PATTERN-015 (candidate, confirmed 2026-11-26) | httpx `AsyncClient` + `ASGITransport`, rolled-back `session` | `test_admin_index.py`; the done-when test overrides `get_session` with a committed sessionmaker instead (A8) | confirm | 2026-11-29 |
| PATTERN-018 (candidate, confirmed 2026-11-29) | claim order `(enqueued_at, id)`; given up after a maximum | "later row" and the 5-attempt limit follow the worker exactly | confirm | 2026-11-29 |
| PATTERN-019 (candidate, confirmed 2026-11-29) | tests never build the real client | conftest guard covers the new tests unchanged | confirm | 2026-11-29 |
| Q-008 | no admin UI until tokens exist | API only | still open | 2026-11-29 |
| Q-013 | cap default 1 EUR | a blocked row shows `daily cost cap reached` as `last_error` | still open (not blocking) | 2026-11-29 |
| Q-017 | products hard-deleted | outbox rows of missing products count only in the summary | still open (not blocking) | 2026-11-29 |

### Considered, not applied
- PATTERN-011 — no paid call here (the worker's gate is unchanged).
- PATTERN-014/020 — no schema change.
- PATTERN-017 — the per-product reindex changes no versioned row.
- PATTERN-009 — no client rendering here; noted in the docs for a future admin UI (N7).
- PATTERN-021 — no transaction-local setting.
- D-005 — search unaffected.

### Assumptions (no entry behind them; each needs the user's call at gate B)
- **A1 — an existing assertion changes.** `test_admin_products.py::test_openapi_lists_every_admin_product_route`
  asserts that the `/admin/products*` paths in OpenAPI equal a fixed `ROUTES` set; the
  new `POST /admin/products/{id}/reindex` (path fixed by brief §14 and the ticket)
  makes it fail. The plan adds `("post", "/admin/products/{product_id}/reindex")` to
  `ROUTES` (an extension; nothing removed or weakened). Needs your explicit OK.
- **A2 — `last_error` ignores superseded given-up rows.** "Newest row that isn't done
  (pending or given up)" is read with "given up" as defined in B4 (counted only while no
  later row finished). Otherwise an old given-up row's error shows forever after the
  source was rebuilt, which B4 meant to avoid. Literal alternative: every row with
  `done_at` NULL. They differ only when a given-up row has a later finished row.
- **A3** `MAX_ATTEMPTS` moves to `app/indexing/outbox.py`; `worker/process.py`
  re-exports it, so `test_worker.py` stays unchanged. The status rules and the worker
  read one constant.
- **A4** Status reads in `app/indexing/status.py`; response models in a new
  `app/schemas/indexing.py`.
- **A5** `total` and `summary.products` come from the same count (always equal).
- **A6** The product's chunk is the `kb_chunks` row `source_type = 'product'`,
  `chunk_index = 0` (a product source always has exactly one chunk; the unique
  constraint makes the join return at most one row). `up_to_date` is false when never indexed.
- **A7** No store filter (as `GET /admin/products`); chunks are matched by source only.
- **A8** The done-when test runs on `indexing_db` with `app.dependency_overrides[get_session]`
  yielding sessions of `indexing_sessionmaker`, an admin inserted through that
  sessionmaker and a token from `create_access_token`; the fixture lives in the test
  file, not in `conftest.py`. (The rolled-back session cannot be seen by the worker,
  which opens its own connections.)
- **A9** The six reads run at the default READ COMMITTED.
- **A10** Response field order and the 202 body as in "Response models"; no `Location`
  header; `ReindexOut` has only `enqueued`.

No PROPOSAL: no approved decision, pattern or contract changes (C-001 gets an Evidence
edit only). Suggestions (not built): a candidate pattern "Admin list paging" (`limit`
1–100 default 50, `offset`, ordered by id, `total`; now used by two routes) if you want
it recorded; an index on `reindex_outbox (source_type, source_id)` when the table grows.

## Gate B
- Decision: approved — 2026-11-29 — the user: "aprob tot". Every knowledge-used call confirmed as listed; A1 (`ROUTES` in test_admin_products.py gains the per-product reindex route) explicitly approved; A2–A10 approved as written; C-001 re-confirmed after its Evidence edit (the builder sets `Confirmed: 2026-11-29` with that edit). Suggestions (admin paging pattern, outbox index) not built.
