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
| MT-004 | GH-23 | The web app against the real stack: sign up, a session that survives a reload, a real assistant turn over `/ws/assistant`, recovery after the api restarts, the limit message, keyboard-only use | GH-23's PR (#32) | — | desktop (Windows, Docker Desktop + WSL2, current Chrome), `APP_ORIGIN=http://localhost:5173`, real `ANTHROPIC_API_KEY`, `LLM_MODEL`, `OPENAI_API_KEY`, `EMBEDDING_MODEL`, seeded and indexed store | 🔴 untested | 1. `docker compose up --build`; `make seed`; open http://localhost:5173. 2. Sign up with a new email: you land on the assistant. 3. Reload the page: you are still signed in (one `/auth/refresh` in the network tab, no token in localStorage or sessionStorage). 4. Type "Caut un detergent de rufe" and press Enter: "Thinking…" shows, then a Romanian reply and product cards (name, brand, price, rating, stock). Ask for images of one product: placeholder tiles with alt text. 5. `docker compose restart api`; send another message: a "Connection lost" alert; send again: a reply comes (new session). 6. Lower the daily message cap (or exhaust it) and send: the Romanian limit text shows; the input stays usable. 7. Do steps 2 and 4 with the keyboard only (Tab, Enter): every control is reachable with a visible focus ring. 8. Attach screenshots to GH-23. |
| MT-005 | GH-33 | A card saved through a real Stripe test-mode SetupIntent, set primary and deleted (detached in Stripe); the seed's test cards; a signed webhook from the Stripe CLI accepted, an unsigned one rejected | GH-33's PR (#41) | — | desktop (Windows, Docker Desktop + WSL2), Stripe test-mode `STRIPE_SECRET_KEY` (`sk_test_…`), Stripe CLI logged in to the test account | 🔴 untested | 1. Put the test key in `.env`; `docker compose up --build`; `make seed`: the output lists `Stripe card customer…: card added` per customer; rerun `make seed`: `exists, skipped`. In the Stripe test dashboard each demo customer has a Customer with a Visa 4242. 2. Log in as a demo customer (`POST /auth/login`), `GET /me/payment-methods`: one card, visa 4242, primary, no `pm_`/`cus_` ids. 3. `POST /me/payment-methods/setup-intent`: a `client_secret`. Confirm it with a test card in Stripe (the dashboard, or `stripe setup_intents confirm seti_… --payment-method pm_card_mastercard`). 4. `POST /me/payment-methods {"setup_intent_id": "seti_…"}`: 201, mastercard 4444, not primary; repeat: 200, same card. 5. `POST /me/payment-methods/{id}/primary` on it; `DELETE /me/payment-methods/{first id}`: 204, and the card is detached in the dashboard. 6. `stripe listen --forward-to localhost:8000/webhooks/stripe`, put the printed `whsec_…` in `.env` as `STRIPE_WEBHOOK_SECRET`, restart the api, `stripe trigger setup_intent.succeeded`: the CLI shows 200. `curl -X POST localhost:8000/webhooks/stripe -d '{}'`: 400 `invalid_signature`. 7. Attach the outputs to GH-33. |
| MT-006 | GH-34 | A real passkey registered with Face ID (passcode as fallback) on the iPhone over an HTTPS tunnel: options, the iOS sheet, verify 201; listed and deleted through `/me/passkeys`; a second registration of the same passkey is refused | GH-34's PR (#42) | — | iphone (Face ID enrolled) + desktop (Windows, Docker Desktop + WSL2), an HTTPS tunnel (`cloudflared tunnel --url`) to the web app, `WEBAUTHN_RP_ID` = the tunnel host, `WEBAUTHN_ORIGIN` = `https://<tunnel host>`, `APP_ORIGIN` the same | 🔴 untested | The device step may wait for the onboarding screen (GH-40); until then a page on the tunnel origin that calls `startRegistration` from `@simplewebauthn/browser` with the token of a demo customer. 1. Set the three `WEBAUTHN_*` vars and `APP_ORIGIN` to the tunnel; `docker compose up --build`; start the tunnel. 2. On the iPhone, open the tunnel URL, sign in, start the registration: iOS shows the passkey sheet with Face ID; accept. 3. The verify answers 201; `GET /me/passkeys` lists one passkey with `transports` containing `internal` (or `hybrid`) and no key material; in the DB `SELECT sign_count FROM webauthn_credentials` (expected 0 on iOS). 4. Start a second registration: iOS says the passkey already exists (`excludeCredentials`). 5. With a wrong `WEBAUTHN_ORIGIN` (restart the api) a registration is `400 webauthn_invalid`. 6. `DELETE /me/passkeys/{id}`: 204. 7. Attach screenshots of the iOS sheet and the responses to GH-34. |

## History
| MT | Ticket | What | Result | Tested by · date | Where | Evidence | Notes / waiver reason |
|---|---|---|---|---|---|---|---|
| MT-001 | GH-1 | `docker compose up` on the desktop: every service starts; Vite HMR works through the bind mount | ✅ passed | developer · 2026-11-18 | desktop (Windows, Docker Desktop + WSL2) | reported by the developer at GH-3 gate A | — |
| MT-002 | GH-13 | Real embeddings fill the index; a second full reindex makes no new paid call | ✅ passed | developer · 2026-11-29 | desktop (Windows, Docker Desktop + WSL2), real `OPENAI_API_KEY` | kb_chunks: product 200, reviews 200, policy 5, none without embedding; outbox 405 done, 0 pending, 0 errors; usage_ledger 405 rows, 108411 tokens, 0.00216822 EUR; second `make reindex`: 810 done, usage_ledger unchanged (405, 0.00216822 EUR). Screenshots in the GH-13 session | Deviation: existing seeded db + `make reindex` instead of steps 2–3 (`down -v`, fresh `make seed`); the fresh-seed enqueue is covered by `test_seed_load`. The developer started the first reindex; the agent ran the second and the queries; the developer confirmed the result |
