# GH-40 — Plan (fast lane) · Gate B approved 2026-12-01 (all recommended)

Large, web only, no backend change. One PR (#49) in three steps: Step 0 foundation (one builder on the integration branch), then W1 and W2 in parallel worktrees on disjoint files.

## Approved decisions
- A1 Dependencies: only `@stripe/stripe-js` (Payment Element via `elements().create('payment')` + `confirmSetup({redirect:'if_required'})`, `handleNextAction` for 3DS). No react-stripe-js (mount in a ref via useEffect). No @simplewebauthn/browser: native `PublicKeyCredential.parseCreationOptionsFromJSON` / `parseRequestOptionsFromJSON` and `credential.toJSON()`; missing → the approved "not supported" onboarding state.
- A2 `VITE_STRIPE_PUBLISHABLE_KEY` read in `web/src/lib/config.ts`; docker-compose `web` gets `VITE_STRIPE_PUBLISHABLE_KEY: ${STRIPE_PUBLISHABLE_KEY}` (existing .env var). Missing or `change-me` → Settings card section shows its "unavailable" state. AGENTS.md §2 one line.
- A3 Routes with existing `useRoute`: `/app` (assistant + cart drawer + confirm sheet overlays), `/onboarding`, `/settings`, `/orders`, `/orders/:id`. Signed in + unknown path → `/app`. After sign up → `/onboarding`; after login, `GET /me/passkeys` empty → `/onboarding` once per tab. "Not now" sets a sessionStorage flag → `/app`. Without a passkey, the sheet's Face ID button shows the "blocked at checkout" state linking to `/onboarding`. Assistant top bar gets Cart (with count), Orders, Settings buttons (DS-shopy-assistant-cart).
- A4 Screenshots: Playwright script in the scratchpad (not committed), 390 and 1280 px, light and dark, stubbed network via `page.route`, fake WebSocket via `addInitScript`; attached to the PR. Q-009 stays open.
- A5 Events: add `ui.cart_updated`, `proposal.created`, `proposal.ambiguous`, `proposal.screen_fallback`, `confirmation.required`, `proposal.invalidated`, `proposal.expired`, `order.placed`, `order.payment_failed`, `order.cancelled` to `ServerEvent` and `KNOWN` in `protocol.ts`. Reducer gains `cart` and `proposal` state (proposed, ambiguous+count, screen_fallback, awaiting_biometric, verifying, placing, requires_action, placed, payment_failed, invalidated+changes, expired, cancelled). `order.*` events have no turn_id: handle them before the current-turn check. Cancellation variant: `proposal.created.proposal.kind === "cancellation"` (sent by the backend since GH-38; order proposals have no `kind`). REST outcomes (screen-confirm, options, verify, 409s) are reducer actions too.
- A6 Cart drawer read-only: items, quantities, subtotal, shipping, total; quantity controls, Remove and Undo hidden. Follow-up ticket for cart REST routes (drafted by the conductor).
- A7 Sheet Cancel closes the sheet locally; the proposal expires server-side (5 min). Note text: "Say 'nu' to cancel". Cancel disabled while placing.
- A8 One PR, three steps.

## Approved test change
`web/src/lib/format.test.ts`: "price in lei, ro-RO" → "price in RON": `'249.99 RON'`, `'5.00 RON'`, `'12,345.67 RON'`; "one price, or the lowest with From": `'249.99 RON'` (twice), `'From 199.99 RON'`. Any `lei` price string in `AssistantScreen.test.tsx` changes the same way (list every hit in the handoff). `ratingLabel` keeps its comma. Other existing assertions: none may change; stop and report.

## Shared code (Step 0)
- `format.ts`: `formatPrice` = `Intl.NumberFormat('en-US', {minimumFractionDigits:2, maximumFractionDigits:2})` + `' RON'`.
- `http.ts`: keep `error.changes` from the envelope (`ApiError.changes?`, additive).
- New `lib/api.ts`: authed helpers over `apiFetch` with `session.getAccessToken()` for every route in docs/API.md: preferences, addresses, payment-methods, setup-intent, passkeys, webauthn register options/verify, proposals screen-confirm / webauthn options / verify, me/orders list and detail.
- New `lib/webauthn/index.ts`: `register(options)`, `assert(options)` via navigator.credentials with native JSON parse/toJSON; `NotAllowedError` → cancelled; unsupported detection.
- New `lib/stripe.ts`: lazy `loadStripe(STRIPE_PK)` once; wraps `confirmSetup` and `handleNextAction`; injectable so tests pass a fake.
- `protocol.ts`, `reducer.ts` (A5), `App.tsx` routes (A3), `config.ts`, `package.json`/lockfile, docker-compose, AGENTS.md.
- Every server string (names, summary_text, addresses) rendered as text, never HTML (PATTERN-009). One CSS file per screen, imported by that screen; tokens unchanged.

## W1 — Onboarding and Settings
New `web/src/screens/OnboardingScreen.tsx`, `SettingsScreen.tsx`, their `.css`, tests. Onboarding: every state in DS-shopy-onboarding-passkey. Settings (DS-shopy-settings): addresses CRUD, default, 422 field errors with focus on the first invalid field; cards (setup-intent → Payment Element → confirmSetup → POST setup_intent_id; set primary; delete with confirmation); preferences (PUT); passkeys (list, add via register, delete with last-passkey warning).

## W2 — Cart, sheet, orders
New `CartDrawer.tsx`, `ConfirmSheet.tsx`, `OrdersScreen.tsx`, `OrderDetailScreen.tsx`, their `.css` and tests; edits `AssistantScreen.tsx` and its test (nav buttons, mount drawer and sheet). Sheet flow: PROPOSED/SCREEN_FALLBACK → screen-confirm (skip after `confirmation.required`) → webauthn options → assert → verify; verify response: succeeded → placing, wait `order.placed`; requires_action → `handleNextAction(client_secret)` → wait order event; declined → payment_failed; 409 → invalidated (changes) or expired. Every state in DS-shopy-confirm-sheet incl. cancellation variant. Orders list and detail per mocks (badges, loading, empty, 404, error); no cancel button.

## Conductor at the end
MT-009 (full order on the iPhone: sign up, onboarding Face ID, add 4242 in Settings, order by text, "da", Face ID, placed + email; repeat with 3DS card 4000 0025 0000 3155; orders list/detail; note the cart is per conversation so a reload starts empty); notes on MT-006/MT-007; registry.yaml five screens → implemented with `source:`; docs/API.md line on `VITE_STRIPE_PUBLISHABLE_KEY`; follow-up ticket draft for cart editing routes; screenshots.

## Verify
`cd web && npm ci && npm run lint && npm run typecheck && npx vitest run`; `python3 docs/agents/tools/ledger-lint.py`; `uvx pre-commit run --all-files`; team-checks.

## Knowledge used
D-011..D-017, D-021, D-025; PATTERN-001, 009, 012, 013; C-001..C-005 consumed unchanged; Q-009 (open, workaround); designs DS-shopy-onboarding-passkey, -settings, -assistant(-cart), -confirm-sheet, -orders, -order-detail; brief §9.5, §12, §19 P4.
