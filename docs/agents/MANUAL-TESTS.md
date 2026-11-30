# Manual tests — Shopy

<!-- graffino-agentic:team:begin v1 -->
> What only a person on real hardware or in a real environment can prove. Manual
> tests can be postponed, never skipped silently: a postponed test stays visible here.
>
> 1. **The builder adds the entry** with the change: status 🔴 untested, steps a person
>    can follow, where it must run. The ticket's manual-test field goes to Pending.
> 2. **Only the person who ran the test reports the result:** name, date, environment
>    or device, evidence (screenshot, log, photo on the ticket). Agents never mark a
>    test passed, and an automated test is never a manual test.
> 3. **Merging untested is allowed but never silent:** the entry stays in Queue, the
>    ticket cannot close, and the release check lists it.
> 4. **Waiving** is the developer's only, with a written reason.
> 5. **A passed entry is history.** A later change in the same area gets a new MT- ID.
> 6. **Regression runs** before a release use the environments below; one MT- per run.
> 7. Never create a separate ticket for one manual test; it belongs to the change's ticket.
>
> Baseline: everything released before 2026-11-17 counts as tested.
> Statuses: 🔴 untested · ❌ failed · ✅ passed · ⚪ waived.
<!-- graffino-agentic:team:end -->

## Environments
| Name | What (device / OS / account / env) | Who holds it |
|---|---|---|
| iphone | iPhone 17, iOS 27.x, Safari, installed PWA, HTTPS tunnel or deployed URL, Face ID enrolled | the developer |
| desktop | Windows laptop, current Chrome/Edge, text input, no mic required | the developer |

## Queue
| MT | Ticket | What to verify | PR | Merged / released in | Needs (where) | Status | Steps |
|---|---|---|---|---|---|---|---|
| MT-003 | GH-27 | First real eval run: the six §10.7 scenarios pass against the real Anthropic and OpenAI APIs; the run's cost is recorded | GH-27's PR (#30) | — | desktop (Windows, Docker Desktop + WSL2), real `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `PRICE_*` in `.env` | 🔴 untested | 1. `docker compose up --build`; `make seed`; wait until `GET /admin/index-status` shows nothing pending. 2. Export the `.env` values in the shell, with `DATABASE_URL` pointing at `localhost` instead of `db` (the runner runs on the host). 3. `uv run --project backend python evals/run_evals.py`. 4. Note PASS/FAIL per scenario and the EUR the runner prints; check it against `SELECT sum(estimated_cost_eur) FROM usage_ledger WHERE created_at >= '<run start>'`. 5. Fill a row in `evals/RESULTS.md`; attach the output to GH-27. |

## History
| MT | Ticket | What | Result | Tested by · date | Where | Evidence | Notes / waiver reason |
|---|---|---|---|---|---|---|---|
| MT-001 | GH-1 | `docker compose up` on the desktop: every service starts; Vite HMR works through the bind mount | ✅ passed | developer · 2026-11-18 | desktop (Windows, Docker Desktop + WSL2) | reported by the developer at GH-3 gate A | — |
| MT-002 | GH-13 | Real embeddings fill the index; a second full reindex makes no new paid call | ✅ passed | developer · 2026-11-29 | desktop (Windows, Docker Desktop + WSL2), real `OPENAI_API_KEY` | kb_chunks: product 200, reviews 200, policy 5, none without embedding; outbox 405 done, 0 pending, 0 errors; usage_ledger 405 rows, 108411 tokens, 0.00216822 EUR; second `make reindex`: 810 done, usage_ledger unchanged (405, 0.00216822 EUR). Screenshots in the GH-13 session | Deviation: existing seeded db + `make reindex` instead of steps 2–3 (`down -v`, fresh `make seed`); the fresh-seed enqueue is covered by `test_seed_load`. The developer started the first reindex; the agent ran the second and the queries; the developer confirmed the result |
