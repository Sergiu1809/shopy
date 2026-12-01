# GH-52 (+GH-53) — plan (fast lane, demo-only)

## Approach
- Client asks for audio per utterance: optional `speak: bool` (default false) on
  `text.utterance` and `audio.utterance` (additive to C-002).
- After the guard (`Speech` event): store + `agent.text.delta` as today, then when
  `speak` and a TTS provider exists: split into sentences, normalize (prices in lei,
  units, numbers → Romanian words), Azure TTS REST (mp3) per sentence, one
  `agent.audio.chunk {turn_id, seq, mime_type, audio(base64)}` per sentence in order.
  Metered: cap checked before, one `tts` ledger row per sentence (units = characters,
  `PRICE_AZURE_TTS_EUR_PER_1M_CHARS`). Migration 0012 adds `tts` to the CHECK.
- No Azure key/region → no provider → text only. A TTS failure is logged; text stays.
- TTS runs inside the turn task, so the existing `turn.cancel` aborts LLM and TTS.
- Log `latency stage=first_audio ms=…` from turn start.
- Web: mic button records (MediaRecorder, audio/mp4 or audio/webm), tap-to-stop plus
  simple RMS silence end (1.2 s); sends header + binary; status Listening / Thinking /
  Speaking; Web Audio queue plays chunks in order; Stop sends `turn.cancel` and
  flushes; TTS toggle (sent as `speak`); text input stays.

## Files
backend/app/voice/tts.py, app/schemas/assistant.py, app/api/assistant.py,
app/models/usage.py, migrations/versions/0012_tts_usage.py, tests (test_tts.py,
test_ws_voice.py, stubs.py, ws.py, test_indexing_schema.py, test_migrations.py);
web/src/lib/ws/*, web/src/lib/voice/*, web/src/screens/AssistantScreen.tsx;
docs/API.md, docs/agents/CONTRACTS.md (C-002), MANUAL-TESTS.md (MT-010), .env.example.

## Acceptance points
1. Normalizer cases (prices, units, numbers) and sentence order.
2. Voice/text turn with `speak` → deltas then audio chunks in sentence order; `tts` rows.
3. No TTS provider or `speak` false → text only, no error.
4. `turn.cancel` during TTS → `agent.turn.done cancelled`, no more chunks.
5. Web: recorder mime choice, audio queue order and flush (vitest); MT-010 on iPhone.

Approved by the developer (2026-12-01): op `tts` + migration; 'tts' removed from the
refused list in test_indexing_schema.py; head pin bumped in test_migrations.py.
