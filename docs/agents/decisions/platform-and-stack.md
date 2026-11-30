# Decisions — platform and stack

## D-001 · Client is a PWA, not a native iOS app
- **Status:** approved
- **Date:** 2026-11-17
- **Rule:** Build the client as a React PWA (Safari, Add to Home Screen) that also works in desktop browsers; no native iOS code.
- **Why:** No Mac is available. A PWA allows Windows development, a live HTTPS demo and keyboard accessibility; Face ID works through WebAuthn. Trade-off: activation may need one tap and mic prompts may repeat.
- **Rejected:** Native iOS app (needs a Mac).
- **Evidence:** shopy_brief.md §2, §4, §20
- **Source:** user (project brief §20) · confidence high
- **Confirmed:** 2026-11-18

## D-002 · Activation via in-app button and Action Button Shortcut
- **Status:** approved
- **Date:** 2026-11-17
- **Rule:** The assistant starts from the in-app mic button or from an iOS Shortcut opening `/app?listen=1` on the Action Button. With `?listen=1` the app opens on the assistant screen with one large "Tap to talk" button until audio is unlocked.
- **Why:** The side button is reserved for Siri; iOS needs a user gesture before audio capture or playback.
- **Rejected:** Side button activation (not available to third-party apps).
- **Evidence:** shopy_brief.md §4, §9.6, §20
- **Source:** user (project brief §20) · confidence high

## D-003 · Backend is Python + FastAPI
- **Status:** approved
- **Date:** 2026-11-17
- **Rule:** The backend is Python 3.12 with FastAPI, Pydantic v2, async SQLAlchemy 2 and Alembic.
- **Why:** inferred — the developer's chosen stack (brief §5); OpenAPI is generated automatically.
- **Rejected:** none stated
- **Evidence:** shopy_brief.md §5, §20
- **Source:** user (project brief §20) · confidence high
- **Confirmed:** 2026-11-18

## D-004 · Single Postgres database with pgvector
- **Status:** approved
- **Date:** 2026-11-17
- **Rule:** One PostgreSQL 16 database (pgvector + unaccent) holds catalog, embeddings, orders and the job queue. No Redis, broker or separate vector store.
- **Why:** inferred — one store keeps transactions (outbox, revalidation) atomic and the deployment small.
- **Rejected:** Redis or a message broker for the queue (brief §5).
- **Evidence:** shopy_brief.md §5, §20
- **Source:** user (project brief §20) · confidence high
- **Confirmed:** 2026-11-18

## D-007 · LLM is Claude Haiku 5.5 with tool use and streaming
- **Status:** approved
- **Date:** 2026-11-17
- **Rule:** The agent uses `claude-haiku-5-5` (name from `LLM_MODEL`) with tool use and streaming. Escalate to Sonnet only when evals show Haiku fails.
- **Why:** Cost (budget in §4) and latency (target under 2 s to first audio).
- **Rejected:** A larger model by default.
- **Evidence:** shopy_brief.md §5, §10.1, §20
- **Source:** user (project brief §20) · confidence high
- **Confirmed:** 2026-11-18

## D-009 · Speech and embedding providers
- **Status:** approved
- **Date:** 2026-11-17
- **Rule:** STT is the OpenAI transcription API with `language=ro`; TTS is an Azure AI Speech Romanian neural voice; embeddings are OpenAI `text-embedding-3-small`. Model and voice names come from env.
- **Why:** inferred — Romanian quality and cost (brief §5).
- **Rejected:** none stated
- **Evidence:** shopy_brief.md §5, §20
- **Source:** user (project brief §20) · confidence high
- **Confirmed:** 2026-11-18

## D-021 · Language split: Romanian voice, English everything else
- **Status:** approved
- **Date:** 2026-11-17
- **Rule:** Voice input, TTS output and the assistant's spoken and written replies are Romanian. Emails to customers (the order confirmation, GH-37) are Romanian too, with amounts in lei. UI labels, admin panel, code, comments, docs and commit messages are English.
- **Why:** The users speak Romanian; the codebase stays readable in English.
- **Rejected:** none stated
- **Evidence:** shopy_brief.md §1, §20; customer emails: the developer at GH-37 gate B (2026-12-01), `backend/app/agent/texts.py` (`ORDER_EMAIL_*`)
- **Source:** user (project brief §20; customer emails: the developer, GH-37 gate B) · confidence high
- **Confirmed:** 2026-12-01

## D-024 · Primary keys are bigint identity
- **Status:** approved
- **Date:** 2026-11-18
- **Rule:** Every table's `id` is `bigint GENERATED ALWAYS AS IDENTITY`; tables keyed by another row (e.g. `user_preferences.user_id`) reuse that key. No UUIDs. IDs are never a security boundary: every route checks ownership (PATTERN-007, brief test 16).
- **Why:** Short integer IDs are reliable and cheap for the LLM to copy (agent tools take IDs, PATTERN-002, C-003), readable in API paths and logs, and keep seeding deterministic.
- **Rejected:** UUIDs everywhere (long for the LLM and logs); mixed UUID/bigint (two conventions).
- **Evidence:** user decision at GH-3 gate A, 2026-11-18
- **Source:** user · confidence high
- **Confirmed:** 2026-11-18

## D-025 · Money on the interface is shown in RON
- **Status:** approved
- **Date:** 2026-11-30
- **Rule:** Every amount in the UI (customer app and admin) is written as `279.97 RON`: English number format, two decimals, the code `RON` after the amount, never "lei". Formatting happens only in the UI formatter, from integer minor units (PATTERN-001). The assistant's Romanian replies and spoken text keep Romanian usage ("lei"), per D-021.
- **Why:** the developer's call at GH-39 gate B ("RON, not lei, it should be RON everywhere on the interface").
- **Rejected:** "279,97 lei" in the UI (the GH-23 format, changed by GH-40).
- **Evidence:** docs/agents/tasks/GH-39/PLAN.md (gate B); `web/src/lib/format.ts` (to change in GH-40)
- **Source:** user · confidence high
- **Confirmed:** 2026-11-30
