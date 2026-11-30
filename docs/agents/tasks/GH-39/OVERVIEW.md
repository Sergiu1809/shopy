---
ticket: GH-39
type: task
parent:
covers: []
delivered_in:
title: "Design: checkout screens"
status: in-progress
lane: fast
branch: chore/checkout-design-GH-39
pr: https://github.com/Sergiu1809/shopy/pull/43
design_refs: []
summary: "Design: checkout screens"
created: 2026-11-30 11:30
updated: 2026-11-30 11:30
---

# GH-39 — Design: checkout screens

## Goal
P4 Checkout ticket. Ticket: https://github.com/Sergiu1809/shopy/issues/39

## Context brief 🧾
- **Acceptance criteria (approved, ticket text, created 2026-11-30 with the developer's OK):**
  Goal: Mocks for the P4 screens before they are built. (brief §9.5; docs/design/DESIGN.md)
  
  Acceptance criteria:
  - Mocks in docs/design/mocks/ (phone 390 px and desktop, light and dark), entries in registry.yaml: DS-shopy-onboarding-passkey, DS-shopy-confirm-sheet (exact summary, "Confirm with Face ID", Cancel, ambiguous and screen-fallback states, invalidated, expired, payment failed, 3DS), cart drawer on DS-shopy-assistant, DS-shopy-orders, DS-shopy-order-detail, DS-shopy-settings (add preferences and passkeys; input borders fixed to pass 3:1).
  - Labels, focus, every state drawn, WCAG AA.
  - Confirmed by the developer before GH-40 builds them.
  
  Out of scope: admin screens (P6).
- **Constraints, where the code is, verify with:** filled by the planner.

## Resume here ⏯
Done at gate C 2026-11-30: design confirmed (undo bar on cart remove; Orders and Settings icons kept); registry approved. PR #43 ready; developer merges. GH-40 builds these screens.

## Summary of work so far
- 2026-11-30 — Ticket created with the P4 set (GH-33 to GH-40); started in the fast lane with GH-33, GH-34 and GH-39 in parallel.

## Links
- Ticket: https://github.com/Sergiu1809/shopy/issues/39
- PR: https://github.com/Sergiu1809/shopy/pull/43
