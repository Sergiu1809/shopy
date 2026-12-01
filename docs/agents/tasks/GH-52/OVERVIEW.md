---
ticket: GH-52
type: task
parent: GH-50
covers: [GH-53]
title: "P5b+P5c: spoken replies, Stop, mic on the assistant screen"
status: in-progress
lane: fast
branch: feat/voice-GH-52
pr: "#55"
summary: "Demo-only delivery: TTS streaming + normalizer + turn.cancel (GH-52) and the web mic/VAD/playback (GH-53)"
created: 2026-12-01 13:30
updated: 2026-12-01 13:30
---

# GH-52 — spoken replies and the mic (with GH-53)

## Goal
Full order by voice on the iPhone for the demo (GH-50). Developer: build strictly what the demo needs.

## Context brief 🧾
- **Acceptance criteria (approved):** GH-52 and GH-53 ticket bodies.
- **Tickets covered:** GH-52 (Fixes) · GH-53 (Fixes)
- **Constraints:** D-008, D-009 (Azure TTS), D-010 (speak only guarded text), D-020 (no audio stored/logged), C-002, PATTERN-012 (providers mocked in tests). Q-003: voice `ro-RO-AlinaNeural` via env (`AZURE_TTS_VOICE`).
- **Where:** backend/app/voice/, backend/app/api/assistant.py, backend/app/agent/orchestrator.py; web/src/lib/ws/, web/src/screens/AssistantScreen.tsx.
- **Stacked on:** feat/speech-to-text-GH-51 (PR #54).

## Resume here ⏯
Builder: short plan in PLAN.md, tests first, then code.

## Developer approvals (2026-12-01)
- Ledger op `tts` + migration 0012; 'tts' removed from the refused list in `backend/tests/test_indexing_schema.py`; head pin bumped to 0012 in `backend/tests/test_migrations.py`.
- Azure voice `ro-RO-AlinaNeural` as the default via env (`TTS_VOICE`, the name the brief and C- entries already use).

- 2026-12-01: developer chose LLM_MODEL=claude-sonnet-5-5 over Haiku (D-007 to be superseded in the ledger; .env only).
