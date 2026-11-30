---
ticket: GH-34
type: task
parent:
covers: []
delivered_in:
title: "P4b: Passkeys: WebAuthn registration"
status: in-progress
lane: fast
branch: feat/passkeys-GH-34
pr: https://github.com/Sergiu1809/shopy/pull/42
design_refs: []
summary: "P4b: Passkeys: WebAuthn registration"
created: 2026-11-30 11:30
updated: 2026-11-30 11:30
---

# GH-34 — P4b: Passkeys: WebAuthn registration

## Goal
P4 Checkout ticket. Ticket: https://github.com/Sergiu1809/shopy/issues/34

## Context brief 🧾
- **Acceptance criteria (approved, ticket text, created 2026-11-30 with the developer's OK):**
  Goal: A customer registers a passkey (Face ID or passcode) before the first order. (brief §9.5 Onboarding, §12.5, §16; D-012, D-013)
  
  Acceptance criteria:
  - Migration: webauthn_credentials (user_id, credential_id, public_key, sign_count, transports, created_at, last_used_at) and webauthn_challenges (user_id, purpose, challenge, proposal_id nullable, expires_at, used_at).
  - POST /webauthn/register/options and /webauthn/register/verify (userVerification "required", RP ID and origin from env); GET and DELETE /me/passkeys.
  - Single-use challenges with a short expiry.
  - A library for WebAuthn verification is added (named in the plan).
  - Tests: a reused or expired challenge is rejected; a wrong origin or RP ID is rejected; userVerified false is rejected; test 16 for passkeys.
  
  Out of scope: the confirmation assertion (P4d); the onboarding screen (P4 UI ticket).
  Design: no UI.
- **Constraints, where the code is, verify with:** filled by the planner.

## Resume here ⏯
**Gate C.** Built on top of GH-33 (117b93e red, 251270a, 6124ad3), reviewed once (pass). Developer merges after #41. MT-006 is the developer's.

## Summary of work so far
- 2026-11-30 — Ticket created with the P4 set (GH-33 to GH-40); started in the fast lane with GH-33, GH-34 and GH-39 in parallel.

## Links
- Ticket: https://github.com/Sergiu1809/shopy/issues/34
- PR: https://github.com/Sergiu1809/shopy/pull/42
