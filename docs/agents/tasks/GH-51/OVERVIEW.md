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
pr:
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
- **Constraints that apply:** filled by planner.
- **Where the code is:** backend/app/api/assistant.py, backend/app/agent/, backend/app/usage/
- **Ownership:** integration owner: conductor · one builder
- **Verify with:** cd backend && uv run ruff check . && uv run mypy . && uv run pytest

## Resume here ⏯
Plan (fast lane) next, then gate B.

## Summary of work so far
- 2026-12-01 — ticket created, branch opened.
