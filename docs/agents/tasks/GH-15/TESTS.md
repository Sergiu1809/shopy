# Tests — GH-15

> Written by the test author before any code. Every new test failed first, for the right reason.

## Summary
- Added: 53 tests (25 test functions, parametrized) · 2 unit, 51 integration
  - `backend/tests/test_admin_index.py`: 52 (PATTERN-015: httpx + ASGITransport, the rolled-back `session`; starting rows inserted with SQLAlchemy Core, outbox rows with an explicit `enqueued_at`)
  - `backend/tests/test_admin_index_worker.py`: 1 (P2 done-when on `indexing_db`, `get_session` overridden with `indexing_sessionmaker`, the stub provider and `process_next`, A8)
- Approach: every acceptance point of PLAN.md "Acceptance points → tests" has its named test. Before the build, all 53 fail because the three routes don't exist (404 "Not Found" from the router, so 404 ≠ 200/202/422 and missing OpenAPI paths), plus the matrix defect below.
- Existing tests changed: 1 (A1, approved at gate B) · removed: 0
  - `test_admin_products.py`: `ROUTES` gains `("post", "/admin/products/{product_id}/reindex")`; `test_openapi_lists_every_admin_product_route` is red until the route exists ("Extra items in the right set").
- Red run (2026-11-29, full suite): 54 failed (the 53 new + the A1 test), 949 passed. ruff, ruff format, mypy clean.

## Acceptance point → tests
All in `backend/tests/test_admin_index.py` unless named otherwise. Red reason: "404" = the route does not exist yet (`{"error":{"code":"not_found","message":"Not Found"}}`).

| # | Ticket | Acceptance point | File | Test(s) | Red reason before code |
|---|---|---|---|---|---|
| 1 | GH-15 | The three routes are admin-only (401, 403, `require_admin`) through the `test_admin_access.py` matrix | test_admin_index.py | `test_index_routes_are_in_the_admin_matrix`; `test_admin_matrix_includes_the_product_routes` (defect reproduction, below) | `ADMIN_ROUTES` is `[('GET', '/admin/__probe')]`: routes missing **and** the matrix defect |
| 2 | GH-15 | OpenAPI lists the new routes | test_admin_products.py, test_admin_index.py | `test_openapi_lists_every_admin_product_route` (A1); `test_openapi_lists_the_index_routes` | the paths are missing from `/openapi.json` |
| 3 | GH-15 | `POST /admin/reindex` → 202 `{"enqueued": n}`; rows `(product\|reviews, id, full)` per product, `(policy, id, full)` per policy | test_admin_index.py | `test_full_reindex_enqueues_every_source` (3 products, 2 policies → 8) | 404 |
| 4 | GH-15 | Always enqueues, even with rows pending | test_admin_index.py | `test_full_reindex_repeats` (16 rows) | 404 |
| 5 | GH-15 | Empty catalog → 202 `{"enqueued": 0}` | test_admin_index.py | `test_full_reindex_of_nothing` | 404 |
| 6 | GH-15 | No body on either POST: JSON or non-JSON text ignored (N5) | test_admin_index.py | `test_reindex_ignores_a_body` × {all, product} × {json, not-json} | 404 |
| 7 | GH-15 | `POST /admin/products/{id}/reindex` → 202 `{"enqueued": 2}`; rows `(product, id, full)`, `(reviews, id, full)`; version and `updated_at` unchanged; other products no row | test_admin_index.py | `test_product_reindex_enqueues_product_and_reviews` | 404 |
| 8 | GH-15 | Unknown product → 404 `not_found` "Product not found.", id not echoed, no row | test_admin_index.py | `test_product_reindex_unknown_is_404` | message "Not Found" ≠ "Product not found." |
| 9 | GH-15 | Bad path id `0`, `-1`, `2**63`, `abc` → 422 with fields, no row | test_admin_index.py | `test_product_reindex_bad_id_is_422` × 4 | 404 |
| 10 | GH-15 | index-status shape (top, item, `product`, `reviews`, `summary` keys exact) | test_admin_index.py | `test_index_status_shape` | 404 |
| 11 | GH-15 | `indexed_version` from the product chunk (null if none; reviews/policy chunks don't count), `current_version`, `up_to_date` | test_admin_index.py | `test_versions_and_up_to_date` | 404 |
| 12 | GH-15 | Paging as `/admin/products` (by id, limit/offset, default 50, total, past the end, 422 with `query.limit`/`query.offset`) | test_admin_index.py | `test_index_status_pages_by_id`, `test_index_status_default_limit_is_50`, `test_index_status_past_the_end`, `test_index_status_bad_paging_is_422` × 5 | 404 |
| 13 | GH-15 | Summary over every product, not the page | test_admin_index.py | `test_summary_is_over_every_product` (`limit=1`) | 404 |
| 14 | GH-15 | Row states: pending (incl. blocked: attempts 0 + error), given up (attempts ≥ 5), done counts nowhere | test_admin_index.py | `test_row_states` | 404 |
| 15 | GH-15 | Given up only while no later row (by `enqueued_at`, then `id`) of the same source finished | test_admin_index.py | `test_given_up_only_while_no_later_row_finished` × 10 (alone; later/earlier finished; later only pending; later given up too; reviews or other product finished; later time with lower id; same time higher/lower id) | 404 |
| 16 | GH-15 | `last_error` from the newest not-done row (NULL included); cap text; null when all done/none; superseded given-up row skipped (A2); older pending still shows | test_admin_index.py | `test_last_error_is_from_the_newest_row_not_done` × 11 | 404 |
| 17 | GH-15 | `reviews` block: chunks count, own pending/given_up/last_error | test_admin_index.py | `test_reviews_block` | 404 |
| 18 | GH-15 | Policies and deleted products only in the summary (same given-up rule) | test_admin_index.py | `test_policies_and_deleted_products_only_in_summary` | 404 |
| 19 | GH-15 | `last_error` verbatim, 500 characters | test_admin_index.py | `test_last_error_is_verbatim` | 404 |
| 20 | GH-15 | P2 done-when: PATCH A → only A outdated with a pending row → worker (stub) → one call with A's text → all up to date, B and C chunks unchanged | test_admin_index_worker.py | `test_editing_one_product_reindexes_only_it` | the first `GET /admin/index-status` is 404 (setup and the first worker drain pass) |

## Not automated
| Acceptance point | Why | Covered by |
|---|---|---|
| 21 Manual test: none (N6) | no path in `.github/manual-test-paths` changes | PR says "Manual test: not needed" |
| 22 `docs/API.md` "Admin · index" examples; C-001 Evidence edit | documentation | reviewer at gate C |
| B2 "doesn't lock the product row" | no observable effect without a concurrency harness; the plan's route takes no lock | reviewer (code read) |

## Changes after a logic change
| Date | Test | What changed | Why (trigger) |
|---|---|---|---|

## Reproductions for in-delivery fixes
| Date | Defect | Test | Red reason before the fix |
|---|---|---|---|
| 2026-11-29 | `test_admin_access.py::admin_routes()` enumerates only top-level `app.routes`; FastAPI 0.163.2 (locked since GH-1) keeps each included router as one `_IncludedRouter` entry, so `ADMIN_ROUTES == [('GET', '/admin/__probe')]` and brief test 15 runs over no real admin route. Point 1 (the index routes covered by the matrix) can't hold without the fix. Fix (in an existing test file, needs the user's OK): walk `route.original_router.routes` for included routers in `admin_routes()` and in the lookup of `test_every_admin_route_depends_on_require_admin`. A trial run with that change (not committed): 43 passed, the 9 GH-6 routes included | `test_admin_index.py::test_admin_matrix_includes_the_product_routes` | `('GET', '/admin/products') not in [('GET', '/admin/__probe')]` |

## Mechanical fixes by the builder
| Date | Test | Fix | Checked by reviewer |
|---|---|---|---|
