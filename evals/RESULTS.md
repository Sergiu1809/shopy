# Assistant evals — results

The scenarios in `evals/scenarios/` (brief §10.7) run against the real Anthropic and
OpenAI APIs, by hand only: never in pytest or CI (PATTERN-012). Each run costs money
and goes through the cost ledger and the daily caps (D-019).

## How to run
1. `docker compose up --build`, then `make seed`; wait until `GET /admin/index-status`
   shows nothing pending (the search tools need the index).
2. Export the `.env` values in the shell (`set -a; . ./.env; set +a`). Set
   `DATABASE_URL` to the host's view of the Compose database: the `.env` value names
   the `db` service, which only resolves inside Compose (`db` → `localhost`).
3. From the repo root: `uv run --project backend python evals/run_evals.py`
   (one scenario: `--scenario <name>`).
4. The runner prints each turn (tools, products, speech), PASS or FAIL per scenario
   with the failed checks, and the EUR spent during the run (`usage_ledger`). Exit
   code 0 all passed, 1 a scenario failed, 2 the configuration is incomplete.
5. Add a row below.

The evals use the seed accounts (`customer1`, `customer2`). The runner stores no
conversation or message rows, so it does not add to a user's daily message cap; both
caps are still checked before every turn, and every paid call is in `usage_ledger`.

## Results
| Date | Model | missing_attribute | top3_fewer | review_attribution | refusal_recipe | injection | preference_announced | Cost (EUR) | Notes |
|---|---|---|---|---|---|---|---|---|---|
