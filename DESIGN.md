# Friday design system

Every screen of the panel, the Quick Ask bar and every theme follows this file. A change that breaks a rule here is a
bug, even if it looks good. `scripts/design_lint.py` checks the rules it can check automatically on every screen.

## Where this comes from

Modelled on Raycast's desktop app, adapted for Windows 11. Principles, not assets: no Raycast code, icons, colours or
names are copied.

- Raycast's stated principles are **fast, simple, delightful** ("A fresh look and feel", raycast.com/blog). From that
  post: the search bar is the centre of the app and is visibly bigger than everything under it; actions, toasts and
  navigation sit in one bar at the bottom with their keyboard shortcuts, so people learn the shortcuts by seeing
  them; icons are one outline set with one stroke width and one corner rule; a compact mode removes chrome.
- Third-party extractions of Raycast's interface agree on a restrained dark palette with one brand colour used as
  punctuation, a 4 px spacing rhythm, 1 px low-contrast borders instead of shadows, and dense list rows with a
  leading icon. Their exact values disagree, so the values below are Friday's own.
- Windows: Segoe UI Variable for text, Cascadia Code for numbers, light and dark themes, the system's
  reduce-motion setting, keyboard first, focus rings always visible.
- Mobbin was not used: its connector needs the user's login (`/mcp` > claude.ai Mobbin).

## Principles

1. **Fast.** The window shows a skeleton within 50 ms of a click and fills in as data arrives. Nothing animates
   longer than 200 ms. A list never waits for a network call before it draws.
2. **Simple.** One clear priority per screen, at the top. Everything else is visibly secondary: smaller and greyer.
   No decoration that carries no information.
3. **Delightful.** Small, earned moments: an answer that types itself in, a count that ticks, a step that slides into
   the timeline. Only things that report something real may move.

## Type scale (5 sizes, nothing else)

| Token        | Size / line height | Weight | Use                                                       |
|--------------|--------------------|--------|-----------------------------------------------------------|
| `--t-hero`   | 28 / 34 px         | 600    | the one thing on a screen that matters most (Home hero)   |
| `--t-title`  | 20 / 26 px         | 600    | screen titles, the Quick Ask input                         |
| `--t-body`   | 14 / 20 px         | 400    | everything people read                                    |
| `--t-small`  | 13 / 18 px         | 400    | secondary lines, list metadata, buttons                   |
| `--t-label`  | 12 / 16 px         | 500    | section labels, tags, keyboard hints                      |

Font: `Segoe UI Variable Text` (display sizes may use `Segoe UI Variable Display`). Numbers that are read as data
(time, %, MB, counts) use `Cascadia Code` with tabular figures. Text is left-aligned. No letter-spaced uppercase
labels; labels are sentence case.

## Spacing (4 px grid)

`--s1` 4 · `--s2` 8 · `--s3` 12 · `--s4` 16 · `--s6` 24 · `--s8` 32. Every margin, padding and gap is one of these.
List rows are 36 px tall (32 px compact). The content column is at most 760 px wide; Home and Inbox use the width
for two columns only when the window is maximised.

## Radius (3 values)

`--r-s` 6 px for controls (buttons, inputs, chips, list highlights), `--r-m` 10 px for panels, cards and the
window, and `--r-full` only for things that are round by nature (the status dot, colour swatches, the orb). Nothing
else. Data marks (waveform bars, meter fills, the typing caret) are square and are drawings, not layout: their 2 px
widths and gaps are outside the spacing grid on purpose.

## Colour

Every theme has the same tokens. A theme is a neutral greyscale plus **one** accent.

| Token        | Meaning                                                                      |
|--------------|------------------------------------------------------------------------------|
| `--bg`       | the window                                                                   |
| `--surface`  | panels and cards (one step off `--bg`)                                       |
| `--raised`   | menus, the command palette, toasts, Quick Ask (floats above)                 |
| `--hover`    | a row or control under the pointer / selected list row                       |
| `--border`   | 1 px lines and card edges                                                    |
| `--text`     | primary text                                                                 |
| `--text-2`   | secondary text (metadata, help)                                              |
| `--text-3`   | placeholders, disabled                                                       |
| `--accent`   | THE accent: the primary button, the selected tab marker, links, focus ring   |
| `--on-accent`| text on the accent                                                           |
| `--ok`/`--warn`/`--bad` | status only: a word or an icon that says ok / needs you / failed |

Rules: the accent appears on a screen only for the one primary action, the current selection, links and focus. Status
colours colour a status word or icon, never a card edge or a background block. Text meets WCAG AA (4.5:1) on `--bg`,
`--surface` and `--raised`; `--on-accent` meets it on `--accent`.

## Elevation (2 levels)

- Level 0 (most things): flat `--surface` with a 1 px `--border`. No shadow.
- Level 1 (things that float: palette, menus, toasts, Quick Ask, approval sheet): `--raised` with
  `0 8px 24px rgba(0,0,0,.28)` and a 1 px border. Nothing else gets a shadow.
- No glass blur, no glows.

## Icons

One outline set drawn for Friday: 16 px on a 24 px grid, stroke 1.5 px, round caps and joins, no fills. 20 px only in
empty states. Icons never replace a label in the sidebar or on a primary action. No emoji anywhere in the UI.

## Motion

| Token          | Duration | Easing                       | Use                                          |
|----------------|----------|------------------------------|----------------------------------------------|
| `--m-fast`     | 120 ms   | `cubic-bezier(.2, 0, 0, 1)`  | hover, press, toggles                        |
| `--m-base`     | 200 ms   | `cubic-bezier(.2, 0, 0, 1)`  | screen change, a row arriving, a sheet       |

Only `opacity` and `transform` animate. Loops only while something is happening (thinking shimmer, live waveform,
a pending approval); nothing loops at idle. Reduce motion (Windows or the design editor) turns every animation off.

## Density

Comfortable by default (36 px rows, 16 px panel padding); Compact (32 px rows, 12 px padding) in Settings.

## Components

- **Sidebar**: 5 items with icon + label: Home, Chat, Inbox, Amizone, Settings. The current one has `--hover`
  background and an accent icon; a count (Inbox) is a plain number in `--text-2`, amber only when an approval waits.
- **Screen header**: title (`--t-title`) left, at most one primary action right.
- **List row**: leading icon, primary text, secondary text in `--text-2`, trailing metadata; the whole row is the
  target; hover = `--hover`.
- **Buttons**: one primary (accent) per screen; the rest are quiet (transparent, `--text`, hover `--hover`).
- **Chat**: Friday's replies are plain text on the background, no bubble, no border. The user's messages sit in a
  subtle `--surface` bubble on the right. Tool steps collapse into one line ("Used 3 tools") that expands.
- **Empty state**: an icon, one sentence that says what this place is for, one action that starts it.
- **Action bar** (bottom of the window): status on the left (what Friday is doing), keyboard hints on the right.

## Banned (checked on every screen, by eye and by `scripts/design_lint.py`)

1. Coloured stripes on the edge of cards or rows.
2. Status dots that don't mean anything (a dot must stand for a stated status).
3. More than one accent colour on a screen.
4. Gradient backgrounds (any linear/radial/conic gradient on a surface).
5. Emoji used as icons or decoration.
6. Identical card grids (rows of same-size tiles that all look alike).
7. Everything centred (text and layout are left-aligned; only empty states centre).
8. Placeholder or demo content ("Lorem", "John Doe", fake numbers) in the shipped UI.
