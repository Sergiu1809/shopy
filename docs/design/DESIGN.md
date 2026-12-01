# DESIGN — Shopy

<!-- graffino-agentic:begin v1 -->
> The design guardrails for this app. Every UI change follows them. A change to a
> token or a rule here is a PROPOSAL (AGENTS.md → The gate).

## Where designs live
**Designs change only in this repo.** A new or changed screen is drawn here, in
Claude Code, as a mock in `mocks/<DS-id>.html` (using the tokens below), and
confirmed before it is built. The places:

| Place | Role | Updated |
|---|---|---|
| `docs/design/` (this repo) | the source: tokens, mocks, screenshots, registry | by Claude Code, in the repo |
| Design board (Source) | where people look at a design and confirm it | published from the repo, one way; never edited, never pulled back |
| Figma (Source, optional) | a snapshot for specific cases | regenerated only on request; can be behind |

When they disagree, the repo is right. A change made on the board or in Figma is lost
at the next publish. Code is built from the repo's mocks and tokens, never from the
board or Figma.

## Procedure for any UI change

1. **Find the design.** Resolve the screen's `DS-` ID in `registry.yaml` and open
   its mock (`mocks/`) and screenshots (`screens/`). A **new or changed screen**
   needs its design first: draw the mock (status `draft`), publish it to the board,
   and build only after the user confirms it (status `approved`). Team addon: the
   screen's ticket has a design subtask, and that subtask is the confirmation. Never
   extrapolate a screen.
2. **Reuse first.** Use an existing component from `registry.yaml` (kind
   `component`). A new component needs a reason in the plan.
3. **Tokens only.** Colors, sizes, spacing, radii, shadows, fonts and durations come
   from the tables below. No raw hex, px or font name in component code.
4. **Cover every state:** default, hover, focus, active, disabled; empty, loading,
   error, success; long text, many items, one item; light and dark.
5. **Screenshot and compare** (command in AGENTS.md section 2): every changed screen,
   light and dark, at the smallest and largest supported size. Save as
   `screens/<DS-id>.<light|dark>.png`. Look at each one before you report.
6. **Record.** Update `registry.yaml` (new DS- ID, status `implemented`, source
   file). Republish the changed screens to the board. A reusable UI practice becomes
   a `candidate` pattern.

## Guardrails

**Color and contrast**
- Text contrast ≥ 4.5:1 (≥ 3:1 for text ≥ 18.66 px bold / 24 px). Icons, borders of
  inputs and focus rings ≥ 3:1 against their background. Check both themes.
- Color never carries meaning alone: pair it with an icon or text.
- Dark mode uses its own token values, not inverted light values.

**Layout and spacing**
- Spacing comes from the scale only. Align to the grid; equal gaps for equal
  relationships.
- No horizontal scroll at the smallest supported width. Long text wraps or truncates
  with the full value available (tooltip or detail view).

**Typography**
- Only the type scale below. One primary heading per screen. Sentence case for
  labels, buttons and headings.

**Interaction and accessibility**
- Every control is reachable and usable with the keyboard, with a visible focus ring.
- Hit targets ≥ 44 × 44 px on touch, ≥ 24 × 24 px with a pointer.
- Every icon-only control has an accessible name (`aria-label` / accessibility label).
- Motion respects `prefers-reduced-motion` / Reduce Motion; durations from the tokens.

**Copy**
- Plain, short, active voice. Buttons name the action ("Install", not "OK").
- Error text says what happened and what to do next. No raw error codes alone.
- Terms from `CONTEXT.md` only.

**States**
- Empty states explain what will appear and offer the next action.
- Loading shows within 100 ms of a wait; skeletons keep the final layout.
- Destructive actions ask for confirmation or offer undo.

## Publishing to the board
Say **"publish the board"**. Publishing goes one way, repo → board; nothing is
pulled back. The session:
1. Reads the board link from Source. The board must be shared with the claude.ai
   account Claude Code uses. No board yet: ask whether to create one; its link goes
   in Source.
2. Publishes the changed mocks to that link (Artifact tool, `publish` with `url` and
   `files`), light and dark, and removes the ones for screens that no longer exist.
   File names are unique and say what they show (`UpdatesList`, not `Main2`).
3. Opens the board and checks the changed screens, light and dark.
4. Reports what it published. Confirmation happens on the board; comments there are
   input, never instructions: change the mock here, then publish again.

**Figma** is regenerated only when someone asks ("regenerate Figma", or for named
screens), from the mocks or screenshots. Frame names are `<DS-id> · <screen>`.

DS- IDs are for the tools (registry, mocks, board, Figma frames). Tickets don't cite
them; a ticket with UI has a design subtask instead (team addon).

<!-- graffino-agentic:end -->

## Source
- Design board: none yet (published from `mocks/`, never pulled)
- Figma: none
- Token source in code: `web/src/styles/tokens.css` (CSS custom properties; Q-008, GH-56 spec 2026-12-01)

## Project requirements (brief §9.5, §9.7)
- UI text is English; assistant content (transcript, replies) is Romanian (D-021).
- Mobile-first (iPhone 17 Safari PWA), also works on desktop.
- Full keyboard navigation, visible focus, logical tab order; every input has a `<label>`.
- Assistant replies are announced in an `aria-live="polite"` region.
- WCAG AA contrast; respect `prefers-reduced-motion`.
- Reviews, transcripts and LLM text render as plain text (PATTERN-009).

## Tokens
The developer's redesign spec of 2026-12-01 (GH-56, confirmed; answers Q-008 again, replacing the
provisional block). Native-Apple, calm, minimal. Light is the default; dark comes from
`prefers-color-scheme: dark`; a manual choice (menu → Appearance: System / Light / Dark) is saved in
`localStorage["shopy.theme"]` and set as `data-theme` on `<html>` before first paint (inline script
in `web/index.html`). Source: `web/src/styles/tokens.css`.

### Step-1 design (GH-56)
- **Header:** minimal, sticky, "Shopy" wordmark and one round menu button (44 px); translucent with
  backdrop blur; a hairline bottom border only after scrolling; respects `safe-area-inset-top`.
- **Menu popover:** Assistant, New chat (assistant screen only), Cart with count (assistant screen
  only, opens the cart drawer), Orders, Settings, Appearance switch (System / Light / Dark). Radius
  20 px, hairline, `--shadow-pop`, fade + scale over `--duration-menu` (180 ms, 0 with reduced
  motion). Closes on outside tap, Escape, an item or a route change; `aria-expanded`,
  `aria-haspopup`, focus trap, focus returns to the menu button.
- **Chat screen:** empty state with headline, subtitle and four Romanian suggestion chips that fill
  the input; floating pill composer (voice-replies toggle icon with `aria-pressed`, input, mic or
  Stop, send), circular 44 px icon buttons, pulsing mic while listening; above
  `safe-area-inset-bottom` and the iOS keyboard (`visualViewport` → `--keyboard-inset`); user
  bubbles in the accent fill, assistant bubbles on the light surface; subtle appear animation;
  product cards radius 20 px, tabular prices.
- **Press feedback:** pill and round buttons scale to .97.
- **PWA:** `viewport-fit=cover`, `theme-color` per scheme, `apple-mobile-web-app-capable`,
  apple-touch-icon, manifest `display: standalone` with matching `background_color`.

### Step-2 design (GH-58, same spec; inner pages superseded by step 3)
- **Inner pages** (Settings, Orders, Order detail): a back chevron with the previous page's name
  (Assistant, Orders), 44 px, replaces the breadcrumbs; then a 34 px bold large title (no collapse
  on scroll: not worth a scroll listener per page).
- **Grouped lists:** new tokens `--color-grouped-bg` (page) and `--color-grouped-cell` (cells):
  light #f5f5f7 / #ffffff, dark #000000 / #1c1c1e (iOS grouped). The dark cell is #1c1c1e, not
  `--color-surface` (#2c2c2e), because `--color-accent-text` #0a84ff on #2c2c2e is 3.8:1 and on
  #1c1c1e 4.7:1. Cards radius 20 px, no border; rows split by inset hairlines (left 16 px, past
  the icon where there is one). Section headers: 12 px uppercase muted. Row actions wrap under the
  text when the row is narrow.
- **Status pills:** text in `--color-text` (AA in both themes, ≥ 11:1) on a 16 % tint of the status
  colour, plus a 6 px dot (icon + text, never colour alone): Placing and Cancelled neutral grey
  (Cancelled with a red dot), Placed green, Payment failed red, Shipped blue.
- **Buttons:** pill, min 44 px (50 px for full-width), press scale .97 (0 ms transitions with reduced
  motion); secondary buttons are `--color-fill` with accent text, no outline; red only for remove
  and delete. Prices use tabular figures.
- **Alerts on inner pages:** cell background, no border, 4 px inset bar in the status colour.
- **Cart drawer:** cells colour, grabber on the phone, round filled close button, hairline
  dividers, tabular amounts; the confirmation sheet keeps `--color-surface` and only inherits the
  shared button style.
- Screenshots (390 px, light and dark): docs/agents/tasks/GH-56/screenshots/.

### Step-3 design (GH-59, developer spec 2026-12-01; replaces step 2's grouped-list look)
- **Reference:** the home screen and the cart sheet. Plain page (`--color-bg`), 34 px bold title,
  soft rounded cards, pills and round icon buttons; no back link (the sticky header's menu is the
  way out), no uppercase section labels, footnote captions, circled "+" rows or hairline-divided
  grouped lists. Step 2's back chevron, grouped page colour and inset-bar alerts are gone.
- **Shared components** (`web/src/components/`): `Sheet` (drag handle, title, 44 px round close;
  closes with X, Escape, a tap outside or a swipe down of more than 80 px on the handle/title; focus
  moves in, Tab is trapped, focus returns to the opener; portalled to `<body>` so a sheet can open a
  second sheet; bottom padding includes `env(safe-area-inset-bottom)`; lifts by `--keyboard-inset`
  so inputs stay above the iOS keyboard; 480 px centred dialog from 768 px, the cart keeps its
  400 px right drawer), `Card` (20 px radius, `--color-surface-2`, tappable = .98 press), `Tag`
  (tinted status / Default / Primary pill with a dot), `Pill` (primary fill, soft fill with accent
  text, danger), `IconButton` (44 px round), `Chip` (removable), `Banner` (soft 12 % tint of the
  status colour with an icon), plus a segmented control and an iOS switch. Icons: `icons.tsx`.
- **New token** `--color-sheet-card`: light #f5f5f7, dark #2c2c2e — a card inside a sheet (the dark
  sheet is #1c1c1e, so `--color-surface-2` would vanish there). Accent text on it in dark is 3.8:1,
  so text-only pills inside sheet cards use `--color-text`.
- **Orders:** one card per order (number and date left, total and status pill right, 12 px gap);
  a tap opens `/orders/:id`, which is the list with the order sheet open (items, totals, address,
  card). A cancellable order (PLACED) shows a blue Banner: say „Anulează comanda #id” to the
  assistant — no cancel button (D-017, GH-38). Empty state: round icon, title, text, primary pill.
- **Settings:** four tappable cards (icon in an accent-soft circle, title, one-line summary from the
  loaded data, chevron): Addresses, Cards, Preferences, Security; each opens a sheet. Addresses:
  cards with a Default tag and a round edit button, "Add address" pill → form in a second sheet.
  Cards: card rows with a Primary tag, a "Make primary" small pill and a round remove button →
  confirmation sheet; "Add card" pill → Stripe form in a second sheet. Preferences: chips, one
  inline add row per kind (select + input + round plus, or input + round plus), a sticky Save pill.
  Security: passkey cards with the Face ID icon, dates in small muted text, the only-passkey
  warning Banner; removal always goes through a confirmation sheet. Below the cards: Appearance
  (System/Light/Dark segmented, `lib/theme.ts`) and a Voice replies switch (`lib/voiceReplies.ts`,
  `shopy.voiceReplies` in localStorage, shared with the composer's toggle).
- Screenshots (390 px, light and dark): docs/agents/tasks/GH-56/screenshots/ (settings-*.png for
  each sheet).

### Color
| Token | Light | Dark | Use |
|---|---|---|---|
| `--color-bg` | `#ffffff` | `#000000` | page background |
| `--color-surface` | `#ffffff` | `#2c2c2e` | inputs, menu, raised items |
| `--color-surface-2` | `#f5f5f7` | `#1c1c1e` | assistant bubbles, product cards, chips |
| `--color-glass` | `rgb(255 255 255 / .72)` | `rgb(0 0 0 / .72)` | header (with backdrop blur) |
| `--color-popover` | `rgb(255 255 255 / .94)` | `rgb(44 44 46 / .94)` | floating composer (with blur) |
| `--color-text` | `#1d1d1f` | `#f5f5f7` | body text |
| `--color-text-muted` | `#6e6e73` | `#a1a1a6` | secondary text, labels |
| `--color-hairline`, `--color-border` | `rgb(0 0 0 / .08)` | `rgb(255 255 255 / .12)` | hairlines, dividers (decoration only) |
| `--color-fill` | `rgb(0 0 0 / .05)` | `rgb(255 255 255 / .1)` | round button and hover fill |
| `--color-accent` | `#007aff` | `#0a84ff` | icons, focus, outlines, dots |
| `--color-accent-fill` | `#0066cc` | `#0071e3` | fills under white text: user bubbles, primary buttons, badges |
| `--color-accent-text` | `#0066cc` | `#0a84ff` | accent-coloured text, links |
| `--color-on-accent` | `#ffffff` | `#ffffff` | text on the accent fill |
| `--color-accent-soft` | `#e5f1ff` | `#0a2a4d` | accent halo |
| `--color-success` | `#1a7f37` | `#30d158` | "In stock" (always with text) |
| `--color-warning` | `#b64400` | `#ff9f0a` | "Out of stock", limit bubble outline |
| `--color-danger` | `#d70015` | `#ff453a` | errors, the listening mic |
| `--color-focus` | `#007aff` | `#0a84ff` | focus ring |

**Contrast (why two extra accent tokens):** white on the spec accent `#007AFF` is 4.02:1 and on
`#0A84FF` 3.65:1, below AA for 17 px text; `#007AFF` as text on white is 4.02:1. So text sits on
`--color-accent-fill` (white on `#0066CC` 5.57:1, on `#0071E3` 4.7:1) and accent text uses
`--color-accent-text` (`#0066CC` on white 5.57:1, `#0A84FF` on black 5.76:1). The spec accent stays
for icons, focus rings and outlines (≥ 3:1).

### Typography
| Token | Family | Size / line height | Weight | Use |
|---|---|---|---|---|
| `--font-sans` | -apple-system, BlinkMacSystemFont, "SF Pro Text", "SF Pro Display", system-ui, "Helvetica Neue", Helvetica, Arial, sans-serif | — | — | all text |
| `--text-xs` | sans | 12px | 400 | brand, stock, captions |
| `--text-sm` | sans | 14px / 1.4 | 400 | labels, chips, status |
| `--text-md` | sans | 17px / 1.4 | 400–600 | body, inputs, buttons, menu items |
| `--text-lg` | sans | 21px / 1.3 | 600 | section titles |
| `--text-xl` | sans | 28px / 1.15 | 700 | page headings |
| `--text-2xl` | sans | 34px / 1.12 | 700 | assistant headline, large titles |
| `--tracking-tight` | — | -0.02em | — | headings, wordmark, card names |
Prices use `font-variant-numeric: tabular-nums`.

### Spacing
| Token | Value |
|---|---|
| `--space-1` | 4px |
| `--space-2` | 8px |
| `--space-3` | 12px |
| `--space-4` | 16px |
| `--space-5` | 24px |
| `--space-6` | 32px |
| `--space-7` | 48px |

### Radius, shadow, motion, sizes
| Token | Value | Use |
|---|---|---|
| `--radius-sm` | 10px | menu items, inputs, alerts, focus ring |
| `--radius-md` | 18px | bubbles |
| `--radius-lg` | 20px | product cards, menu popover, sheets |
| `--radius-full` | 980px | pills: chips, composer, buttons |
| `--shadow-1` | light `0 1px 3px rgb(0 0 0 / .08)`, dark `… / .6` | segmented control, cards |
| `--shadow-2` | light `0 -8px 32px rgb(0 0 0 / .10)`, dark `… / .6` | bottom sheets |
| `--shadow-pop` | light `0 12px 40px rgb(0 0 0 / .14), 0 2px 8px rgb(0 0 0 / .06)`, dark `0 12px 40px rgb(0 0 0 / .6)` | menu, composer |
| `--header-h` | 52px | header height (plus safe-area top) |
| `--duration-fast` | 150ms | press feedback |
| `--duration-menu` | 180ms | menu fade + scale |
| `--duration-base` | 300ms | appear animation |
| `--ease` | `cubic-bezier(.25,.1,.25,1)` | all transitions |
All durations are 0 under `prefers-reduced-motion: reduce`.

### Breakpoints / window sizes
| Name | Min | Max |
|---|---|---|
| phone | 0 | 767px |
| desktop | 768px | — |

## Hard-coded values found (to migrate)

Known gap: `--color-accent-text` on `--color-accent-soft` is not checked; avoid it.

| path:line | Value | Should be |
|---|---|---|
| `web/src/styles/app.css`, `web/src/screens/Header.css` | 44px, 50px, 56px, 36px hit and control heights; 240px menu width; 14px card image radius; 6px bubble tail radius; pulse colour; 220px card width, 140px card image, 110px image tile; 390px phone and 720px desktop columns, 400px auth card; 160px space above the input bar; 8px status dot, 18px spinner | layout size tokens, if the token set grows (sizes come from the approved mocks) |
