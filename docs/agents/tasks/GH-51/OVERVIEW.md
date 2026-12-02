---
ticket: GH-51
type: task
parent: GH-50
covers: []
delivered_in:
title: "P5a: Speech to text and latency logging"
status: in-progress
lane: fast
branch: feat/speech-to-text-GH-51
pr: "#54"
design_refs: []
summary: "audio.utterance over WebSocket → OpenAI STT (ro) → transcript.final → agent turn; per-stage latency logs"
created: 2026-12-01 12:30
updated: 2026-12-01 12:30
---

# GH-51 — P5a: Speech to text and latency logging

## Goal
A spoken utterance becomes a transcript that runs the existing agent turn (brief §9.1 steps 3–5). Ticket: GH-51, parent GH-50.

## Context brief 🧾
- **Acceptance criteria (approved):** see GH-51.
- **Tickets covered:** GH-51 (Fixes)
- **Constraints that apply:** D-008, D-009 (`language=ro`, model from env; Q-004 open), D-019 (caps before STT, `stt` ledger row), D-020 (no audio stored or logged), C-002 change (PROPOSAL in PLAN.md), PATTERN-006/011/012/019/023; backend only, web client is P5b.
- **Where the code is:** backend/app/api/assistant.py, backend/app/schemas/assistant.py, new backend/app/voice/stt.py, backend/app/agent/orchestrator.py (latency logs), backend/app/agent/conversation.py, backend/app/models/usage.py + migration 0011, tests/test_stt.py, tests/test_ws_voice.py
- **Ownership:** integration owner: conductor · one builder
- **Verify with:** cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pytest tests/test_stt.py tests/test_ws_voice.py tests/test_migrations.py && uv run pytest; python3 docs/agents/tools/ledger-lint.py

## Resume here ⏯
Plan written (PLAN.md); gate B next: C-002 PROPOSAL and assumptions A1–A4.

## Summary of work so far
- 2026-12-01 — gate B approved (C-002 change, A1–A4). Test edits approved by the user: test_indexing_schema.py drops "stt" from the refused list; test_conversation_schema.py pins the old CHECK at revision 0004, the new head CHECK is pinned in a new test. Also accepted: at a cap, a voice turn stores no user row.
- 2026-12-01 — ticket created, branch opened.
