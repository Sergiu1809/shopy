# Plan — GH-34 P4b: Passkeys: WebAuthn registration (fast lane)

Size M. Branch `feat/passkeys-GH-34`, PR #42. One builder. No blocking question; no PROPOSAL.

## Approach
- Library `webauthn` (py_webauthn, Duo Labs) `>=3.0,<4` (named in the brief §4 and the WebAuthn External entry); the builder checks the 3.x API first.
- `backend/app/auth/webauthn.py` (manual-test path): RP ID, name and origin from env (lifespan check); registration options: attestation none, residentKey preferred, userVerification required, platform attachment, excludeCredentials, ES256/RS256, 5 min timeout; verification with `require_user_verification=True`; library errors → 400 `webauthn_invalid`, no echo.
- `webauthn_challenges`: 32 random bytes, 5 min expiry, single use consumed atomically (UPDATE … RETURNING), consumed even on a failed verify; purpose CHECK (`register`, `confirm_proposal`); `proposal_id` nullable, FK added by GH-36.
- `webauthn_credentials`: credential_id unique, public_key, sign_count, transports, created_at, last_used_at; duplicate → 409 `credential_exists`.
- Routes: `POST /webauthn/register/options`, `POST /webauthn/register/verify` (201), rate-limited per IP (30 / 15 min); `GET /me/passkeys` (no key material), `DELETE /me/passkeys/{id}` (404 for others').
- docs/API.md examples; C-001 and WebAuthn External Evidence; MT- entry (real Face ID registration over an HTTPS tunnel, device step may wait for GH-40).

## Tests
`tests/webauthn_soft.py` software authenticator (P-256, CBOR, fmt none) to forge each failure. `test_webauthn_register.py`: options shape, exclude existing, stores credential, reused / expired / other user's challenge, wrong origin, wrong RP ID, UV off, duplicate 409, auth required, malformed 422. `test_passkeys_api.py`: list without key material, delete own, others' 404 (test 16), auth required. Migration drift and table lists.

## Assumptions
A1 table names from the ticket (`webauthn_credentials`), brief §8 fixed; A2 purpose `register`/`confirm_proposal`; A3 5 min challenge expiry; A4 deleting the last passkey allowed (the order check is GH-36/37); A5 platform authenticators only; A6 404 for another user's passkey.

## Risks
py_webauthn 3.x API unverified; RP ID/origin on the phone tunnel (MT); iOS sign count always 0 (GH-36); in-memory rate limit (Q-014). Shares files with GH-33 (models, me.py, main.py, pyproject/uv.lock, conftest, migration lists, API.md, C-001) and the next migration number.

## Knowledge used
D-012, D-013, C-001, C-005 (awareness), WebAuthn External, PATTERN-006/007/008/013, PATTERN-014/015 (candidates, followed), brief §8, §12.5, §14, §17 test 16, §18.

## Gate B
Approved — 2026-11-30 — the user: "RON, not lei, it should be RON everywhere on the interface, now go on and build". Plan, assumptions and knowledge used approved as recommended; currency on the interface = RON (D-025).
