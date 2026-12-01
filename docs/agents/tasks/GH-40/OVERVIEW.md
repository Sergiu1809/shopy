---
ticket: GH-40
type: task
parent:
covers: []
delivered_in:
title: "P4g: Checkout screens"
status: in-progress
lane: fast
branch: feat/checkout-screens-GH-40
pr: https://github.com/Sergiu1809/shopy/pull/49
design_refs: [DS-shopy-onboarding-passkey, DS-shopy-settings, DS-shopy-assistant, DS-shopy-confirm-sheet, DS-shopy-orders, DS-shopy-order-detail]
summary: "P4g: Checkout screens"
created: 2026-12-01 09:00
updated: 2026-12-01 09:00
---

# GH-40 — P4g: Checkout screens

## Goal
P4 Checkout ticket. Ticket: https://github.com/Sergiu1809/shopy/issues/36

## Context brief 🧾
- **Acceptance criteria (approved):** ticket text (brief §9.5, §12, §19 P4; design GH-39; D-025); planner completes this brief.
- **Tickets covered:** GH-40 (Fixes)
- **Ownership:** integration owner: conductor · one builder

## Resume here ⏯
Built and integrated (d1bfe69). Review round 1: test-edit finding resolved by user OK. Gate C next; deferred: PR body, MT-009, registry.yaml, API.md line, cart-routes follow-up draft, 6 lint warnings.

## Summary of work so far
- 2026-12-01 — branch, draft PR, planner started.

## Approved test changes
- 2026-12-01: user approved the W1 builder's 10-line edit of `web/src/screens/SettingsScreen.test.tsx` (Edit Home/Office address button queries; `updateAddress` mock returns the edited address). Record in PR Testing done.
