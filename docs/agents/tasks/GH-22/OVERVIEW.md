---
ticket: GH-22
type: task
parent:
covers: []
delivered_in:
title: "Design: Sign up and Log in screens"
status: in-progress
lane: fast
branch: feat/auth-design-GH-22
pr: https://github.com/Sergiu1809/shopy/pull/31
design_refs: [DS-shopy-auth-signup, DS-shopy-auth-login]
summary: "mocks for the web Sign up and Log in screens (phone and desktop, light and dark), confirmed before GH-23 builds them"
created: 2026-11-30 10:20
updated: 2026-11-30 10:20
---

# GH-22 — Design: Sign up and Log in screens

## Goal
Mocks for the web Sign up and Log in screens, so a customer can reach the assistant
(brief §9.5, §9.7; `docs/design/DESIGN.md`). GH-23 (P3c) is blocked by this design.
Ticket: https://github.com/Sergiu1809/shopy/issues/22

## Context brief 🧾
- **Acceptance criteria (approved, ticket text):**
  - [ ] DS-shopy-auth-signup and DS-shopy-auth-login mocks in `docs/design/mocks/` (phone 390 px and desktop, light and dark), entries in `docs/design/registry.yaml`.
  - [ ] Labels on every input, visible focus, error states (wrong password, rate limited, 422 messages), WCAG AA contrast.
  - [ ] Confirmed by the developer before P3c builds them.
- **Out of scope:** passkey onboarding (P4).
- **Tickets covered:** GH-22 (Fixes)
- **Constraints that apply:** filled by the planner.
- **Where the code is:** `docs/design/` (planner).
- **Ownership:** integration owner: conductor · one builder.
- **Verify with:** planner.

## Resume here ⏯
**Gate C:** mocks built (e9e118b, 1a6fff3), reviewed once (pass). The developer opens both mocks and confirms; then registry status draft → approved, PR ready, and GH-23 (P3c) can start.

## Summary of work so far
- 2026-11-30 — Started in the fast lane; branch and draft PR opened.
- 2026-11-30 — Gate B approved (A1–A6); both mocks and registry entries built; one review round: pass; at gate C (design confirmation).

## Links
- Ticket: https://github.com/Sergiu1809/shopy/issues/22
- PR: https://github.com/Sergiu1809/shopy/pull/31
