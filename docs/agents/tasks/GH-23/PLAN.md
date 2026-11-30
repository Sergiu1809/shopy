# Plan — GH-23 P3c: Assistant screen with text input, plus sign up and log in (fast lane)

Size: M–L, ~15 new web files, no backend change, no new dependency. Branch `feat/assistant-screen-GH-23`, PR #32. Fixes GH-23. One builder.

## Gate B questions (planner: blocking unless answered)
- B1 Tokens (Q-008 blocks the P3 screen): adopt the provisional token block of the three approved mocks unchanged; DESIGN.md tables filled; source `web/src/styles/tokens.css`; Q-008 answered. PROPOSAL: change DESIGN.md "No tokens yet … UI work is blocked" → the tables; breakpoint phone < 768 px, desktop ≥ 768 px.
- B2 Assistant states the mock does not draw (text input, Thinking, image view, limit, error, empty; hero copy without mic): (a) add them to the mock first and confirm, or (b) builder composes them from existing mock components, screenshots are the check. Mic, settings, cart and Add to cart hidden. Hero copy e.g. "Type in Romanian."
- B3 Images without bytes (Q-019, Q-001): placeholder tiles with `alt_text` (or "Product image") per product, no fetch.
- B4 `web/src/App.test.tsx` asserts heading "Shopy": replace with "renders the log-in screen when there is no session" (heading "Log in", "Shopy" wordmark).

## Approach (summary)
- Config: `VITE_API_URL` ?? `http://localhost:8000`, WS URL derived; no Vite proxy. Local: :5173 → :8000 same-site, `APP_ORIGIN` passes CORS and the WS Origin check.
- HTTP: `apiFetch` parses the C-001 envelope into `ApiError`; network failure → code `network`.
- Auth: access token in memory only; register/login/refresh with `credentials: 'include'`; refresh single-flight; refresh when < 60 s left; restore with one refresh on load; refresh 401 → `/login`. No logout UI.
- Routing without a dependency: `/login`, `/signup`, `/app`; `/` by auth state.
- Auth screens from the GH-22 mocks (422 fields + focus, 401, 409, 429, network, loading).
- WS client (manual-test path → MT-004): lazy connect on first send; `session.start` then `text.utterance` (v 1, UUID turn_id, 1–500 chars); close → next send opens a new session; 4401 → refresh once; unknown `v`/type ignored; no cancel (P5).
- Pure reducer: idle/thinking, transcript, results (replaced per `ui.show_products`), image groups (cleared next utterance), limit bubble, fixed English alerts per error code; stale turn ids ignored.
- Format: price `ro-RO` "249,99 lei", lowest variant with "From"; rating as sent ("★ 4,30"), "No reviews yet"; "In stock"/"Out of stock" text + colour.
- Screen: transcript (`lang="ro"`), results cards (no add button), image view, bottom bar with status, labelled input (maxLength 500), Send; input stays after limit; one `aria-live="polite"` region for replies; React text nodes only (`react/no-danger`).
- Styles: `tokens.css`, `app.css`; light/dark by `prefers-color-scheme`.

## Tests (vitest, red first)
`format`, `http`, `session`, `assistantClient` (fake WebSocket injected), `reducer`, `auth.test.tsx`, `AssistantScreen.test.tsx` (incl. test 19 XSS string renders as text), `App.test.tsx` (B4). Screenshots: scratchpad Playwright + system Chrome with `page.route`/`page.routeWebSocket` fakes, 390/1280 × light/dark (Q-009). MT-004: real stack in Chrome (signup, reload keeps session, a real turn, api down/up, limit, keyboard only).

## Assumptions
A1 paths; A2 memory token + restore by refresh; A3 lazy connect, no reconnect loop; A4 `VITE_API_URL`; A5 price/rating/stock display; A6 images cleared per utterance, results persist; A7 fixed English alerts; A8 CSP deferred to P7; A9 screenshots in the scratchpad.

## Risks
Two tabs refreshing at once trigger reuse detection (signs out everywhere); desktop Safari and `Secure` cookies on http://localhost; reconnect loses context (D-018); no Stop until P5; fake WebSocket drift (MT-004).

## Knowledge used
C-001, C-002, PATTERN-001, PATTERN-009, D-010, D-018, D-021, DESIGN.md guardrails, the three approved mocks: confirm. Q-008: answer needed (B1). Q-009, Q-019: worked around. Q-014: awareness.

## Gate B
Approved — 2026-11-30 — the user: "approve all as recommended, go ahead". B1 yes (PROPOSAL applied: Q-008 answered; DESIGN.md tables filled by the builder), B2 (b), B3 placeholders, B4 replace the App.test assertion as recommended; A1–A9 approved; knowledge used confirmed.
