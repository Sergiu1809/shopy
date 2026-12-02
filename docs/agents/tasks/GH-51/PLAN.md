# Plan — GH-51 P5a: Speech to text and latency logging

> Written by /plan (planner agent, fast lane); the gate B calls are recorded below by /start.

## Size
M (backend only, ~8 files + 1 migration + 2 test files; no UI).

## Repos · branches
`feat/speech-to-text-GH-51` (draft PR #54)
Tickets covered: GH-51 (Fixes). Parent GH-50 (P5) not closed by this PR.

## Approach
1. **Protocol (C-002 PROPOSAL below).** `audio.utterance` is a JSON header
   `{type, v, turn_id, mime_type, duration_ms}` followed by exactly one binary frame (the
   audio). The connection reads the next frame after the header; a text frame, a timeout
   or a disconnect instead of bytes → `error invalid_message` (turn never starts).
2. **STT provider** (PATTERN-012/019), new `app/voice/stt.py`, modelled on
   `app/indexing/embeddings.py`: `SttProvider` Protocol (`provider`, `model`,
   `transcribe(audio: bytes, mime_type: str) -> str`), `OpenAISttProvider` calling
   `client.audio.transcriptions.create(model=STT_MODEL, file=(name, bytes, mime),
   language="ro")`; SDK errors reduced to class + status (`SttError`). Built in
   `runtime_from_env` only when `OPENAI_API_KEY` and `STT_MODEL` are set; `AssistantRuntime`
   gets `stt: SttProvider | None`.
3. **Metering** (PATTERN-011, D-019): `metered_transcribe(...)` in `app/voice/stt.py` (or
   next to `metered.py`): read `PRICE_OPENAI_STT_EUR_PER_MINUTE` + cap (ConfigError when
   unset), check the global spend, call, then one `usage_ledger` row
   `operation='stt'`, `units` = audio seconds (ceil of `duration_ms/1000`, brief §15 "STT
   seconds"), cost = seconds × price / 60, committed in its own session before the
   transcript is used (also when the transcript is empty). Migration `0011` widens
   `ck_usage_ledger_operation` with `'stt'` (by hand, like 0004; model CHECK updated).
4. **Turn** in `app/api/assistant.py`: `_start_turn` accepts an audio utterance; `_play_turn`
   order: per-user + global caps (`check_utterance_caps`, unchanged, before STT) → STT
   unavailable → `assistant_unavailable` → metered STT → transcript stripped; empty →
   `error empty_transcript` + `agent.turn.done error`, nothing stored → transcript cut to
   500 chars (MAX_UTTERANCE_CHARS) → `transcript.final {turn_id, text}` → stored as `user`
   message with `transcript_audio_ms` → the existing text path (`run_turn`). Audio is never
   stored or logged (D-020). `turn.cancel` during STT works as today (task cancel).
5. **Latency log** (brief §9.1): `logger.info("latency stage=%s ms=%d turn_id=%s")` for
   `stt` (assistant.py), `llm` (each `_call` in orchestrator) and `guard` (`check_reply`) —
   `time.perf_counter()`, no new dependency.

## Files
| Action | Path | What |
|---|---|---|
| add | backend/app/voice/__init__.py, backend/app/voice/stt.py | SttProvider, OpenAISttProvider, SttError, metered call, price var |
| edit | backend/app/schemas/assistant.py | `AudioUtterance` header model, `MAX_AUDIO_BYTES`, `MAX_AUDIO_MS`, mime enum, `transcript_final`, error codes |
| edit | backend/app/api/assistant.py | runtime `stt`, read the binary frame, STT stage, transcript.final, stt latency |
| edit | backend/app/agent/orchestrator.py | llm + guard latency log lines only |
| edit | backend/app/agent/conversation.py | `add_message(..., transcript_audio_ms=None)` |
| edit | backend/app/models/usage.py | CHECK adds `'stt'` |
| add | backend/migrations/versions/0011_stt_usage.py | widen the CHECK (up/down) |
| edit | backend/tests/stubs.py, backend/tests/conftest.py | `StubSttProvider`; guard also patches `app.voice.stt.AsyncOpenAI` |
| add | backend/tests/test_stt.py | provider request shape, error masking, metering |
| add | backend/tests/test_ws_voice.py | socket tests (PATTERN-023 driver; `send_bytes` exists) |
| edit | backend/tests/ws.py | `audio_utterance(...)` helper |
| edit | .env.example | `PRICE_OPENAI_STT_EUR_PER_MINUTE=`; STT_MODEL comment (Q-004) |
| edit | docs/API.md, docs/agents/CONTRACTS.md | `audio.utterance`, `transcript.final`, new error codes (after C-002 approval) |

## Acceptance points → tests (written first, red)
| # | Acceptance point | Test kind | Not automated? why |
|---|---|---|---|
| 1 | header + binary frame → `transcript.final` then the text-turn events, ending `agent.turn.done completed` (event order) | ws integration, stub STT + stub LLM | |
| 2 | STT called with `language="ro"`, model from env, bytes and mime passed | unit, fake OpenAI client | |
| 3 | one `stt` ledger row, units = ceil seconds, cost from price; row written even for empty transcript | DB test | |
| 4 | at the global cap / per-user cap: `limit.reached`, STT never called | ws integration | |
| 5 | missing price / STT_MODEL → `assistant_unavailable`, no call | ws integration | |
| 6 | empty audio (0 bytes), audio > MAX_AUDIO_BYTES, duration_ms out of 1..MAX_AUDIO_MS, bad mime → `invalid_message`, no STT | ws integration | |
| 7 | header then a text frame (no bytes) → `invalid_message` | ws integration | |
| 8 | empty/whitespace transcript → `error empty_transcript`, `agent.turn.done error`, no user message | ws integration | |
| 9 | user message stored with transcript and `transcript_audio_ms`; no audio anywhere | DB test | |
| 10 | latency lines for stt, llm, guard | caplog | |
| 11 | STT provider error → `assistant_unavailable`, error text never quoted | unit + ws | |
| 12 | migration: CHECK accepts `stt`; drift test green | migration test | |
| 13 | real Romanian on iPhone | — | manual, with P5b client (Q-004) |

## Sequencing
One builder. No other part's files touched (web client is P5b).

## Manual test plan
None in this ticket (no client yet). Real-key STT check belongs with P5b/MT entry; Q-004 stays open.

## Design (UI only)
None.

## Risks
- `openai` 3.x transcription signature: verify `audio.transcriptions.create` arg names in the installed SDK before writing the fake client.
- Duration is client-reported: bounded by MAX_AUDIO_MS and MAX_AUDIO_BYTES, so under-reporting is limited (see decision 2).

## Out of scope
Client recording/VAD (P5b), TTS and `agent.audio.chunk` (P5c), conversation `channel='voice'`, end-to-first-audio metric, Q-004 model choice.

## Knowledge used
| Entry | What it says | Why it applies here | Call | Date |
|---|---|---|---|---|
| D-008 | cascade STT → LLM → TTS | STT produces text that runs the text turn | confirm | |
| D-009 | OpenAI STT `language=ro`, model from env | provider + `STT_MODEL` | confirm | |
| D-019 | every paid call in ledger; caps; limit text | caps before STT; `stt` ledger row | confirm | |
| D-020 | transcripts only, never audio | audio not stored/logged; `transcript_audio_ms` | confirm | |
| D-021 | Romanian voice, English errors | error messages English | confirm | |
| C-002 | WS protocol v1 | adds `audio.utterance` shape, `transcript.final`, error codes → PROPOSAL | confirm | |
| PATTERN-004 | nothing before guard | `transcript.final` is the user's own text, sent before the turn (brief §9.1 step 4) | confirm | |
| PATTERN-006 | Pydantic for every message | `AudioUtterance` strict model | confirm | |
| PATTERN-011 | gate before, ledger row after | metered STT | confirm | |
| PATTERN-012 / 019 | provider interface; tests guard real client | `SttProvider`, conftest guard | confirm | |
| PATTERN-014 / 020 | migration by hand for CHECK | 0011 | confirm | |
| PATTERN-023 | WS test driver | test_ws_voice.py | confirm | |
| Q-004 | STT model open | env only, no default in code | open, not blocking | |

### Considered, not applied
- Server-side audio duration probing (needs ffmpeg/mutagen dependency).
- Using OpenAI response `usage` as units (differs per model: tokens vs seconds).

### Assumptions (need gate B)
- A1 limits: `MAX_AUDIO_MS = 30000`, `MAX_AUDIO_BYTES = 1 MiB`, mime ∈ {`audio/mp4`, `audio/webm`}.
- A2 units = ceil(client `duration_ms`/1000) seconds; price `PRICE_OPENAI_STT_EUR_PER_MINUTE`.
- A3 transcript > 500 chars is cut to 500 (not rejected).
- A4 empty transcript: ledger row kept, no user message, new code `empty_transcript`.

## PROPOSAL (C-002 change)
```text
PROPOSAL: change
- Existing: C-002 lists audio.utterance / transcript.final by name only; P3 rejects binary frames.
- Proposed: audio.utterance = JSON {type, v:1, turn_id, mime_type: "audio/mp4"|"audio/webm", duration_ms: 1..30000} then exactly one binary frame (1 B..1 MiB); anything else next → error invalid_message. Server sends transcript.final {turn_id, text} before the turn's other events; order: transcript.final, then the existing text-turn order. New error code empty_transcript (followed by agent.turn.done error). Caps checked before STT (limit.reached, no STT call). v stays 1 (additive).
- Why now: GH-51 implements the voice input.
- Impact: backend/app/schemas/assistant.py, backend/app/api/assistant.py, docs/API.md; consumer web/src/lib/ws/ (P5b, not touched now).
- If approved: C-002 edited in place (additive, v1), Evidence updated.
```

## Gate B
- Decision: approved | adjusted | dropped — YYYY-MM-DD — <notes>

## Gate B
- 2026-12-01: approved by the developer. C-002 change approved; A1–A4 accepted as recommended.
