# Plan — GH-22 Design: Sign up and Log in screens (fast lane)

Size: S, design only. Branch `feat/auth-design-GH-22`, PR #31. Fixes GH-22.

## Approach
Two self-contained HTML mocks following GH-8 (`DS-shopy-settings.html` form fields, `DS-shopy-assistant.html` tokens and mockbar; for awareness only): provisional token block copied (Q-008), light/dark via `prefers-color-scheme` + `data-theme`, mockbar toggle, 3 px focus ring, 44 px targets. Phone 390 px default; desktop ≥ 768 px = the same form centred in a ~400 px card (A5). States stacked as labelled sections.
- **Login** (`h1` "Log in"; Email `autocomplete=username`, Password `current-password`; "Log in"; link "New here? Create an account"): empty · filled + focus · 422 field errors ("Invalid email address.") · 401 "Invalid email or password." (form alert, email kept, password cleared) · 429 "Too many requests. Try again later." · loading "Logging in…".
- **Signup** (`h1` "Create your account"; Email `autocomplete=email`, Password `new-password`; "Create account"; link "Already have an account? Log in"): empty · filled + focus · password hint "8–128 characters, at least one uppercase letter and one digit." · 422 ("Invalid email address."; "Password must contain at least one uppercase letter and one digit."; "String should have at least 8 characters") · 409 "This email is already registered." + "Log in instead" · 429 · loading "Creating account…".
- Success → `/app` (Assistant). Signup ↔ login linked. Error texts exactly from `backend/app/api/auth.py`, `schemas/auth.py`, `auth/rate_limit.py`, `errors.py`.
- Registry: two `screen` entries, status `draft` → `approved` after the developer confirms.

## Acceptance points → verification
1. Mocks at 390/1280 px × light/dark: Playwright screenshots in the scratchpad (not committed, Q-009); no horizontal scroll at 390 px.
2. Registry entries parse as YAML.
3. Every input has a `<label for>`; focus ring visible (screenshot).
4. Each exact backend string appears verbatim (grep).
5. WCAG AA: a scratchpad contrast script over every token pair used, both themes; input borders and focus ring ≥ 3:1 (light `--color-border` ≈ 1.5:1 fails: mocks outline inputs with a token that passes).
6. Developer confirmation at gate C.

## Knowledge used
D-021 (English UI), PATTERN-006, PATTERN-009, C-001 (envelope, codes), DESIGN.md guardrails: confirm. Q-008, Q-009: open, worked around as in GH-8. Q-014: awareness.

## Assumptions (gate B)
A1 success → `/app`; A2 no confirm-password, show-password or forgot-password; A3 429 shows server text only (no `Retry-After` minutes); A4 network/5xx copy "Something went wrong. Check your connection and try again."; A5 desktop card ≥ 768 px (mock-only breakpoint); A6 no name field on signup.

## Risks
Light border token fails 3:1 (also in the GH-8 mocks: Observation, not fixed there). The desktop breakpoint becomes the de facto rule. The pydantic length text may change with an upgrade.

## Gate B
Approved — 2026-11-30 — the user: "approve all, go ahead". A1–A6 approved as written; knowledge used confirmed.
