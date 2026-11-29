---
ticket: GH-14
type: task
parent:
covers: []
delivered_in:
title: "P2b: Hybrid search"
status: in-progress
lane: full
branch: feat/hybrid-search-GH-14
pr: https://github.com/Sergiu1809/shopy/pull/17
design_refs: []
summary: "romanian_unaccent text search config, generated tsv, HNSW cosine index; app/search/ hybrid search (RRF k=60, filters, grouping by product, live price and stock)"
created: 2026-11-29 13:03
updated: 2026-11-29
---

# GH-14 — P2b: Hybrid search

## Goal
Find products both by exact words and by meaning, with structured filters, over the
index GH-13 keeps current (brief §11, D-005, §19 P2). The P3 tools (`search_products`,
`search_product_info`, `get_reviews(query)`) will use this service. Ticket:
https://github.com/Sergiu1809/shopy/issues/14

## Context brief 🧾
- **Acceptance criteria (approved, GH-14; ticket text + gate A answers 2026-11-29, user: "accept tot", every recommendation accepted):**
  - [ ] **Migration 0003 + models** (PATTERN-014; drift test green):
    - Text search configuration `romanian_unaccent`: `COPY = romanian`; mappings for `hword, hword_part, word` set to `unaccent, romanian_stem`. "detergent" matches "detergenți"; diacritics are optional. It is defined in the migration only, and the downgrade drops it. `unaccent` already exists since 0001.
    - `kb_chunks.tsv` becomes a generated column (B3): `GENERATED ALWAYS AS (to_tsvector('romanian_unaccent', text)) STORED`, NOT NULL (`Computed` in the model). The migration drops the nullable column and adds the generated one, so Postgres fills the existing rows. The worker does not change. No weights (N3).
    - An HNSW index on `kb_chunks.embedding` with `vector_cosine_ops`, using pgvector's default parameters (`m = 16`, `ef_construction = 64`) (N6).
  - [ ] **The search service** in `backend/app/search/`. There is no REST route; `docs/API.md` and C-001 stay unchanged (N8).
    - **Inputs** (N4): a Pydantic model (PATTERN-006):
      - `query`: text, 1–500 characters.
      - `store_id`: required; the caller resolves it.
      - `category`: one of the 5 category slugs.
      - `brand`: text; equality, case- and accent-insensitive.
      - `attributes`: `dict[Key, str | int | bool]`, at most 10 entries; keys use the existing `Key` regex.
      - `max_price_minor`: int ≥ 0, in bani (PATTERN-001).
      - `in_stock_only`: bool.
      - `limit`: 1–50, default 10.
    - **Chunks searched** (N1): only `product` and `reviews` chunks of the store. A reviews chunk maps to its product through `source_id`. Policy chunks are excluded (`get_policy` serves them in P3). Chunks whose product no longer exists drop out through the inner join to `products`.
    - **Arms** (B1 (a)): full-text and vector (cosine), each returning its top 100 chunks with no filter applied. The depth is a constant in code. The vector arm sets `SET LOCAL hnsw.ef_search` to at least the depth. Full-text (N3): the query is parsed with `romanian_unaccent`, its terms are OR-ed and ranked by `ts_rank_cd`. A query that is only stopwords gives an empty full-text arm, and the vector arm still runs.
    - **Order** (D-005 as written, B1 (a)): fuse with RRF (k = 60), then apply the SQL filters, then group by product.
    - **Filters** (B6 (a), B2 (c)):
      - A product matches when **one variant** meets every variant-level condition together: `price_minor <= max_price_minor`; `stock > 0` when `in_stock_only`; the attribute filters.
      - An attribute filter `{key: value}` is an exact match compared as JSON (string, int, bool, or "the list contains this value"), with a bound `@>` containment. It is met by `products.attributes` or by the qualifying variant's attributes.
      - `category`: the product's category slug. `brand`: case- and accent-insensitive equality.
      - Every value is a bound parameter (PATTERN-008).
    - **Grouping** (N2): a product's score is the highest fused score of its chunks; ties go to the lower product id; at most `limit` products.
    - **Output** (N5): a list ordered by score. Each item has:
      - `product_id`, name, brand, category slug and name, `rating_avg`, `rating_count`, the score.
      - The matched chunks: id, `source_type`, `chunk_index`.
      - The variants that pass the variant filters (all of them when no variant filter is given): id, attributes, `price_minor`, stock, read live (D-006).
      - No short-description truncation; that belongs to the P3 tool.
    - **Freshness** (N9): a product the worker has not indexed yet cannot be found until it is indexed. This is accepted.
  - [ ] **Query embedding** (B4 (a), PATTERN-011/012):
    - The query is embedded through `EmbeddingProvider`, with the global daily cap checked before the call.
    - After the call, one `usage_ledger` row: provider from the provider; operation `embedding` (no CHECK change); units = total tokens; cost from `PRICE_OPENAI_EMBEDDING_EUR_PER_1M_TOKENS`; `user_id` = an optional caller user id (NULL in this ticket's tests). It is committed in its own session at once (as PATTERN-018).
    - When no paid call is allowed, the service raises a typed error and makes no call:
      - `CostCapReached` when the cap is reached.
      - `SearchConfigError` when `OPENAI_API_KEY`, `EMBEDDING_MODEL` or the price is unset or invalid.
      - `EmbeddingError` for a provider failure.
    - There is no full-text-only fallback. The P3 caller turns `CostCapReached` into the limit message (D-019).
  - [ ] **Per-session cache** (B5 (a)): a `QueryEmbeddingCache` object that the caller passes in. It is an in-memory LRU of 100 entries, keyed by `(model, normalized query)`, where normalized means NFC, trimmed, whitespace collapsed, case kept. A hit makes no paid call and writes no ledger row. A search with no cache passed caches nothing. P3 creates one cache per assistant session and drops it at the session's end (D-018).
  - [ ] **Configuration** (N7): no new environment variables. The depth, limits and cache size are constants in code.
  - [ ] **Test 18** (N11): SQL injection strings in `query`, `brand` and attribute values cause no error, leak nothing, and leave every table intact. An injection string in an attribute key, or a category outside the enum, fails validation.
  - [ ] **Test 21** (N10):
    - A small fixture (an Ariel detergent, a detergent from another brand, an unrelated product), indexed through the worker with the stub.
    - "detergent Ariel" finds the Ariel product through the full-text arm.
    - The stub gains a mapping from a query text to a target text, so a description-level query with no word shared with its target finds that product through the vector arm only.
    - "detergenti" without diacritics finds "detergenți".
  - [ ] **Manual test** (N12): none. Search is not on `.github/manual-test-paths`, and the real semantic quality is covered by the P3 evals.
- **Out of scope:**
  - The agent tool `search_products` and saved preferences (P3).
  - A REST search route.
  - Numeric range filters on attributes (Q-016, deferred to the P3 `search_products` ticket).
  - Typed attribute conversion and seed or schema changes (B2 (c)).
  - Policy search (`get_policy`, P3).
  - Per-user message caps and the limit message (P3).
  - Admin index routes (GH-15).
- **Tickets covered:** GH-14 (Fixes)
- **Constraints that apply:**
  - D-004 — one Postgres database with pgvector; no separate search engine.
  - D-005 — full-text (`romanian` + `unaccent`) and cosine merged with RRF k = 60, then SQL filters, then grouping by product.
  - D-006 — price and stock are never indexed; they are read live.
  - D-009 — query embeddings use `text-embedding-3-small`; the model name comes from `EMBEDDING_MODEL`.
  - D-010 — prices and stock come only from the DB.
  - D-018 — nothing carries over between sessions (the cache is per session).
  - D-019 — a ledger row for every paid call; global daily cap; no paid call at the cap.
  - D-021 — code and docs in English; catalog and query text in Romanian.
  - PATTERN-001 — `max_price_minor` is in integer bani.
  - PATTERN-002 — the P3 tool parameters are IDs, enums and free-text queries; the service inputs fit this.
  - PATTERN-006 — inputs are validated by a Pydantic model.
  - PATTERN-008 — bound parameters only; schema changes only through Alembic.
  - PATTERN-011 — cap check before the call, ledger row after it, prices from `PRICE_*`.
  - PATTERN-012 — the embedding provider sits behind its interface; tests use the stub.
  - PATTERN-014 (candidate) — models first, one reviewed revision, drift test green.
  - PATTERN-016 (candidate) — one JSON type per attribute key.
  - PATTERN-018 (candidate) — the paid-call ledger row is committed in its own transaction.
  - PATTERN-019 (candidate) — tests never build the real OpenAI client.
  - Q-013 — the daily cap defaults to 1 EUR until it is answered.
  - Q-016 — exact-match filters answered for v1; numeric range filters deferred.
- **Where the code is:** `backend/app/models/indexing.py` (`KbChunk.tsv`, HNSW index) and `backend/migrations/versions/0003_hybrid_search.py` (new; config, generated `tsv`, index); `backend/app/search/` (new: `schemas.py` input and output, `embedding.py` cache and cost gate, `service.py` the fused query); `backend/app/usage/ledger.py` (`CostCapReached`; `daily_cap_eur`, `unit_price_eur`, `spent_today_eur`, `record` reused); `backend/app/indexing/embeddings.py` (`EmbeddingProvider`, `EmbeddingError`, `check_vectors` reused, unchanged); `backend/app/schemas/catalog.py` (`Text`, `Key`, `Id`, `Count`, new `CategorySlug`); `backend/seed/schema.py` (imports the slugs); tests in `backend/tests/` (`stubs.py`, `indexing_data.py`, `conftest.py` `indexing_sessionmaker`; new `search_data.py`, `test_search*.py`, `test_query_embedding.py`). Nearest example: `backend/worker/process.py` (`_embed`: gate, call, ledger in its own session) and `0002_indexing_and_usage.py`.
- **Ownership:** integration owner: conductor · one builder, all parts (migration and models, `app/search/`, ledger exception, slug enum, stub, tests, docs); no parallel workers (shared models, stub and fixtures). Test author first (tests red, including the A1 edits to existing tests).
- **Verify with:** `cd backend && uv sync && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run python -m seed.validate_catalog && uv run pytest` (DB tests need Docker) · focused: `uv run pytest tests/test_migrations.py tests/test_schema.py tests/test_indexing_schema.py tests/test_search_schema.py tests/test_search_query.py tests/test_query_embedding.py tests/test_search.py tests/test_search_injection.py tests/test_worker.py tests/test_seed_validate.py` · `python3 docs/agents/tools/ledger-lint.py`

## Resume here ⏯
At gate C. Built and reviewed (round 1: pass with findings; the should-fix done in e68bba3); 950 passed. Nits decided (variant-less products stay with Q-017; PATTERNS.md split in a separate chore ticket, text awaiting the user's OK). Left: the user says when to mark PR #17 ready. See `log_2026-11-29_1530.md`.

## Summary of work so far
- 2026-11-29 — Product owner coverage report; gate A answered: every recommendation (B1–B6, N1–N12) accepted; no subtasks. Q-016 narrowed to numeric range filters.
- 2026-11-29 — planner: PLAN.md (size M), experiments on pgvector 0.8.7-pg16; gate B approved ("aprob tot") with A1–A14; D-005, D-018, PATTERN-002/018/019 confirmed (6d08270).
- 2026-11-29 — tests first: 95 tests (236 cases), red; exactly the A1 assertions changed; test #11 forces HNSW with `enable_seqscan=off` and `enable_sort=off` (c012aae).
- 2026-11-29 — builder: category slugs and CostCapReached (51c9d50), migration 0003 (865e770), `app/search/` (2699d98), 2 mechanical test fixes (8209487), docs and PATTERN-020/021 (853350b); 950 passed; 0 assertions changed.
- 2026-11-29 — review round 1: pass with findings; should-fix (duplicated `PRICE_*` name) fixed by the builder in e68bba3; 950 passed.

## Approach
See `PLAN.md` (size M). Migration 0003 adds `romanian_unaccent`, makes `kb_chunks.tsv` a generated NOT NULL column and adds an HNSW cosine index. `app/search/hybrid_search` embeds the normalized query (per-session cache, then config and cap checks, ledger row in its own session; typed errors), then runs one statement: full-text arm (terms OR-ed, `ts_rank_cd`) and vector arm (`ef_search` 100 and strict iterative scan), top 100 each over the store's product and reviews chunks, RRF k = 60, then category, brand and one-variant filters, then grouping by product in Python, then live product and variant details. Assumptions A1–A14 approved at gate B.

## Cumulative file manifest 📁
| Action | Path | Purpose / what changed |
|---|---|---|
| add | docs/agents/tasks/GH-14/OVERVIEW.md | Context brief from gate A |
| modify | docs/agents/OPEN-QUESTIONS.md | Q-016: partial answer (exact-match filters), narrowed to numeric range filters |
| add | docs/agents/tasks/GH-14/PLAN.md, TESTS.md, log_2026-11-29_1530.md | plan (gate B), acceptance points → tests, session log |
| modify | docs/agents/STATE.md | GH-13 done; GH-14 row |
| modify | docs/agents/decisions/search-and-indexing.md, agent-and-voice.md, docs/agents/PATTERNS.md | Confirmed lines (gate B); PATTERN-020, PATTERN-021 (candidates) |
| add | backend/tests/test_search_schema.py, test_search_query.py, test_query_embedding.py, test_search.py, test_search_injection.py, search_data.py | tests first |
| modify | backend/tests/stubs.py, test_migrations.py, test_schema.py, test_indexing_schema.py, test_worker.py | stub aliases; A1 assertions |
| add | backend/migrations/versions/0003_hybrid_search.py | romanian_unaccent, generated tsv, HNSW cosine index |
| modify | backend/app/models/indexing.py | `Computed` tsv, HNSW `Index` |
| add | backend/app/search/ (`__init__.py`, `schemas.py`, `embedding.py`, `service.py`) | hybrid search, query embedding, per-session cache |
| modify | backend/app/schemas/catalog.py, backend/seed/schema.py | `CategorySlug`, `CATEGORY_SLUGS` moved to app (A7) |
| modify | backend/app/usage/ledger.py | `CostCapReached` (A8) |
| modify | backend/app/indexing/embeddings.py, backend/worker/process.py | `PRICE_VARIABLE` defined once (review finding 1) |
| modify | AGENTS.md, docs/agents/ARCHITECTURE.md | layout and architecture for search |

## Manual verification 🔧
None: search is not on `.github/manual-test-paths`, and the real semantic quality is covered by the P3 evals (N12).

## Decisions log 🧭
- **2026-11-29 — B1 D-005 order as written: each arm returns its top 100 chunks unfiltered, then RRF, then filters, then grouping; `hnsw.ef_search` raised to the depth** — Why: keeps D-005 verbatim; with about 405 chunks the depth covers most of the index. Rejected: filters inside each arm (deviates from D-005, would need a PROPOSAL).
- **2026-11-29 — B2 Q-016 option (c): exact-match attribute filters (JSON containment on product or variant attributes); numeric range filters deferred to the P3 `search_products` ticket** — Why: covers every filter in brief §10.2 with no change to the approved GH-5/GH-6 shapes. Rejected: typed conversion now (C-001 body change, seed rewrites, about double the scope).
- **2026-11-29 — B3 `tsv` is a generated column on `to_tsvector('romanian_unaccent', text)`; the configuration copies `romanian` and maps words through `unaccent, romanian_stem`** — Why: the migration fills the existing rows, no worker change, the column cannot drift from the text. Rejected: worker fill with a backfill `UPDATE`; worker fill plus a manual `make reindex`.
- **2026-11-29 — B4 No paid call allowed → typed errors (`CostCapReached`, `SearchConfigError`, `EmbeddingError`); ledger operation `embedding`, optional `user_id`, own transaction** — Why: D-019 says no paid call and a fixed limit message; a silent degradation would be unspecified behaviour. Rejected: full-text-only fallback (always, or on provider errors).
- **2026-11-29 — B5 Per-session `QueryEmbeddingCache` passed in by the caller (LRU of 100, key `(model, normalized query)`)** — Why: "per session" literally, before sessions exist; P3 owns its lifetime. Rejected: a process-wide cache keyed by session id with a TTL; a cache shared across sessions (D-018).
- **2026-11-29 — B6 Variant-level filters are met by one variant together; an attribute filter by the product's attributes or that variant's** — Why: "size M, in stock, under 50 RON" means one buyable variant. Rejected: each condition met by a different variant.
- **2026-11-29 — Gate B: A1–A14 approved** — A1 four existing assertions change (B3); A2 "only stopwords" read as "no lexemes" (Postgres has no Romanian stop-word list); A3 `ef_search` 100 + `iterative_scan = strict_order`; A5 cache first; A7 slugs in app; A8 `CostCapReached` in the ledger. Rejected: a stop-word list now; NUL rejection now (suggestions).
- **2026-11-29 — Build deviation, closed** — the builder first duplicated the `PRICE_*` name in `app/search/embedding.py`; the reviewer asked for one definition; it lives in `app/indexing/embeddings.py` (e68bba3).
- **2026-11-29 — Test deviation** — test #11 forces the HNSW index with `enable_sort=off` as well as `enable_seqscan=off`; with seqscan off alone the planner used the store_id index. Stronger than the plan's version (reviewer checked).
- **2026-11-29 — Gate C nits (user: "accept recomandările")** — a product with no variants never matches a filter: kept, PR Observations, resolved with Q-017; PATTERNS.md split: a separate chore ticket, not this PR.
- **2026-11-29 — N1–N12 defaults accepted as proposed:**
  - N1: only product and reviews chunks; policies excluded.
  - N2: a product's score is its best chunk's score; ties go to the lower id.
  - N3: full-text terms OR-ed, ranked by `ts_rank_cd`, no weights.
  - N4: input fields and limits.
  - N5: output shape with live variants.
  - N6: HNSW cosine with pgvector's default parameters.
  - N7: no new environment variables.
  - N8: no route; `docs/API.md` and C-001 unchanged.
  - N9: an unindexed product cannot be found yet.
  - N10: test 21 uses a small fixture and a stub with a query→target mapping.
  - N11: test 18 cases.
  - N12: no manual test.

## Open questions / blockers
- [ ] Q-013 — daily cap vs monthly budget (default 1 EUR/day; not blocking).
- [ ] Q-016 — numeric range filters only (deferred to the P3 `search_products` ticket; not blocking).

## Links
- Ticket: https://github.com/Sergiu1809/shopy/issues/14
- PR: https://github.com/Sergiu1809/shopy/pull/17
