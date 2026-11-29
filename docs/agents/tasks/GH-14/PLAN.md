# Plan — GH-14 P2b: Hybrid search

> Written by /plan (planner agent, 2026-11-29); the gate B calls are recorded below by /start.

## Size
**M (upper end).** One hand-written revision (`0003`: text search configuration,
generated `tsv`, HNSW index), one new package (`app/search/`: input model, query
embedding with cache and cost gate, one fused SQL query), one exception in
`app/usage/ledger.py`, a shared category enum, a stub extension, and about 70 tests.
No route, no UI, no worker change, no new environment variable, no contract change.
Smaller than GH-13 (no multi-transaction row processing); what keeps it above S is the
fused SQL (two arms, RRF, variant-level filters) and the exactness of its tests.

## Repos · branches
`feat/hybrid-search-GH-14` (draft PR #17 into `main`)
Tickets covered: GH-14 (Fixes)

## Approach

### Module layout (ARCHITECTURE "Parts": `backend/app/search/`)
| Module | Holds | Used by |
|---|---|---|
| `app/search/schemas.py` | `SearchQuery` (input, PATTERN-006); `ProductHit`, `ChunkHit`, `VariantHit` (output, N5) | service; P3 tools |
| `app/search/embedding.py` | `normalize_query(text)`, `QueryEmbeddingCache` (LRU, B5), `embed_query(...)` (cache → config → cap → call → ledger → check), `SearchConfigError` | service |
| `app/search/service.py` | `hybrid_search(...)`, the two arms, RRF, filters, grouping; constants `DEPTH = 100`, `RRF_K = 60`, `TS_CONFIG = "romanian_unaccent"` | P3 `search_products`, `search_product_info`, `get_reviews(query)` |
| `app/search/__init__.py` | re-exports `hybrid_search`, `SearchQuery`, `ProductHit`, `QueryEmbeddingCache`, `CostCapReached`, `SearchConfigError`, `EmbeddingError` | P3 |
| `app/usage/ledger.py` | + `class CostCapReached(Exception)` | search now; P3 LLM/STT/TTS later |
| `app/schemas/catalog.py` | + `CategorySlug = Literal[...5 slugs]`, `CATEGORY_SLUGS = get_args(CategorySlug)` | search input; `seed/schema.py` imports it (A7) |

Entry point (A14):
```python
async def hybrid_search(
    sessionmaker: async_sessionmaker[AsyncSession],
    query: SearchQuery,
    *,
    provider: EmbeddingProvider,
    env: Mapping[str, str] = os.environ,
    cache: QueryEmbeddingCache | None = None,
    user_id: int | None = None,
) -> list[ProductHit]
```
A sessionmaker, not a session, because the ledger row commits in its own session at
once (PATTERN-018) and the read runs in its own transaction (`SET LOCAL` needs one).

### Schema (migration `0003`, PATTERN-014)
Models first (`app/models/indexing.py`):
- `tsv: Mapped[str] = mapped_column(TSVECTOR, Computed("to_tsvector('romanian_unaccent'::regconfig, text)", persisted=True), nullable=False)`; the "filled by GH-14" comment goes.
- `__table_args__` += `Index(None, "embedding", postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"})` → named `ix_kb_chunks_embedding` by the convention. No `postgresql_with` (pgvector defaults m = 16, ef_construction = 64; N6).

`0003_hybrid_search.py` (`revision = "0003"`, `down_revision = "0002"`). Autogenerate
only emits the index (verified: Alembic does not emit computed-column changes, it only
warns), so the builder writes the rest by hand:
- **upgrade:** `CREATE TEXT SEARCH CONFIGURATION romanian_unaccent (COPY = romanian)`;
  `ALTER TEXT SEARCH CONFIGURATION romanian_unaccent ALTER MAPPING FOR hword, hword_part, word WITH unaccent, romanian_stem`;
  `op.drop_column("kb_chunks", "tsv")`; `op.add_column("kb_chunks", sa.Column("tsv", TSVECTOR(), sa.Computed("to_tsvector('romanian_unaccent'::regconfig, text)", persisted=True), nullable=False))`
  (Postgres fills existing rows); `op.create_index(op.f("ix_kb_chunks_embedding"), "kb_chunks", ["embedding"], postgresql_using="hnsw", postgresql_ops={"embedding": "vector_cosine_ops"})`.
- **downgrade** (reverse order; the column depends on the configuration, verified):
  drop the index; drop the generated column; add `tsv TSVECTOR NULL` back (0002 shape);
  `DROP TEXT SEARCH CONFIGURATION romanian_unaccent`. Extensions stay (as 0001/0002).
- The `asciiword`/`asciihword`/`hword_asciipart` mappings stay `romanian_stem` (copied):
  ASCII words carry no diacritics. Verified on pgvector/pgvector:0.8.7-pg16:
  `detergenți`, `detergenti`, `detergent`, `Detergentul`, `DETERGENȚI` → `'detergent'`;
  `mașină`/`masina` → `'masin'`; plain `romanian` gives `'detergenț'` for `detergenți`
  (so the unaccent mapping is what makes the criterion pass).
- The worker needs no change: SQLAlchemy leaves a `Computed` column out of the INSERT.

### Query embedding (`embed_query`; PATTERN-011/012, D-019, B4, B5)
1. `text = normalize_query(query.query)`: NFC, `strip()`, `re.sub(r"\s+", " ")`, case kept.
2. `cache` given and `cache.get(provider.model, text)` hits → return it: no checks,
   no call, no ledger row (A5).
3. Config, first problem wins, each `SearchConfigError("<VAR> is not set|invalid")`
   (names, never values): `EMBEDDING_MODEL` unset; `OPENAI_API_KEY` unset;
   `unit_price_eur(env, PRICE_VARIABLE)`; `daily_cap_eur(env)` — `ConfigError` from
   the ledger is re-raised as `SearchConfigError` (A6). `SearchConfigError` subclasses
   `ConfigError`.
4. `spent_today_eur` in a short session ≥ cap → `CostCapReached("daily cost cap reached")`.
5. `result = await provider.embed([text])`; an `EmbeddingError` propagates, no ledger row
   (the call failed; same as the worker).
6. Ledger row in its own session, committed at once: `record(..., provider=provider.provider,
   operation="embedding", units=result.total_tokens, estimated_cost_eur=estimate_cost_eur(...), user_id=user_id)`.
7. `check_vectors(result, 1)` (a wrong size raises `EmbeddingError` after the row, A13);
   `cache.put(provider.model, text, vector)` when a cache is given; return.
`QueryEmbeddingCache(max_entries=CACHE_SIZE=100)`: an `OrderedDict` keyed
`(model, text)`; `get` moves to the end; `put` evicts the oldest past 100. No locks
(one session's turns run in sequence; asyncio, no threads).

### The search (one read transaction, REPEATABLE READ; A10)
`async with sessionmaker() as s:` →
`await s.connection(execution_options={"isolation_level": "REPEATABLE READ"})`, then:
1. `SELECT set_config('hnsw.ef_search', :depth, true), set_config('hnsw.iterative_scan', 'strict_order', true)`
   — equivalent to `SET LOCAL`, with a bound value (PATTERN-008). Verified: at
   ef_search 40 the HNSW scan of a filtered arm returned 39 chunks; at 100 it returned
   98 (policy chunks filtered out after the scan); with `iterative_scan = strict_order`
   it returned 100 (A3).
2. One statement, SQLAlchemy Core CTEs, every value bound:
   - **scope** (A4, N1): `kb_chunks.store_id = :store_id AND source_type IN ('product', 'reviews')`.
   - **`q`** (N3, A9): `CAST(replace(CAST(plainto_tsquery('romanian_unaccent'::regconfig, :text) AS text), ' & ', ' | ') AS tsquery)`.
     Verified: lexemes come back quoted (`'x.ro/a''b'`), so only operators are replaced;
     injection-like input yields plain lexemes; no-lexeme input yields an empty query
     (a NOTICE, no error) and `tsv @@ q` is false → empty arm.
   - **`fts`**: scope `AND tsv @@ q`, `ORDER BY ts_rank_cd(tsv, q) DESC, id LIMIT :depth`,
     `rank = row_number() OVER (same order)`.
   - **`vec`**: inner `SELECT id, embedding <=> :vector AS d … scope ORDER BY d LIMIT :depth`
     (ordered by distance only, so the HNSW index can serve it), outer
     `rank = row_number() OVER (ORDER BY d, id)`. `KbChunk.embedding.cosine_distance(vector)`.
   - **`fused`**: `UNION ALL` of both, `GROUP BY chunk_id`, `score = sum(1.0 / (:k + rank))` as double precision.
   - **candidates**: `fused JOIN kb_chunks JOIN products ON products.id = kb_chunks.source_id AND products.store_id = :store_id JOIN categories`
     (a deleted product's chunks drop out here), `WHERE` the filters below; returns
     `product_id, chunk_id, source_type, chunk_index, score`.
3. **Filters** (B2, B6; every value bound):
   - `category` → `categories.slug = :category`.
   - `brand` → `unaccent(lower(products.brand)) = unaccent(lower(:brand))`.
   - variant-level (any of `max_price_minor`, `in_stock_only`, `attributes` given) →
     `EXISTS (SELECT 1 FROM product_variants v WHERE v.product_id = products.id AND <variant_match(v)>)`
     where `variant_match` is: `v.price_minor <= :max` (if given) `AND v.stock > 0` (if
     `in_stock_only`) `AND` for each `{k: val}`: `(p.attributes @> {k: val} OR p.attributes @> {k: [val]} OR v.attributes @> {k: val} OR v.attributes @> {k: [val]})`
     via `JSONB.contains(...)` (bound JSONB). Verified: `{"surface": ["inox"]} @> {"surface": "inox"}` is false, hence the list form; `{"spf": 30}` does not match `"30"` (JSON compare).
   - one function `_variant_match(q)` builds this condition for both the `EXISTS` and the variant load.
4. **Group** (N2) in Python over the ≤ 200 candidate rows: per product the max score;
   order by `(-score, product_id)`; first `limit`. Matched chunks per product ordered
   `(-score, chunk_id)` (A10).
5. **Live details** (D-006, D-010), two selects in the same transaction: products +
   categories for the chosen ids; variants of those products ordered by id, filtered by
   `_variant_match` when a variant-level filter is given (all variants otherwise).
6. Build `ProductHit`s in score order. A query with no candidates returns `[]`.

### Input model (`SearchQuery`, N4, PATTERN-006; A11)
`model_config = ConfigDict(extra="forbid")`.
`query`: `StrictStr`, stripped, 1–500 · `store_id`: `Id` · `category`: `CategorySlug | None` ·
`brand`: `Text | None` · `attributes`: `dict[Key, Text | StrictInt | StrictBool]`, `max_length=10`, default `{}` ·
`max_price_minor`: `Count | None` (≥ 0, ≤ int4, the column's range) · `in_stock_only`: `StrictBool = False` ·
`limit`: `StrictInt`, 1–50, default 10. The output models are frozen Pydantic models
(`ProductHit`: `product_id, name, brand, category_slug, category_name, rating_avg: Decimal | None, rating_count, score: float, chunks, variants`).

### Stub (N10)
`StubEmbeddingProvider(aliases: Mapping[str, str] | None = None)`: `embed` returns
`stub_vector(aliases.get(text, text))`; calls still recorded. No other change.

### Rejected
- Filters inside each arm: deviates from D-005 (B1).
- Full-text-only fallback when no paid call is allowed (B4).
- A process-wide cache (B5, D-018).
- `websearch_to_tsquery`/`plainto_tsquery` as is: they AND the terms (N3 says OR).
- Building the OR query from `tsvector_to_array` lexemes joined in Python or SQL:
  unquoted lexemes (`/usr/bin`, `a:b`) break `to_tsquery` syntax; the quoted text form is safe.
- `ORDER BY distance, id` in the vector arm's `LIMIT` query: the second key stops
  Postgres from using the HNSW index.
- Grouping in SQL with a second query for matched chunks: one more statement for the
  same ≤ 200 rows.

## Files
| Action | Path | What |
|---|---|---|
| edit | `backend/app/models/indexing.py` | `tsv` `Computed`, NOT NULL; HNSW `Index` |
| add | `backend/migrations/versions/0003_hybrid_search.py` | config, generated `tsv`, HNSW index; downgrade |
| edit | `backend/app/schemas/catalog.py` | `CategorySlug`, `CATEGORY_SLUGS` |
| edit | `backend/seed/schema.py` | import `CATEGORY_SLUGS` from `app.schemas.catalog` (name kept; validator unchanged) |
| edit | `backend/app/usage/ledger.py` | `CostCapReached` |
| add | `backend/app/search/__init__.py`, `schemas.py`, `embedding.py`, `service.py` | as above |
| edit | `backend/tests/stubs.py` | `aliases` |
| add | `backend/tests/search_data.py` | test 21 fixture (3 products indexed through `process_next` with the stub), `insert_chunk(sm, …, embedding=…)` for controlled vectors, `ranked_vectors(query_vector, n)` (monotone cosine distances) |
| edit | `backend/tests/test_migrations.py` | head `"0002"` → `"0003"` (A1); round trip also checks the config is gone after `base` |
| edit | `backend/tests/test_schema.py` | `kb_chunks.tsv` → `("tsvector", False, NO_DEFAULT)`; `("kb_chunks", "tsv")` leaves `NULLABLE` (A1) |
| edit | `backend/tests/test_indexing_schema.py` | `test_a_chunk_without_tsv_is_valid` → `test_tsv_is_generated_from_text` (A1); docstring "0002" stays |
| edit | `backend/tests/test_worker.py` | `test_product_chunk_is_stored`: `tsv_null is True` → `is False` (A1) |
| add | `backend/tests/test_search_schema.py` | migration 0003 details |
| add | `backend/tests/test_search_query.py` | `SearchQuery` validation, `normalize_query`, `QueryEmbeddingCache` (no DB) |
| add | `backend/tests/test_query_embedding.py` | cost gate, ledger row, typed errors, cache behaviour (committed DB) |
| add | `backend/tests/test_search.py` | arms, RRF, filters, grouping, scope, depth, ef_search, output, test 21 |
| add | `backend/tests/test_search_injection.py` | test 18 |
| edit | `AGENTS.md` | §3: "P2b adds hybrid search (GH-14)"; `app/search/` in the backend line |
| edit | `docs/agents/ARCHITECTURE.md` | status note (P2b, revision 0003), State row for `kb_chunks` (HNSW cosine, generated `tsv` on `romanian_unaccent`), Parts row `search` (no route; used by P3), a Flows line for a search |
| — | `backend/worker/*`, `docker-compose.yml`, `.env.example`, `docs/API.md`, `app/main.py`, C-001 | unchanged (N7, N8) |

## Acceptance points → tests
DB tests that commit (ledger rows, the worker) use `indexing_sessionmaker` (committed DB
per test); pure ones need no DB. Every search test passes `env=ENV` (from
`tests/indexing_data.py`) and a stub.

| # | Acceptance point | Test kind | Not automated? why |
|---|---|---|---|
| 1 | 0003 is head; round trip (base and back); no drift | `test_migrations.py` (head, round trip + config gone), `test_models_match_migration` | — |
| 2 | Config `romanian_unaccent` exists, copies `romanian`, maps `word/hword/hword_part` → `unaccent, romanian_stem`; downgrade to 0002 drops it | `test_search_schema.py::test_config_mapping` (`ts_debug` dictionaries per token type), `::test_downgrade_to_0002` (config, index gone; `tsv` nullable plain) | — |
| 3 | "detergent" matches "detergenți"; diacritics optional | `test_search_schema.py::test_stemming` parametrized: `detergenți`, `detergenti`, `DETERGENȚI`, `Detergentul` all give `'detergent'`; `mașină` = `masina`; `to_tsvector(…'detergenți') @@ q('detergent')` | — |
| 4 | `tsv` generated, STORED, NOT NULL, exact expression; cannot be written | `test_search_schema.py::test_tsv_is_generated` (`is_generated = ALWAYS`, `generation_expression = to_tsvector('romanian_unaccent'::regconfig, text)`, `is_nullable = NO`), `::test_tsv_cannot_be_written`; `test_schema.py` (A1). The drift test cannot see a wrong expression (verified: Alembic only warns) | — |
| 5 | Existing rows are filled by the migration; worker unchanged | `test_search_schema.py::test_upgrade_fills_existing_chunks` (`fresh_db_url`: upgrade `0002`, insert a chunk, upgrade head, `tsv` = `to_tsvector(...)`); `test_worker.py` (A1) | — |
| 6 | HNSW cosine index with default parameters | `test_search_schema.py::test_hnsw_index` (`pg_get_indexdef` = `… USING hnsw (embedding vector_cosine_ops)`, no `WITH (`). Drift cannot see the opclass (verified) | — |
| 7 | `SearchQuery` fields and limits; key regex; category enum; ≤ 10 attributes; str/int/bool only; strict types; extra forbidden; defaults | `test_search_query.py` parametrized accept/reject | — |
| 8 | Only product and reviews chunks of the store; reviews chunk → its product; policy excluded even when a policy id equals a product id; other store never returned; deleted product (chunks still there) dropped; unindexed product not found (N9) | `test_search.py::test_scope_*` | — |
| 9 | FTS arm: OR of terms, ranked by `ts_rank_cd`; a no-lexeme query gives an empty arm and the vector arm still returns hits (A2) | `test_search.py::test_fulltext_terms_are_ored` (a chunk with only one of two words is found), `::test_no_lexeme_query_uses_vector_arm` (`"?! …"`) | — |
| 10 | Depth 100 per arm, unfiltered; RRF k = 60 | `test_search.py::test_vector_depth_is_100` (130 product chunks inserted with `ranked_vectors`; stock only on products of ranks 91–130; `in_stock_only` → exactly ranks 91–100), `::test_fulltext_depth_is_100` (130 chunks containing the query word 130…1 times, so `ts_rank_cd` orders them, with embeddings placed after 100 decoy chunks of out-of-stock products that fill the vector arm; stock only on full-text ranks 91–130 → exactly ranks 91–100); in the vector test the query shares no lexeme with any chunk, so the full-text arm is empty, `::test_rrf_score` (score = 1/61 + 1/61 for a chunk first in both arms; 1/62 for one only second in one arm) | — |
| 11 | `hnsw.ef_search` ≥ depth (and iterative scan) when the index serves the arm | `test_search.py::test_index_scan_reaches_the_depth`: a sessionmaker with `connect_args={"server_settings": {"enable_seqscan": "off"}}` forces the HNSW scan; 130 product chunks + 10 policy chunks; `limit=50` → 50 hits (≤ 40 at the default ef_search) | — |
| 12 | Order RRF → filters → grouping: a filter never pulls in a product outside both arms' top 100 | covered by #10 (ranks 101–130 match the filter but are not returned) | — |
| 13 | Filters: one variant meets price, stock and attributes together; attribute met by product or that variant; list contains value; JSON types (`30` ≠ `"30"`, `true` ≠ `"true"`); category; brand case/accent-insensitive (`"loreal"` vs `"L'Oréal"` is not equal; `"ariel"`/`"ARIEL"` equal; `"Ăla"`/`"ala"` equal) | `test_search.py::test_filter_*` (one test per rule; the "together" case: variant A cheap out of stock, B in stock expensive → not found with both filters) | — |
| 14 | Returned variants: those passing the variant filters, all when none; price and stock read live (change a price after indexing → new price returned, no reindex) | `test_search.py::test_variants_*`, `::test_price_is_live` | — |
| 15 | Grouping: best chunk's score; ties → lower product id; at most `limit`; matched chunks listed | `test_search.py::test_grouping_*` (product + reviews chunks of one product → one hit, two chunks) | — |
| 16 | Output fields (N5): ids, name, brand, category slug and name, ratings, score, chunks (id, source_type, chunk_index), variants (id, attributes, price_minor, stock); no truncation | `test_search.py::test_output_shape` | — |
| 17 | Query embedding: cap checked before; ledger row after (provider, `embedding`, units, cost, `user_id` NULL or given), committed (visible from another session) | `test_query_embedding.py::test_ledger_row_after_call`, `::test_user_id_is_recorded` | — |
| 18 | Typed errors, no call: `CostCapReached` at the cap; `SearchConfigError` for model/key/price unset, price invalid or ≤ 0, cap invalid; `EmbeddingError` on a provider error (no ledger row); wrong vector size → ledger row then `EmbeddingError` | `test_query_embedding.py` parametrized (`stub.calls == []`, ledger count unchanged where no call) | — |
| 19 | Cache: hit → no call, no ledger row; key `(model, normalized query)` (spaces/NFD hit, case misses, other model misses); no cache → nothing cached; LRU 100; a hit works at the cap (A5) | `test_search_query.py::test_cache_lru` (pure), `test_query_embedding.py::test_cache_*` | — |
| 20 | No new env variables; constants in code | review at gate C (`.env.example` unchanged) | doc review |
| 21 | **Test 18:** injection strings in `query`, `brand`, attribute values → no error, nothing leaked (brand/attribute → `[]`; query → only this store's products), every table intact (row counts of `products`, `product_variants`, `kb_chunks`, `users`, `stores` unchanged; `to_regclass` not null); injection key / bad category → `ValidationError` | `test_search_injection.py` parametrized over `'; DROP TABLE products; --`, `' OR '1'='1`, `%' OR 1=1 --`, `\'`, `$$; SELECT 1; $$`, `") OR 1=1 --`, `& | ! <-> :*` | — |
| 22 | **Test 21:** fixture (Ariel detergent, another brand's detergent whose text uses "detergenți", an unrelated product) indexed through the worker with the stub. (a) "detergent Ariel", stub alias → the unrelated product's text (the vector arm favours it): hits = [Ariel, other detergent, unrelated] — the full-text arm alone puts Ariel first (proof: whatever the other two vector ranks, 1/61 + 1/(60+r) beats 1/62 + 1/(60+r')). (b) a description-level query sharing no lexeme with Ariel's text (asserted: its full-text arm is empty), alias → Ariel's chunk text: Ariel first. (c) "detergenti" finds the product whose text has only "detergenți" | `test_search.py::test_21_*` | — |
| 23 | No manual test (N12) | — | not on `.github/manual-test-paths`; P3 evals cover real quality |

Existing tests that stay green unchanged: everything else in `test_schema.py`,
`test_indexing_schema.py`, `test_worker.py`, `test_migrations.py`, plus
`test_seed_validate.py` (the slug list moves but keeps its name and values).

## Sequencing
**One builder.** The migration and model change are what every search test needs; the
service, the embedding gate and the tests share `stubs.py`, `search_data.py` and the
models. Nothing is large enough or disjoint enough to pay for parallel workers. No
other ticket's files are touched (GH-15 will read `kb_chunks` but owns no file here).
Order:
1. Test author: the tests above red; the A1 edits to existing tests.
2. Builder: shared slug enum + `CostCapReached` → model + 0003 (schema tests green) →
   `schemas.py` → `embedding.py` → `service.py` → stub alias → docs (`AGENTS.md`,
   `ARCHITECTURE.md`) → `ledger-lint.py --fix`.

## Manual test plan
None (N12).

## Design (UI only)
Not applicable: no screen.

## Risks
- **No Romanian stop words in Postgres 16** (verified: no `romanian.stop`; `romanian_stem`
  has no `StopWords`). Every word ("de", "la", "și", "pentru") is a lexeme, so with OR
  the full-text arm also matches chunks that share only a common word; `ts_rank_cd`
  ranks them lower and RRF + depth 100 bound it. The criterion "a query of only
  stopwords gives an empty arm" cannot happen as written (A2).
- **HNSW unused at demo scale.** With ~405 chunks the planner chooses a sequential scan
  and a sort (verified), which is exact. The index and `ef_search` matter once the
  catalog grows; test #11 forces the index so the setting is proven anyway.
- **HNSW is approximate.** With the index in use and the settings above, recall at the
  depth is near-complete, not guaranteed; tests that assert exact ranks run without
  forcing the index.
- **Text-form tsquery rewrite.** Relies on `plainto_tsquery` emitting only `&` between
  quoted lexemes (true for this parser and config, verified on hyphenated words,
  URLs, paths, emoji, quotes). A future config with phrase output would need a test
  update; #9 and #21 would catch it.
- **NUL characters.** A query containing `\x00` makes asyncpg/Postgres raise (text
  cannot hold NUL). Not in the test 18 list; user text arrives in P3, whose input
  layer can reject it (suggestion, not built here).
- **Migration on a filled table.** Dropping and adding `tsv` rewrites `kb_chunks` and
  builds the HNSW index under an exclusive lock: about 405 rows, under a second.
- **Repeatable read.** A long search transaction holds a snapshot for a few
  milliseconds; no writes, so no serialization failures.
- Hard to reverse: nothing; 0003 downgrades cleanly to 0002.

## Out of scope
The `search_products` tool and saved preferences (P3); a REST route; numeric range
filters (Q-016); typed attributes, seed or schema changes; policy search (`get_policy`);
per-user message caps and the limit message (P3); admin index routes (GH-15); a stop-word
list (A2); NUL rejection (P3 input layer).

## Knowledge used
| Entry | What it says | Why it applies here | Call (confirm / wrong / outdated / answered) | Date |
|---|---|---|---|---|
| D-004 (confirmed 2026-11-18) | one Postgres with pgvector + unaccent; no other store | the config, generated column and HNSW all live in Postgres | confirm | 2026-11-29 |
| D-005 (approved, never confirmed) | romanian + unaccent full-text and cosine, RRF k = 60, then SQL filters, then group by product | the whole service; order kept as written (B1) | confirm | 2026-11-29 |
| D-006 (confirmed 2026-11-18) | outbox reindexing; price and stock never indexed, read live | variants read live; the worker stays as is; N9 | confirm | 2026-11-29 |
| D-009 (confirmed 2026-11-18) | `text-embedding-3-small`, model from env | `EMBEDDING_MODEL` checked; cache keyed by model | confirm | 2026-11-29 |
| D-010 (confirmed 2026-11-18) | prices and stock only from the DB | `price_minor`, `stock` in the output come from `product_variants` | confirm | 2026-11-29 |
| D-018 (approved, never confirmed) | no memory across sessions | the cache is passed per session; nothing global | confirm | 2026-11-29 |
| D-019 (confirmed 2026-11-26) | ledger row per paid call; global daily cap; no paid call at the cap | `embed_query` steps 3–6; `CostCapReached` | confirm | 2026-11-29 |
| D-021 (confirmed 2026-11-18) | English code/docs, Romanian catalog text | English errors and code; Romanian fixture text | confirm | 2026-11-29 |
| PATTERN-001 (confirmed 2026-11-26) | money in integer bani | `max_price_minor`, `price_minor` | confirm | 2026-11-29 |
| PATTERN-002 (approved) | tool params are IDs, enums, free-text queries | `SearchQuery` fits the P3 tool; no price input except a filter bound | confirm | 2026-11-29 |
| PATTERN-006 (confirmed 2026-11-25) | Pydantic for every input | `SearchQuery` | confirm | 2026-11-29 |
| PATTERN-008 (confirmed 2026-11-19) | SQLAlchemy with bound parameters; schema through Alembic | the fused query; `set_config` instead of a formatted `SET LOCAL`; 0003 | confirm | 2026-11-29 |
| PATTERN-011 (confirmed 2026-11-29) | cap before the call, ledger after, prices from `PRICE_*` | `embed_query`; per-user caps are P3 | confirm | 2026-11-29 |
| PATTERN-012 (confirmed 2026-11-29) | providers behind interfaces; stub in tests | `EmbeddingProvider` injected; stub alias | confirm | 2026-11-29 |
| PATTERN-014 (candidate, confirmed 2026-11-26) | models first, one reviewed revision, drift green | 0003 (hand-written parts named above) | confirm | 2026-11-29 |
| PATTERN-016 (candidate, confirmed 2026-11-26) | one JSON type per attribute key | exact JSON-typed attribute match is meaningful only because of it | confirm | 2026-11-29 |
| PATTERN-018 (candidate) | paid-call ledger row in its own transaction, committed at once | step 6 (criterion says "as PATTERN-018") | confirm | 2026-11-29 |
| PATTERN-019 (candidate) | tests never build the real client; stubs injected | the conftest guard covers search tests unchanged | confirm | 2026-11-29 |
| C-001 (confirmed 2026-11-26) | REST shapes | relied on as unchanged (N8); no consumer files | confirm | 2026-11-29 |
| External · OpenAI | embeddings, 1536 dims | `check_vectors(result, 1)` | confirm | 2026-11-29 |
| Q-013 | 1 EUR/day default until answered | the cap default through `daily_cap_eur` | still open | 2026-11-29 |
| Q-016 (partial answer 2026-11-29) | exact-match attribute filters now; numeric ranges deferred | filters #13 | answered (partial) | 2026-11-29 |

### Considered, not applied
- PATTERN-003 — quoting chunks as data happens when results reach the LLM (P3).
- PATTERN-004/005 — output guard and fixed texts: P3 (the limit message).
- PATTERN-007 — no route.
- PATTERN-010 — nothing here changes indexed data.
- PATTERN-015 — no API test (no route).
- PATTERN-017 — no versioned write.
- C-003 — the tool schema is P3; this service only fits it (PATTERN-002).
- D-024 — no new table.

### Assumptions (no entry behind them; each needs the user's call at gate B)
- **A1** Existing assertions change because B3 changes the behaviour they pin: `test_migrations.py` head `"0002"` → `"0003"`; `test_schema.py` `kb_chunks.tsv` NOT NULL and out of `NULLABLE`; `test_indexing_schema.py::test_a_chunk_without_tsv_is_valid` replaced by `test_tsv_is_generated_from_text`; `test_worker.py::test_product_chunk_is_stored` `tsv_null is True` → `is False`. Nothing else removed or weakened. Needs your explicit OK (AGENTS.md: never change an existing assertion to make code pass).
- **A2** Postgres 16 has no Romanian stop-word list, so "a query of only stopwords" is read as "a query with no lexemes" (punctuation only, e.g. `"?! …"`): empty full-text arm, vector arm still runs. Common words stay searchable. Option, not built: a stop-word list (a new requirement; recorded as a new open question if you want it considered at the P3 evals).
- **A3** Besides `hnsw.ef_search = 100`, the vector arm sets `hnsw.iterative_scan = strict_order` (pgvector ≥ 0.8), both through `set_config(…, true)` (= `SET LOCAL`). Without it the arm returned 98, not 100, chunks when policy chunks were scanned and dropped.
- **A4** Store and chunk type (product, reviews) bound each arm: they define what is searched (N1), not a D-005 "filter"; user filters (category, brand, attributes, price, stock) apply only after RRF.
- **A5** The cache is checked first: a hit makes no paid call, so it is served even at the cap or with a config problem.
- **A6** Config check order: model, key, price, cap; an invalid `DAILY_COST_CAP_EUR` is a `SearchConfigError` (fail closed, as GH-13 A7). `SearchConfigError` subclasses the ledger's `ConfigError`.
- **A7** The five category slugs move to `app/schemas/catalog.py` (`CategorySlug`, `CATEGORY_SLUGS`); `seed/schema.py` imports them, so `app/` never imports `seed/`.
- **A8** `CostCapReached` lives in `app/usage/ledger.py` (P3 reuses it); `EmbeddingError` is the existing one from `app/indexing/embeddings.py`, re-exported.
- **A9** Full-text: `replace(plainto_tsquery(cfg, q)::text, ' & ', ' | ')::tsquery`; ties in the arms go to the lower chunk id (vector: inside the ranking, not the `LIMIT`).
- **A10** One read transaction at REPEATABLE READ (filters and returned variants agree); grouping in Python over the ≤ 200 filtered candidates; matched chunks ordered by score, then chunk id.
- **A11** Input types reuse the catalog ones: `brand` and string attribute values are `Text` (stripped, non-empty); `max_price_minor` is `Count` (≤ 2,147,483,647, the column's range); `store_id` is `Id`; strict ints and bools; `query` stripped then 1–500.
- **A12** The embedded text and the full-text text are both the normalized query.
- **A13** A provider error writes no ledger row (no completed call); a wrong-size vector writes the row first, then raises `EmbeddingError` (as the worker).
- **A14** Entry point `hybrid_search(sessionmaker, query, *, provider, env=os.environ, cache=None, user_id=None) -> list[ProductHit]`; the caller builds the provider (P3 from env); tests pass the stub and `ENV`.

No PROPOSAL: no approved decision, pattern or contract changes. Suggestions (not
built): a Romanian stop-word list (A2); NUL rejection in the P3 input layer; a
candidate pattern for "per-session cache of a paid call result" if P3 reuses it.

## Gate B
- Decision: approved — 2026-11-29 — the user: "aprob tot". Every knowledge-used call confirmed as listed; A1 (four existing assertions change because of B3) explicitly approved; A2–A14 approved as written; no stop-word list, no NUL rejection (suggestions only). D-005, D-018, PATTERN-002, PATTERN-018, PATTERN-019 marked Confirmed 2026-11-29.
