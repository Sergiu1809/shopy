---
ticket: GH-23
type: task
parent:
covers: []
delivered_in:
title: "P3c: Assistant screen with text input, plus sign up and log in"
status: in-progress
lane: fast
branch: feat/assistant-screen-GH-23
pr: https://github.com/Sergiu1809/shopy/pull/32
design_refs: [DS-shopy-assistant, DS-shopy-auth-login, DS-shopy-auth-signup]
summary: "web: sign up, log in, assistant screen with text input over /ws/assistant"
created: 2026-11-30 10:45
updated: 2026-11-30 10:45
---

# GH-23 — P3c: Assistant screen with text input, plus sign up and log in

## Goal
A customer signs in on the web app and shops by typing to the assistant (brief §9.2, §9.5, §9.7, §19 P3). Closes P3.
Ticket: https://github.com/Sergiu1809/shopy/issues/23

## Context brief 🧾
- **Acceptance criteria (approved, ticket text):**
  - [ ] Sign up and Log in screens from the confirmed design (GH-22); tokens stored and refreshed through the existing /auth routes.
  - [ ] Assistant screen from DS-shopy-assistant (GH-8): text input, status (Thinking), live transcript, streamed replies, product cards for ui.show_products (name, brand, price, rating, stock), image view for ui.show_images, limit message on limit.reached with text input still visible.
  - [ ] Replies announced through aria-live="polite"; keyboard navigation; review text rendered as plain text (test 19, PATTERN-009).
  - [ ] vitest for the client logic; screenshots light and dark compared with DESIGN.md.
- **Out of scope:** microphone and voice (P5), cart drawer and checkout (P4).
- **Tickets covered:** GH-23 (Fixes)
- **Constraints, where the code is, verify with:** filled by the planner.

## Resume here ⏯
Gate B approved 2026-11-30 (B1 yes, B2 (b), B3, B4, A1–A9). Builder building on the branch (tests first); then one review round, then gate C.

## Summary of work so far
- 2026-11-30 — Started in the fast lane; branch and draft PR opened. GH-22 registry entries set to approved (design confirmed).

## Links
- Ticket: https://github.com/Sergiu1809/shopy/issues/23
- PR: https://github.com/Sergiu1809/shopy/pull/32
