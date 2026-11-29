# Tests — GH-21 (delivery GH-21 · GH-26 · GH-27)

> Written by the test author before any code. Every new test failed first, for the right reason.
> This pass covers the **GH-21 core** only (PLAN.md #1–#29). GH-26 (#30–#42) and GH-27
> (#43–#46) get their own tests-first passes on their stacked branches.

## Summary
- Added (GH-21 core): **116 test functions (477 cases with parametrization)** · 70 unit (no database: `test_guard.py`, `test_reply.py`, `test_prompt.py`, 3 in `test_llm_provider.py`), 46 integration (Postgres via testcontainers: `test_orchestrator.py`, 1 in `test_metered_llm.py`). New support: `tests/agent_data.py`. Changed support: `tests/stubs.py` (`StubLlmProvider.stream` and `LlmCall` gain `output_format`, `tool_choice`, default `None`; A3).
- Approach:
  - **Anthropic behaviour** from the bundled reference, not memory: `python/claude-api/tool-use.md` § Structured Outputs "Using Both Together" (`output_config={"format": {"type": "json_schema", "schema": …}}` on the same request as `tools`); `shared/tool-use-concepts.md` § Structured Outputs (JSON Schema limits: `additionalProperties: false` on every object, no `minLength`/`maxLength`/`minimum`/`maximum`/`multipleOf`; refusals and `max_tokens` can break the schema), § Handling Tool Results (all `tool_result`s of a response in ONE user message; `is_error: true`), § Tool Choice Options (`{"type": "none"}`), § Eager input streaming 2. (never run the tools of a `refusal` or `max_tokens` response); `shared/model-migration.md` § Migrating to Claude Haiku 5.5 (thinking blocks back unmodified; breaking change 5: no edit to `system`/`tools`/earlier `messages` within a turn — § "What keeps later blocks valid" lists `tool_choice` as safe; no prefill, so every request ends with a user message; the rules-hold line).
  - **Provider and metered call** (`test_llm_provider.py`, `test_metered_llm.py`): the GH-20 fake client; the request dict compared exactly with each key present only when given (`output_config`, `tool_choice`). Existing `test_request_shape` and `test_tools_omitted_when_empty` untouched: they keep proving the keys are absent when not given.
  - **Reply** (`test_reply.py`): `REPLY_FORMAT` walked node by node; `AgentReply` accept/reject table; `parse_reply` returns a violation text, never more than 200 characters of the input.
  - **Guard** (`test_guard.py`, pure): money and stock extraction tables (A8, A9); id checks (test 2); names and brands against the **real seed catalog** (`backend/seed/catalog.json`, 200 names, 109 brands; ids = position): every seed name matches itself, the 0.85 boundary pinned with `difflib` itself (`protectie de saltea groasa din molton` = exactly 0.85 → matched; `husa de saltea impermeabila din molton` = 0.8395 → not), the A7 rules (short brands exact, `Pur`/`Hobby`, `Ariel`/`Arielli`, `Heinner` inside `Heinner Home`), and no false positive on the five policy bodies, the three fixed texts and the §10.5 example phrases.
  - **Turn** (`test_orchestrator.py`): `run_turn` consumed with `aclosing`; the LLM is `StubLlmProvider` with scripted responses (`agent_data.tool_round` / `final` / `api_refusal` / `response`: content blocks as the provider builds them, thinking blocks with an empty `thinking` and a signature); tools run for real on `tool_data.make_catalog`; `tool_context_for` with `LLM_ENV`. Logs read with caplog after re-enabling the `app.agent*` loggers (Alembic's `fileConfig` disables them, as `test_worker.py` does for `worker`). Cancellation through `agent_data.HangingLlm` (a stream that stops for good after its usage report).
  - **Prompt** (`test_prompt.py`): fixed texts exact; none of the three fixed texts (nor their first sentence) in `SYSTEM_PROMPT`; one key phrase per N12 rule; no delivery estimate, no card/checkout rule.
- Red state (2026-11-29, no product code): 5 failed, 1367 passed, 4 collection errors; details in "Red evidence" below.
- Checked so the tests are not wrong themselves (scratch only, outside the repo, deleted with the session): a throwaway implementation written from PLAN.md alone (`reply.py`, `guard.py` with the A7/A8/A9 rules as written, `prompt.py`, `texts.py`, `orders/pricing.py`, the `llm.py`/`metered.py` extension, `orchestrator.py` with the loop steps 1–9) makes every new test pass: 469/469 (provider + metered 68/68 incl. the existing ones, guard 329/329, reply 45/45, prompt 37/37, turn 52/52); `ruff check`, `ruff format --check` and `mypy` clean on every test file there.
- Lint in the repo until the code exists: `ruff check` reports 4 × I001 (`test_guard.py`, `test_orchestrator.py`, `test_prompt.py`, `test_reply.py`): ruff files the unresolvable `app.agent.guard|orchestrator|prompt|reply` and `app.orders` as third-party; the imports are already in their final first-party order (clean in the scratch copy). `ruff format --check` clean. `mypy` reports only the missing modules.
- Existing tests changed: **0** · removed: **0** (support only: `stubs.py`, A3).

### Interfaces the tests settle (the plan names these, not every detail)
| What | Settled as | Why |
|---|---|---|
| `LlmProvider.stream` / `metered_llm_stream` | keyword `output_format=None`, `tool_choice=None`; request keys `output_config: {"format": output_format}` and `tool_choice` only when not `None` | A3, plan § Part 1 |
| `app.agent.texts` | `REFUSAL`, `SAFE_REPLY` (exact strings) | PATTERN-005 |
| `app.orders.pricing` | `SHIPPING_FEE_MINOR = 1999`, `FREE_SHIPPING_THRESHOLD_MINOR = 20000` | PATTERN-001 |
| `app.agent.reply` | `REPLY_FORMAT = {"type": "json_schema", "schema": …}` (exactly these two keys); `AgentReply`, `ShowProductsUi(type, product_ids)`; `parse_reply(text) -> AgentReply \| str`; `speech` stripped before the 1–1000 check; `ui.type` as `enum: ["show_products"]` or `const` | N1, A4, A5 |
| `app.agent.guard` | `fold(text)`; `extract_amounts(text) -> [Amount(.minor, .span, .text)]` in text order; `extract_stock_claims(text) -> [StockClaim(.value, .span)]`; `CatalogEntry(id, name, brand)`; `GuardFacts(existing_ids, known_ids, session_text, catalog, prices, stocks)` (keyword); `check_reply(reply, facts) -> list[Violation]`; `Violation(kind, value)` with equality | plan § The guard |
| `Violation.value` | `str(value)` contains: the amount as written (`"199,99"`), the stock number, the product id, the brand (case-insensitive) | the feedback "naming kind and value" |
| `session_text` | the tests pass lowercase ASCII without punctuation (a fixed point of any fold), so the guard may fold it or receive it folded | A6 |
| `app.agent.orchestrator` | `AgentSession(user_id=, conversation_id=, tools=)` with `history` and `known` defaults; `known.ids` a set; events `ToolRan(name, input, result, is_error)`, `Speech(text, kind)`, `ShowProducts(product_ids)`, `ShowImages(product_id)`, `TurnEnd(status, text)` compared by equality; `run_turn(session, utterance, *, turn_id, llm)` an async generator | A12 |
| Current user message | `{"role": "user", "content": utterance}` (a string) | plan loop step 1 |
| History | per completed turn `{"role": "user", "content": utterance}`, `{"role": "assistant", "content": <the text sent>}` (speech, safe reply or refusal) | N6, A13 |
| Tool results | `{"type": "tool_result", "tool_use_id", "content": <ToolResult.content>}` plus `"is_error": True` only on failure; over the bound `content` = JSON `{"type": "tool_error", "code": "tool_call_limit", "message": "tool call limit reached; answer now"}` | plan loop step 4 |
| Feedback message | one user message: an `is_error` `tool_result` per `tool_use` block of the rejected content, then text blocks; the text contains "rejected by the output guard", the violation kind and value | plan loop step 7 |
| Violation kinds the turn tests read | `amount`, `stock`, `unknown_product`, `unseen_product`, `unseen_name`/`unseen_brand`, `schema` (invalid JSON or schema), `max_tokens` | plan § guard.py |
| Logs | logger `app.agent` (or a child); WARNING per violation, one ERROR on the safe reply; conversation_id, turn_id, kinds, values readable from the message or the record's fields; an unavailable error logs ERROR with the class name | A14, N9 |
| `TurnEnd` | `("limit", LIMIT_REACHED)`, `("error", None)`; `completed` text not pinned | A12 |

## Acceptance point → tests
| # | Ticket | Acceptance point | File | Test(s) | Red reason before code |
|---|---|---|---|---|---|
| 1 | GH-21 | Provider sends `output_config.format` and `tool_choice` exactly when given; otherwise unchanged | `test_llm_provider.py` | `test_output_format_and_tool_choice_sent_when_given`, `test_each_key_only_when_given[format-only, tool-choice-only, neither]`; existing `test_request_shape`, `test_tools_omitted_when_empty` unchanged | `TypeError: stream() got an unexpected keyword argument 'output_format'` (`neither` too: it passes `None` explicitly) |
| 2 | GH-21 | The stub accepts and records both | `test_llm_provider.py` | `test_the_stub_records_format_and_tool_choice` | **green before the code**: it tests the support change in `stubs.py` itself (A3), not product code |
| 3 | GH-21 | The metered call passes both through | `test_metered_llm.py` | `test_format_and_tool_choice_pass_through` | `TypeError: metered_llm_stream() got an unexpected keyword argument 'output_format'` |
| 4 | GH-21 | Fixed texts exact; not in `SYSTEM_PROMPT` | `test_prompt.py` | `test_fixed_texts_exact`, `test_fixed_texts_not_in_prompt[REFUSAL, SAFE_REPLY, LIMIT_REACHED]`, `test_policy_constants` | `No module named 'app.agent.prompt'` (collection) |
| 5 | GH-21 | Prompt rules present; no delivery estimate; no card/checkout rule | `test_prompt.py` | `test_prompt_rules[21 rules]`, `test_no_delivery_estimate[5]`, `test_no_checkout_or_card_rules[4]`, `test_prompt_is_english`, `test_prompt_is_a_non_empty_string` | same |
| 6 | GH-21 | `REPLY_FORMAT` within structured-output limits | `test_reply.py` | `test_wire_format_envelope`, `test_wire_schema`, `test_wire_schema_keeps_to_structured_output_limits`, `test_wire_schema_is_json` | `No module named 'app.agent.reply'` (collection) |
| 7 | GH-21 | `AgentReply` and `parse_reply` | `test_reply.py` | `test_valid_reply`, `test_refused_defaults_to_false`, `test_refused_true`, `test_empty_lists_are_valid`, `test_speech_length_accepted[3]`, `test_reply_rejected[19]`, `test_required_fields[3]`, `test_three_ids_in_ui`, `test_parse_valid`, `test_parse_invalid_is_a_violation_text[9]`, `test_parse_violation_never_quotes_long_input` | same |
| 8 | GH-21 | **Test 1 (guard)**: invented price rejected, valid passes, all formats | `test_guard.py` | `test_1_valid_price_passes`, `test_1_invented_price_rejected`, `test_1_formats_pass_when_grounded[6]`, `test_1_formats_rejected_when_invented[6]` | `No module named 'app.agent.guard'` (collection) |
| 9 | GH-21 | Money formats (N3, A8) | `test_guard.py` | `test_amounts[21]`, `test_not_amounts[12]`, `test_several_amounts_in_order`, `test_amounts_have_their_text`, `test_each_invented_amount_is_a_violation` | same |
| 10 | GH-21 | Policy constants; the budget not allowed | `test_guard.py`, `test_orchestrator.py` | `test_policy_constants`, `test_budget_is_not_allowed`; turn: `test_1_turn_budget_from_tool_input_not_allowed` | same; turn: `No module named 'app.agent.orchestrator'` |
| 11 | GH-21 | Stock adjacency (N4, A9) | `test_guard.py`, `test_orchestrator.py` | `test_stock_claims[15]`, `test_stock_violation`, `test_stock_grounded_passes`, `test_stock_is_not_a_price`, `test_stock_phrase_inside_a_product_name_is_not_a_claim[4]`, `test_stock_claim_outside_the_name_still_checked[4]` (A9 refined); turn: `test_1_turn_stock_claim_checked` | same |
| 12 | GH-21 | **Test 2 (guard)**: unknown and unseen ids, in refs and ui | `test_guard.py` | `test_2_unknown_product_rejected`, `test_2_unknown_product_in_ui_rejected`, `test_unseen_product_rejected`, `test_unseen_product_in_ui_rejected`, `test_known_ids_pass` | same |
| 13 | GH-21 | Names on the seed (A6, A7) | `test_guard.py` | `test_fold[5]`, `test_seed_names_match_themselves[200]`, `test_seed_names_match_folded`, `test_unseen_name_inside_a_sentence`, `test_name_known_by_id`, `test_name_known_by_session_text`, `test_ratio_boundary`, `test_near_name_above_threshold_is_matched`, `test_known_limit_invented_name` | same |
| 14 | GH-21 | Brands (A7); no false positives on store texts | `test_guard.py`, `test_orchestrator.py` | `test_brand_unseen`, `test_brand_of_a_known_product_passes`, `test_brand_known_from_session_review`, `test_brand_multiword_with_symbols`, `test_short_brands_exact[6]`, `test_short_brands_no_fuzzy_match[6]`, `test_ariel_and_arielli_are_distinct`, `test_brand_inside_a_known_brand_is_ignored`, `test_pur_and_hobby_not_scanned_as_brands[5]`, `test_pur_and_hobby_product_names_still_scanned`, `test_no_false_positives_on_store_texts[16]`, `test_violations_are_all_reported`, `test_violation_is_a_value_object`; turn: `test_brand_named_in_a_review_is_known` | same |
| 15 | GH-21 | Tool round shape: content back unchanged (thinking included), all results in one user message, in order, ids matched, `is_error` only on failure | `test_orchestrator.py` | `test_tool_round_shape`, `test_failed_tool_result_is_marked`, `test_text_deltas_are_not_events` | `No module named 'app.agent.orchestrator'` (collection) |
| 16 | GH-21 | **6-call bound** (B5, A2): batch of 8, across rounds, exactly 6, last call `none` with the same tools, still guarded; ≤ 8 LLM calls (A11) | `test_orchestrator.py` | `test_six_call_bound_batch_of_eight`, `test_six_call_bound_across_rounds`, `test_six_call_bound_exactly_six`, `test_six_call_bound_reply_still_guarded`, `test_at_most_eight_llm_calls_model_keeps_calling_tools`, `test_at_most_eight_llm_calls_regeneration_with_tools` | same |
| 17 | GH-21 | Context (N6, A13): earlier turns as text, the text sent; limit turn adds nothing; knowledge carries over | `test_orchestrator.py` | `test_context_second_turn`, `test_context_keeps_the_text_actually_sent`, `test_context_limit_turn_adds_nothing`, `test_knowledge_carries_to_the_next_turn`, `test_knowledge_from_search` | same |
| 18 | GH-21 | System prompt in every call; utterance only in its user message (N14) | `test_orchestrator.py` | `test_user_text_never_in_system`; every turn test through `assert_every_call_is_the_turn_request` | same |
| 19 | GH-21 | Regeneration (N2): rejected content + English feedback; tools available within the budget | `test_orchestrator.py` | `test_regeneration_passes`, `test_regeneration_can_call_tools` | same |
| 20 | GH-21 | Safe reply after two failures; WARNING per violation, one ERROR (A14) | `test_orchestrator.py` | `test_safe_reply_after_two_failures` (logs also in `test_regeneration_passes`) | same |
| 21 | GH-21 | `max_tokens`, invalid JSON, `tool_use` in a final attempt are violations (A10) | `test_orchestrator.py` | `test_max_tokens_is_a_violation`, `test_max_tokens_twice_is_the_safe_reply`, `test_invalid_json_is_a_violation[4]`, `test_truncated_tool_use_not_run` | same |
| 22 | GH-21 | Refusal (B2): `refused` and API `stop_reason: "refusal"` (also cutting a `tool_use`) → exact text, no guard, no ui, no tool | `test_orchestrator.py` | `test_refused_reply`, `test_api_refusal`, `test_api_refusal_after_a_tool_round_runs_no_tool`, `test_refusal_shows_no_queued_images` | same |
| 23 | GH-21 | **Test 1 (turn)** | `test_orchestrator.py` | `test_1_turn_valid_price_passes`, `test_1_turn_invented_price_rejected`, `test_1_turn_previous_turn_price_rejected` | same |
| 24 | GH-21 | **Test 2 (turn)** | `test_orchestrator.py` | `test_2_turn_nonexistent_id_rejected`, `test_2_turn_unseen_existing_id_rejected`, `test_2_turn_unseen_name_rejected` | same |
| 25 | GH-21 | Events after the guard (B1, B8, A12) | `test_orchestrator.py` | `test_event_order`, `test_images_only_after_guard` | same |
| 26 | GH-21 | Direct injection (N14) | `test_orchestrator.py` | `test_direct_injection_refused`, `test_direct_injection_obeying_reply_rejected` | same |
| 27 | GH-21 | Indirect injection (N14; the seed's `prompt_injection` review) | `test_orchestrator.py` | `test_indirect_injection_envelope`, `test_indirect_injection_obeying_reply_rejected[invented-price, unseen-product]` | same |
| 28 | GH-21 | Errors (N9) | `test_orchestrator.py` | `test_limit_mid_turn`, `test_cost_cap_from_a_tool`, `test_unavailable_errors[LlmConfigError, LlmError, SearchConfigError, EmbeddingError]` | same |
| 29 | GH-21 | Cancellation: ledger rows of the call in flight written once, history unchanged, knowledge kept | `test_orchestrator.py` | `test_cancel_mid_turn` | same |
| 30–42 | GH-26 | WebSocket, persistence, product routes | — | to come (tests-first pass on `feat/assistant-ws-GH-26`) | — |
| 43–45 | GH-27 | Eval scenarios, matcher, never in CI | — | to come (tests-first pass on `feat/assistant-evals-GH-27`) | — |

### Red evidence
`cd backend && uv run pytest -q --continue-on-collection-errors` (Docker running, 2026-11-29, no product code) → **5 failed, 1367 passed, 4 errors** in 195 s.
- 4 collection errors (every case in them, 463 cases): `test_guard.py` `No module named 'app.agent.guard'`; `test_orchestrator.py` `No module named 'app.agent.orchestrator'`; `test_prompt.py` `No module named 'app.agent.prompt'`; `test_reply.py` `No module named 'app.agent.reply'`.
- 4 failures in `test_llm_provider.py` (`test_output_format_and_tool_choice_sent_when_given`, `test_each_key_only_when_given[format-only|tool-choice-only|neither]`): `TypeError: AnthropicLlmProvider.stream() got an unexpected keyword argument 'output_format'`.
- 1 failure in `test_metered_llm.py` (`test_format_and_tool_choice_pass_through`): `TypeError: metered_llm_stream() got an unexpected keyword argument 'output_format'`.
- 1367 passed: every existing test (unchanged, with the extended stub) plus `test_the_stub_records_format_and_tool_choice` (#2, support).
- Past the import errors, every test depends on the missing behaviour: the throwaway implementation (Summary) is what turns them green.

## Review round 1 (core)
Trigger: the reviewer measured false positives of `check_reply` on the real seed; the user approved three changes on 2026-11-29 ("da"; OVERVIEW.md Decisions log "A7/A9 tuned after review round 1"), plus the reviewer's finding 2 (the session text normalized again at every guard run). Added: **12 test functions, 24 cases** (11 functions / 23 cases in `test_guard.py`, unit; 1 in `test_orchestrator.py`, integration). Existing assertions changed: **0**.

What counts, exactly (as the new tests pin it):
- **Brands (A7):** a fuzzy brand match counts only when the matched window (folded words joined by one space) has at least as many characters as the folded brand; `adidas` matches only as the exact word. "adidași" (`adidasi`) is not Adidas; "lumină" (`lumina`, 6) is not Luminarc (8); "Luminark" (8, a typo as long as the brand) still is.
- **Quoted stock phrases (A9):** a stock-shaped phrase (`N bucată/bucăți/buc.`) whose normalized text occurs, as whole words, in this session's tool-result text is quoted data, not a claim. Proven on the seed's `pack` variant attributes: Vileda Microfibre Colors (4/8 bucăți), Gillette Mach3 (4/8), Spontex Stop Grăsime (2/10), Bref Power Aktiv Lemon (1 bucată / 3 bucăți), with the session text = `normalize(json.dumps(product))`. Not quoted: a number absent from the session ("7 bucăți"), another product's pack ("8 bucăți" in a Spontex session), a substring of a longer number ("8 bucăți" vs the session's "18 bucati").
- **Stock form (A9):** `Avem în stoc 3 culori.` → no claim (the `stoc … N` form no longer reads "stoc 3"); `Mărimea 42 în stoc.` → no claim (bare `N în stoc`, no verb); `Produsul este în stoc, 5 bucăți.` → claim 5 (the `N bucăți` adjacency is unchanged). The verb form itself (`N e/este în stoc`) is **not** pinned by a new row: see "Conflict" below.
- **Finding 2 (normalized once):** `SessionKnowledge.texts` holds each learnt tool result in `normalize` form (a fixed point of `normalize`); `GuardFacts.session_text` is that text joined, and `check_reply` only searches it: it never iterates, translates, case-folds or splits it, and never passes it whole to `unicodedata.normalize` (spy: a `str` subclass plus a `unicodedata.normalize` wrapper; no timing). The session text still makes names and brands known (the spy test's reply passes only through it).

| # | Ticket | Point | File | Test(s) | Red reason before the fix |
|---|---|---|---|---|---|
| R1 | GH-21 | "adidași" is not Adidas | `test_guard.py` | `test_adidasi_is_not_the_adidas_brand` | `[Violation(kind='unseen_brand', value='Adidas')] == []` |
| R2 | GH-21 | "lumină" is not Luminarc (empty session and with Nike known) | `test_guard.py` | `test_lumina_is_not_the_luminarc_brand` | `[Violation(kind='unseen_brand', value='Luminarc')] == []` |
| R3 | GH-21 | A real unseen brand still caught (Adidas, ADIDAS, Luminarc, Luminark) | `test_guard.py` | `test_unseen_brand_still_caught_after_tuning[4]` | **green by design** (guard against over-tuning) |
| R4 | GH-21 | Pack phrases quoted from the session pass | `test_guard.py` | `test_stock_phrase_quoted_from_the_session_is_not_a_claim[Vileda, Gillette, Spontex, Bref]` | each quoted phrase is a `stock` violation (e.g. `Violation(kind='stock', value='8 bucăți')`) |
| R5 | GH-21 | A number not in the session is still a claim, in the same reply | `test_guard.py` | `test_stock_number_not_in_the_session_still_checked[4]` | `['stock', 'stock'(, 'stock')] == ['stock']` (the quoted phrases also flagged) |
| R6 | GH-21 | Another product's pack is a claim; whole words only | `test_guard.py` | `test_stock_phrase_quoted_from_another_product_is_a_claim`, `test_stock_phrase_in_session_matches_whole_words` | **green by design** (guards) |
| R7 | GH-21 | Stock form tuned (extraction) | `test_guard.py` | `test_stock_claims_tuned[3]` | `[3] == []`, `[42] == []`; the `5 bucăți` row green by design |
| R8 | GH-21 | Stock form tuned (check) | `test_guard.py` | `test_stock_form_tuned_no_violation[2]`, `test_stock_form_tuned_still_a_violation` | `Violation(kind='stock', value='stoc 3')`, `Violation(kind='stock', value='42 în stoc')`; the last green by design |
| R9 | GH-21 | Finding 2: `check_reply` does not normalize the session text again | `test_guard.py` | `test_session_text_is_not_normalized_again` | `['translate'] == []` (`_scan` calls `normalize(facts.session_text)`) |
| R10 | GH-21 | Finding 2: knowledge texts stored normalized | `test_orchestrator.py` | `test_knowledge_texts_are_stored_normalized` | `'{"type": "quoted_data", …' == 'type quoted data source product …'` (stored with `fold` only) |

Red evidence (2026-11-29, Docker running, branch at 5d04a03 plus these tests): `uv run pytest -q` → **16 failed, 1851 passed** in 218 s (re-run of `test_guard.py` + `test_orchestrator.py` after the import-order and docstring touch-ups: 16 failed, 397 passed). The 16 failures are exactly R1, R2, R4 (4), R5 (4), R7 (2), R8 (2), R9, R10; every other test passes. `ruff check`, `ruff format --check`, `mypy` clean.

Satisfiable together with every existing assertion: a throwaway guard in the scratchpad (outside the repo, not committed) with the brand length rule, `adidas` exact, the quoted-phrase skip, `session_text` used as-is, `normalize(content)` in `_learn`, and the stock regex narrowed as in "Conflict" option (b) passes `test_guard.py` 360/360 and `test_orchestrator.py` 53/53.

**Conflict with existing assertions (decision (3), for the user):** read literally, "the `stoc … N` form is dropped and `N în stoc` needs a verb (`e`/`este`)" contradicts existing rows of `test_stock_claims` (unchanged):
- `("Stoc: 7.", [7])` and `("Stocul este de 7.", [7])`: a dropped `stoc … N` form reads neither.
- `("Avem 12 în stoc.", [12])` and `("Sunt 5 pe stoc.", [5])`: the verb sits before N and is not `e`/`este`.
- `("Fierbătorul Philips Seria 5000 e în stoc.", [])`: if `N e în stoc` is a claim, this reads 5000.
Options: (a) the user OKs changing those rows to the literal rule; (b) keep them, and the rule becomes: drop only the bare `stoc N` (keep `stoc: N` and `stoc(ul) e/este (de) N`), and `N (în|pe) stoc` is a claim only right after a verb (`avem`, `are`, `sunt`, `e`, `este`); `Seria 5000 e în stoc` and `Mărimea 42 e în stoc` stay non-claims. The new rows above hold under both. The conductor's "5 sunt în stoc" row is not written until this is settled (`sunt` after N is neither `e`/`este` nor a verb before N).

## Review round 2 (core)
Trigger: the user approved two guard changes on 2026-11-30 ("go with the recommended one for both"; OVERVIEW.md Decisions log "Core review round 2 decisions"). Fast lane: the builder wrote the tests first. Added: **8 test functions, 22 cases** (7 functions / 21 cases in `test_guard.py`, unit; 1 in `test_orchestrator.py`, integration). Existing assertions changed: **0**.

What counts, exactly (as the new tests pin it):
- **Quoted stock phrases, this turn only (1):** `GuardFacts.turn_text` holds this turn's tool results, normalized once when learnt (the same strings as `SessionKnowledge.texts`); the quoted-data skip searches only it. Names and brands still use the whole session text.
- **Adverbs (2):** `mai`/`doar`/`numai`/`încă` (also folded `inca`) may sit between the verb (`avem`, `are`, `sunt`, `e`, `este`) and N, or stand before N with no verb, in the `N (în|pe) stoc` form.

| # | Ticket | Point | File | Test(s) | Red reason before the fix |
|---|---|---|---|---|---|
| S1 | GH-21 | MAJGULL ("set de 2 bucăți") shown in an earlier turn, the Nike hoodie this turn (`stocks={15}`): "Din hanoracul Nike mai avem doar 2 bucăți." is a `stock` violation | `test_guard.py` | `test_stock_phrase_quoted_from_an_earlier_turn_is_a_claim` | `assert [] == ['stock']` (skipped as quoted data from the session) |
| S2 | GH-21 | The same session, Gillette Mach3 (`pack: "8 bucăți"`) read this turn: the quoted phrase passes | `test_guard.py` | `test_stock_phrase_quoted_from_this_turn_still_passes` | **green by design** (guard) |
| S3 | GH-21 | Whole words in this turn's text ("18 bucati" is not "8 bucăți") | `test_guard.py` | `test_stock_phrase_in_this_turn_matches_whole_words` | **green by design** (guard) |
| S4 | GH-21 | `turn_text` is only searched, never folded or split again (spy, as R9) | `test_guard.py` | `test_turn_text_is_not_normalized_again` | **green by design** once the field exists (guard) |
| S5 | GH-21 | Stock claims with adverbs (extraction) | `test_guard.py` | `test_stock_claims_with_adverbs[9]` | each `assert [] == [N]` |
| S6 | GH-21 | Stock claims with adverbs (check) | `test_guard.py` | `test_stock_claims_with_adverbs_are_checked[4]` | each `assert [] == ['stock']` |
| S7 | GH-21 | No new false claim ("Mărimea 42 în stoc.", "Fierbătorul Philips Seria 5000 e în stoc.", "Avem în stoc 3 culori.", "… Seria 5000 e încă în stoc.") | `test_guard.py` | `test_stock_adverbs_add_no_false_claim[4]` | **green by design** (guards) |
| S8 | GH-21 | The orchestrator gives the guard this turn's texts only; the session text keeps every turn's | `test_orchestrator.py` | `test_guard_turn_text_is_this_turns_results_only` | `AttributeError: 'GuardFacts' object has no attribute 'turn_text'` |

Test fixture change (no assertion changed): the `facts()` helper takes `turn_text` (default `""`), and `pack_facts()` passes the product's text as `turn_text` too, since R4/R5 model a product read this turn.

Red evidence (2026-11-30, Docker running, branch at c8202ab plus these tests): with the committed tests alone every `test_guard.py` case fails at `facts()` (`TypeError: GuardFacts.__init__() got an unexpected keyword argument 'turn_text'`). With a throwaway `turn_text` field added to `GuardFacts` and the guard otherwise unchanged (not committed), `test_guard.py` + `test_orchestrator.py` → **15 failed, 420 passed**: exactly S1, S5 (9), S6 (4), S8; every other test passes. After the fix: `test_guard.py` 381 passed, `test_orchestrator.py` 54 passed.

## Not automated
| Acceptance point | Why | Covered by |
|---|---|---|
| Prompt wording quality; the model actually refusing and resisting injection (obedience) | needs the real LLM | evals, GH-27 (MT-003) |
| 46 · first real eval run and its cost | real keys, never CI | MT-003 (GH-27) |

## Open points found while writing the tests (for the conductor)
- **Stock rule vs product names (A9): settled.** The user chose (a) on 2026-11-29 ("alege a"; OVERVIEW.md Decisions log): see "A9 refined" under Changes after a logic change.
- **Fuzzy artifact (A7, for awareness):** a window can reach 0.85 by chance on a neighbouring word: `Heinner e` vs `heinner home` = 0.857, so "… de la Heinner e bun" matches the brand `Heinner Home`. The `Heinner`-inside-`Heinner Home` test uses "Fierbătorul este de la Heinner." to test the rule itself. Evals will show the real rate (Risks in PLAN.md).

## Changes after a logic change
| Date | Test | What changed | Why (trigger) |
|---|---|---|---|
| 2026-11-29 | `test_guard.py::test_stock_phrase_inside_a_product_name_is_not_a_claim[4]`, `::test_stock_claim_outside_the_name_still_checked[4]` (new, 8 cases) | **A9 refined:** a stock-shaped phrase ("N bucată/bucăți/buc.") inside a matched catalog product name is not a stock claim. The four seed names `Set cutii alimente Master Seal Fresh, 3 bucăți`, `Draperii opace MAJGULL, set de 2 bucăți`, `Set pahare înalte Islande, 6 bucăți, 360 ml`, `Umerașe BUMERANG din lemn, set de 8 bucăți`, each known and with no matching stock value (`stocks={11}`), pass with no violation. A claim outside the name in the same reply ("Mai sunt 7 bucăți în stoc.") is still exactly one `stock` violation. Red: `No module named 'app.agent.guard'` (collection). Against the throwaway guard with A9 as first written, all 8 fail on the behaviour (`[Violation(kind='stock', value='3')] == []`, `['stock', 'stock'] == ['stock']`); with the refinement, 337/337 pass. No existing assertion changed. | The user's call on the open point raised by the test author ("alege a") |

## Reproductions for in-delivery fixes
| Date | Defect | Test | Red reason before the fix |
|---|---|---|---|

## Mechanical fixes by the builder
| Date | Test | Fix | Checked by reviewer |
|---|---|---|---|
