# Open questions — Shopy

<!-- graffino-agentic:begin v1 -->
> Unknowns. Work that depends on an open question is out of scope until it is
> answered. Only the user answers; an agent never answers by guessing. An agent may
> write a `Proposed answer` the evidence supports; the question stays
> `investigating` until the user confirms it.
> Answered entries stay, with the answer and date, and usually become a D- or PATTERN-.
<!-- graffino-agentic:end -->

Q-001 to Q-006 are the brief's OQ-01 to OQ-06 (`shopy_brief.md` §22), in order.

## Index
- Q-001 · Where do the product images come from? · _investigating_
- Q-002 · What is the store-wide delivery estimate?
- Q-003 · Which Azure Romanian neural voice?
- Q-004 · Which OpenAI transcription model, and is its Romanian good enough?
- Q-005 · Does barge-in ship? · _deferred_
- Q-006 · Should any stock change keep invalidating a proposal? · _deferred_
- Q-007 · Where is the GitHub repo? · _answered_
- Q-008 · What are the design tokens? · _answered_
- Q-009 · How do we screenshot the web UI?
- Q-010 · What is the exact canonical JSON for the proposal hash? · _answered_
- Q-011 · Railway or Fly.io?
- Q-012 · Which package and dependency tools? · _answered_
- Q-013 · Does the 1 EUR daily cap fit the monthly budget?
- Q-014 · Will the web app and the API share one site in production?
- Q-015 · Who seeds the demo customers' Stripe test cards, and how? · _answered_
- Q-016 · How should the attribute values the seed schema keeps as text become typed? · _answered_
- Q-017 · When orders or carts reference a variant, does DELETE become archive, or 409? · _answered_
- Q-018 · Who owns the 90-day message purge?
- Q-019 · How does the client get a product image's bytes? · _answered_

---

## Q-001 · Where do the product images come from?
- **Status:** investigating
- **Blocks:** P1 seed images. Brand-owned product photos are excluded (D-023).
- **Who answers:** the developer
- **Proposed answer:** royalty-free stock photos per category, or generated neutral product images (brief OQ-01 lists both).
- **Partial answer (2026-12-01, the developer, GH-53):** demo: original generic illustrations, no brand-owned photos (D-023). Two SVGs under `backend/seed/images/` for two hoodies; the rest of the catalog still has none.

## Q-002 · What is the store-wide delivery estimate?
- **Status:** open
- **Blocks:** the final shipping policy text and the confirmation email; stored in `store_policies` and config, never in prompts. Also `DELIVERY_ESTIMATE` in `backend/app/orders/placing.py` ("2–4 zile lucrătoare", GH-37: the email, the order view and `get_order_status`), provisional until answered.
- **Who answers:** the developer
- **Proposed answer:** placeholder "2 to 4 business days" until answered (brief §8).

## Q-003 · Which Azure Romanian neural voice?
- **Status:** open
- **Blocks:** the default `TTS_VOICE` (P5).
- **Who answers:** the developer, after listening tests
- **Proposed answer:** `ro-RO-AlinaNeural` as the starting default (brief §5).

## Q-004 · Which OpenAI transcription model, and is its Romanian good enough?
- **Status:** open
- **Blocks:** the default `STT_MODEL` (P5).
- **Who answers:** the developer, after tests on real recordings
- **Proposed answer:** start with `gpt-4o-transcribe` (brief §5), verified against current OpenAI docs at P5.

## Q-005 · Does barge-in ship?
- **Status:** deferred
- **Blocks:** P8 only.
- **Who answers:** the developer, after tests on the target iPhone
- **Proposed answer:** ship only if reliable; otherwise keep the Stop button (brief §9.4).

## Q-006 · Should any stock change keep invalidating a proposal?
- **Status:** deferred
- **Blocks:** nothing now; D-014 applies (any change invalidates).
- **Who answers:** the developer, once several users exist

## Q-007 · Where is the GitHub repo?
- **Status:** answered 2026-11-17
- **Blocks:** the ticket URL pattern in `TEAM.md`, issues as tickets, CI runs, the PR flow of the team addon.
- **Who answers:** the developer
- **Answer:** public repo https://github.com/Sergiu1809/shopy, remote `origin`; issue `#n` is ticket `GH-n`.

## Q-008 · What are the design tokens?
- **Status:** answered
- **Blocks:** any UI work (P1 admin, P3 assistant screen).
- **Who answers:** the developer
- **Answer:** 2026-11-30, the developer at GH-23 gate B ("approve all as recommended"): the provisional token block shared by the approved mocks (DS-shopy-assistant, DS-shopy-auth-login, DS-shopy-auth-signup) is adopted unchanged, light and dark; breakpoint phone < 768 px, desktop ≥ 768 px. Tables in `docs/design/DESIGN.md`; token source in code `web/src/styles/tokens.css` (GH-23). Known gap: `--color-border` is below 3:1 and is used for decoration only, never as the only edge of a control.
- **Answer (2026-12-01, GH-56):** the developer's redesign spec of 2026-12-01 (ticket GH-56, confirmed) replaces the provisional block: system font stack; light `#FFFFFF`/`#F5F5F7`, text `#1D1D1F`, hairlines `rgba(0,0,0,.08)`; dark `#000`/`#1C1C1E`, text `#F5F5F7`, hairlines `rgba(255,255,255,.12)`; accent `#007AFF` light / `#0A84FF` dark; radii 16–20 px; pill buttons min 44 px; manual theme in localStorage over `prefers-color-scheme`. Tables in `docs/design/DESIGN.md`.

## Q-009 · How do we screenshot the web UI?
- **Status:** open
- **Blocks:** step 5 of the UI procedure in `docs/design/DESIGN.md`.
- **Who answers:** the developer
- **Proposed answer:** a Playwright script (headless Chromium and WebKit, light and dark, 390 px and 1280 px wide) run against the Vite dev server, saving to `docs/design/screens/`.

## Q-010 · What is the exact canonical JSON for the proposal hash?
- **Status:** answered 2026-11-30 (the developer, GH-35 gate B)
- **Answer (2026-11-30, GH-35):** RFC 8785 (JCS) as proposed, written in the repo without a dependency: sorted keys (UTF-16 code units), no whitespace, integers in minor units, IDs as strings, expiry as RFC 3339 UTC with seconds; the fields and encoding are in C-005. Built in `backend/app/orders/canonical.py`.
- **Blocks:** C-005 and the WebAuthn confirmation (P4).
- **Who answers:** the developer
- **Proposed answer:** RFC 8785 (JSON Canonicalization Scheme): sorted keys, no whitespace, integers in minor units, IDs as strings, expiry as RFC 3339 UTC with seconds.

## Q-011 · Railway or Fly.io?
- **Status:** open
- **Blocks:** P7 deploy (the brief leaves both open).
- **Who answers:** the developer

## Q-012 · Which package and dependency tools?
- **Status:** answered 2026-11-18
- **Blocks:** P0 skeleton (Dockerfiles, CI, commands in AGENTS.md section 2).
- **Who answers:** the developer
- **Answer:** `uv` with `pyproject.toml` for the backend; `npm` for `web/` (GH-1).

## Q-013 · Does the 1 EUR daily cap fit the monthly budget?
- **Status:** open
- **Blocks:** the default `DAILY_COST_CAP_EUR`. 1 EUR × 30 days = 30 EUR, above the 10–20 EUR monthly budget (brief §4 vs §15, D-019).
- **Who answers:** the developer
- **Proposed answer:** keep 1 EUR per day and add a monthly cap (e.g. 20 EUR), or lower the daily cap to about 0.60 EUR.

## Q-014 · Will the web app and the API share one site in production?
- **Status:** open
- **Blocks:** P7 deploy (with Q-011). The refresh cookie is `SameSite=Strict; Path=/auth` (GH-4): if web and api are on different sites it needs `SameSite=None`, and Safari's tracking prevention may block it, breaking refresh. Per-IP auth rate limits (GH-4, in-process) also need the real client IP behind the host's proxy (uvicorn `--proxy-headers`, trusted forwarders), and a single api process.
- **Who answers:** the developer, when choosing the host (Q-011)
- **Proposed answer:** serve the api under the web app's site (same domain via a path prefix or reverse proxy, or a subdomain of it), trust only the platform proxy's forwarded headers, and run one api instance; revisit the cookie path if a prefix is added.

## Q-015 · Who seeds the demo customers' Stripe test cards, and how?
- **Status:** answered 2026-11-30 (the developer, GH-33 gate B: the ticket text is the proposed answer)
- **Answer (2026-11-30, GH-33):** the P4a payments ticket (GH-33) extends the seed: each customer in `users.json` gets a test-mode Stripe Customer and `pm_card_visa` (primary), inserting only what is missing, behind the payments provider interface; skipped with a clear message without an `sk_test_` key. Built in `backend/seed/seed.py` (`load_cards`).
- **Blocks:** P4 checkout demo. Brief §8 gives each seeded customer a saved Stripe test card (`pm_card_visa` style, attached to a test Customer); GH-5 left it out (gate A, 2026-11-25), so seeded customers have `stripe_customer_id` NULL and no `payment_methods` row. No ticket holds this yet.
- **Who answers:** the developer, when the P4 tickets are written
- **Proposed answer:** the P4 payments ticket extends the seed (insert only what is missing, as GH-5) to create a test-mode Stripe Customer and attach a test payment method per demo customer, behind the payments provider interface (PATTERN-012), skipped with a clear message when no Stripe test key is set.

## Q-016 · How should the attribute values the seed schema keeps as text become typed?
- **Status:** answered 2026-11-29 (the developer, GH-20 gate A N16; before that deferred to the P3 `search_products` ticket at GH-14 gate A B2 (c), 2026-11-29, and to P2 at GH-5 gate C, 2026-11-26)
- **Answer (2026-11-29, GH-20 gate A N16):** numeric range filters on attributes are not needed in v1: the brief §10.2 filters are exact-match attributes plus `max_price_minor`. With the partial answer below, attribute values stay as the seed schema has them; no typed conversion in v1.
- **Answer (partial, 2026-11-29, GH-14 gate A B2 (c)):** v1 attribute filters are exact-match only: `{key: value}` compared as JSON (string, int, bool, or list contains the value) against the product's attributes or the qualifying variant's attributes. No typed conversion and no seed or schema change for them. Still open: **numeric range filters** (min/max on numeric attributes), owned by the P3 `search_products` ticket if it needs them.
- **Blocks:** nothing today. Numeric range filters on attributes (none in brief §10.2). Under the approved GH-5 schema some values cannot follow PATTERN-016: `capacities_l` and comb lengths are `list[str]`; variant attributes are text only (`spf` is "SPF 30" at variant level, an int at product level); `dimensions_cm` is free text on 10 home products. Related: the same measure under different unit keys (`battery_hours` / `battery_days`, `charge_time_hours` / `_minutes`, `burn_time_h`).
- **Who answers:** the developer, when the P2 search ticket is planned
- **Proposed answer:** the P2 ticket allows typed variant attributes and numeric lists in `seed/schema.py`, converts these values to whole units (one key per measure), and adds validator checks for them.

## Q-017 · When orders or carts reference a variant, does DELETE become archive, or 409?
- **Status:** answered 2026-11-30 (the developer, GH-35 gate B)
- **Answer (2026-11-30, GH-35):** archive. `product_variants.archived_at`: an admin DELETE of a variant that a proposal references sets it (the row stays for the proposal's history; its cart lines are removed); an archived variant is hidden from search, `get_product`, `GET /products/{id}`, the admin routes, the worker's product chunk and the cart tools. A variant no proposal references is still hard-deleted. A product DELETE when any of its variants is referenced is a 409 `product_referenced`. Foreign keys: `cart_items` CASCADE, `proposal_items` RESTRICT, `order_proposals.payment_method_id` SET NULL. `order_items` (P4d) is not built yet. Built in `backend/app/api/admin.py`.
- **Blocks:** the foreign keys from `cart_items`, `proposal_items` and `order_items` to `product_variants` (P4), and then the admin DELETE routes. Until then GH-6 hard-deletes products and variants (gate A, 2026-11-26): no table references a variant yet, and a product delete cascades to its variants, images and reviews.
- **Who answers:** the developer, when the P4 tickets are written

## Q-018 · Who owns the 90-day message purge?
- **Status:** open
- **Blocks:** D-020's 90-day retention of `messages`. GH-20 (P3a) creates `conversations` and `messages` but no purge (GH-20 gate A N6, 2026-11-29); no ticket holds it yet.
- **Who answers:** the developer, when the P6 tickets are written
- **Proposed answer:** a daily purge in the worker deletes `messages` older than 90 days, under the P6 admin conversations ticket.

## Q-019 · How does the client get a product image's bytes?
- **Status:** answered 2026-12-01
- **Blocks:** showing product images in the app. GH-21 gate A B7 (a), 2026-11-29: `GET /products/{id}/images` and `ui.show_images` return `{product_id, images: [{id, alt_text, position}]}` with no URL; the api has no storage client and images have only a `storage_key`. Tied to Q-001 (the seed has 0 images).
- **Who answers:** the developer, when Q-001 is answered
- **Proposed answer:** presigned GET URLs from MinIO/R2 behind a storage provider interface (PATTERN-012), or an api proxy route `GET /products/{id}/images/{image_id}` that streams the bytes (GH-21 gate A, options B7 (b) and (c)).
- **Answer:** API route: `GET /images/{id}` streams the file from object storage (MinIO locally); the images response shape stays `{id, alt_text, position}`; the client builds the URL from the id (GH-53).
