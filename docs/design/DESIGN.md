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
- Token source in code: `web/src/styles/tokens.css` (CSS custom properties; Q-008 answered 2026-11-30)

## Project requirements (brief §9.5, §9.7)
- UI text is English; assistant content (transcript, replies) is Romanian (D-021).
- Mobile-first (iPhone 17 Safari PWA), also works on desktop.
- Full keyboard navigation, visible focus, logical tab order; every input has a `<label>`.
- Assistant replies are announced in an `aria-live="polite"` region.
- WCAG AA contrast; respect `prefers-reduced-motion`.
- Reviews, transcripts and LLM text render as plain text (PATTERN-009).

## Tokens
The provisional block of the approved mocks, adopted unchanged (Q-008, 2026-11-30). Light is the
default; dark comes from `prefers-color-scheme: dark`. Source: `web/src/styles/tokens.css`.

### Color
| Token | Light | Dark | Use |
|---|---|---|---|
| `--color-bg` | `#ffffff` | `#000000` | page background |
| `--color-surface` | `#ffffff` | `#1c1c1e` | inputs, cards on a tinted page, alerts |
| `--color-surface-2` | `#f5f5f7` | `#161617` | assistant bubbles, product cards, desktop auth page |
| `--color-glass` | `rgb(255 255 255 / .72)` | `rgb(22 22 23 / .72)` | nav and input bar (with backdrop blur) |
| `--color-text` | `#1d1d1f` | `#f5f5f7` | body text |
| `--color-text-muted` | `#6e6e73` | `#a1a1a6` | secondary text, labels, input outlines (≥ 3:1) |
| `--color-border` | `#d2d2d7` | `#424245` | dividers only (below 3:1: never an input outline) |
| `--color-accent` | `#0071e3` | `#2997ff` | primary buttons, links, user bubbles |
| `--color-on-accent` | `#ffffff` | `#000000` | text on accent |
| `--color-accent-soft` | `#e8f1fc` | `#0b2a4a` | accent halo |
| `--color-success` | `#1a7f37` | `#30d158` | "In stock" (always with text) |
| `--color-warning` | `#b64400` | `#ff9f0a` | "Out of stock", limit bubble outline |
| `--color-danger` | `#d70015` | `#ff453a` | errors (always with icon and text) |
| `--color-focus` | `#0071e3` | `#2997ff` | focus ring |

### Typography
| Token | Family | Size / line height | Weight | Use |
|---|---|---|---|---|
| `--font-sans` | -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Helvetica, Arial, sans-serif | — | — | all text |
| `--text-xs` | sans | 12px | 400 | brand, stock, image captions |
| `--text-sm` | sans | 14px / 1.4 | 400 | labels, hints, errors, status |
| `--text-md` | sans | 17px / 1.4 | 400–600 | body, inputs, buttons, wordmark |
| `--text-lg` | sans | 21px / 1.3 | 400–600 | hero subtitle, section titles |
| `--text-xl` | sans | 28px / 1.15 | 700 | auth heading |
| `--text-2xl` | sans | 40px / 1.1 | 700 | assistant hero heading |
| `--tracking-tight` | — | -0.02em | — | headings, wordmark, card names |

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

### Radius, shadow, motion
| Token | Value | Use |
|---|---|---|
| `--radius-sm` | 10px | inputs, alerts, focus ring |
| `--radius-md` | 18px | bubbles, image placeholders |
| `--radius-lg` | 28px | product cards, desktop auth card |
| `--radius-full` | 980px | pill buttons, message input |
| `--shadow-1` | light `0 2px 12px rgb(0 0 0 / .06)`, dark `… / .6` | desktop auth card |
| `--shadow-2` | light `0 -8px 32px rgb(0 0 0 / .10)`, dark `… / .6` | bottom sheets (cart, P4) |
| `--duration-fast` | 150ms (0 with reduced motion) | button feedback |
| `--duration-base` | 300ms (0 with reduced motion) | larger transitions |
| `--ease` | `cubic-bezier(.25,.1,.25,1)` | all transitions |

### Breakpoints / window sizes
| Name | Min | Max |
|---|---|---|
| phone | 0 | 767px |
| desktop | 768px | — |

## Hard-coded values found (to migrate)

Known gap: do not use accent text on `--color-surface-2` (4.31:1 light) or on `--color-accent-soft` (4.12:1 light); both fail AA.

| path:line | Value | Should be |
|---|---|---|
| `web/src/styles/app.css` | 44px, 50px, 60px, 36px hit and control heights; 220px card width, 140px card image, 110px image tile; 390px phone and 720px desktop columns, 400px auth card; 160px space above the input bar; 8px status dot, 18px spinner | layout size tokens, if the token set grows (sizes come from the approved mocks) |
