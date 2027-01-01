# HUD redesign: design and migration plan

State: **design final (the owner said "finalise it", 2026-12-30, after the Settings tabs). Built since by restyling a copy of the page (route B): `/next` (`phase1/hud/next.html`). `/` and `/next` now serve `next.html`, and `/classic` the old page (plan item 6.2, branch `feat/hud-swap`, not merged). Unreviewed (no EGM review).** Drawing: `2026-12-30-hud-final.html` (same folder).

Owner confirmed the orb and ring on 2026-12-30: one segmented glass ring with a coloured glow in both themes, black core in dark, slate-blue core in light.

## Intent

Make Friday's HUD a modern assistant screen: the conversation always visible beside a working panel, readable in light
and dark, usable from the keyboard and on a 375px screen. Behaviour does not change.

## Goals, non-goals, anti-goals

Goals: React + TypeScript + Vite + Tailwind + shadcn/ui, built to static files served by `server.py`; system theme;
375px; WCAG 2.1 AA; loading, empty and error states; actions in context with hints for what can be said.

Not goals: new features, new voice commands, a new server or protocol.

Failures even if it looks good: a changed WebSocket message, voice command, confirm step or privacy rule; anything
loaded from the internet; mail content reaching a cloud engine; losing the old HUD before the new one matches it.

## Today

- One file, `phase1/hud/index.html` (about 2,500 lines on `main`), served at `/`. Socket at `/ws`, origin checked,
  per-run key from the link's `#fragment`, kept in `localStorage` as `friday-key`.
- About ten files in `phase1/tests` check the page by reading its source text. They cannot test a built React app.
- On a personal computer the page loads two fonts from Google. This breaks "load nothing from the internet".
- Two other HUD changes were in flight when this was written. Since then the mail side panel shipped (v0.2.72); the memory panel is not built:
  - **Mail side panel** (branch `feat/v0.2.69-mail-side-panel`): uncommitted in the worktree
    `.claude/worktrees/mail-panel`, rewrites much of the page, adds an `at` field to mail rows. Step 1 does not wait for
    it; steps 5 and 6 do.
  - **Memory panel** (branch `docs/v0.2.67-memory-panel-design`): design approved, not built, adds a `memory_list` message.

## Approaches

| Approach | Trade-off |
|---|---|
| **New app served at `/next` beside the old page, then swap (chosen, proposed)** | Old HUD stays whole until parity; two HUDs to keep in step meanwhile |
| Mount React screens one by one inside the old page | One HUD to use, but two CSS systems and two state holders in one page |
| Rewrite in one go and replace | Shortest, but nothing to fall back on; the owner asked for one screen at a time |

Shipping the build:

| Approach | Trade-off |
|---|---|
| **Commit the built files (proposed)** | Running Friday needs no Node; a diff of built files in each PR; CI checks they match the source |
| Build in `setup.ps1` | Clean repo; every install needs Node and npm downloads |

## Design

### Layout (as drawn)

- Top: Sessions and Usage (glass panels) left; engine buttons centre (Local with E4B/E2B, Claude with Haiku/Sonnet, ChatGPT with Luna/Sol); settings right; service dots below.
- Left: one continuous conversation, one box per message by speaker, with model, time taken and time; a globe marks web search, a toolbox marks an instant answer. Under it the question card and the message box; below the tile Reset voice lock and its status.
- Centre: heard line and the "Say Friday" hint, orb in a counter-rotating ring, Mute, the name, state buttons.
- Right: System vitals; Mail and Today's tasks tabs.
- Orb colour alone changes with state (ready and listening white, thinking violet with connecting dots, speaking warm white, error red, disconnected grey). Each state also needs a spoken-to-screen-reader word.

### Parity gaps the drawing leaves open

| Item | What is needed before the old page can go |
|---|---|
| Conversation switcher and New (removed) | Old stored threads still need opening: keep them in the Sessions panel |
| Tap to talk (removed) | A pointer or touch way to start talking, or 375px has none |
| Calendar, daily summary, First look, first run, Google states, services Test | Not drawn yet; each takes the same glass style |
| Settings | Drawn: one full-screen page with tabs Answers, Voice, Listening, ChatGPT, Google (down the left when wide, across the top on a phone) |
| Mute (new) | Check whether the page alone can do it |
| Today's tasks (new) | The server does not send this to the HUD: a new message, so after the swap |
| One merged conversation (new) | Needs the server to join threads: after the swap |
| Drawing-only controls (Light mode, Demo) | Not shipped; theme follows the system |

### Actions and hints

- Buttons send only messages the old page already sends.
- Hints are plain text ("Say: …") taken from existing commands. An empty conversation lists a few.
- **No button builds a `text` message from mail or calendar content.** `text` may go to a cloud engine.
- The server has no message that asks for the calendar. The Calendar tab's button sends the existing command
  "what's on my calendar" as `text`, so it appears in the conversation and is spoken. `server.py` matches that phrase
  (`google_request`) before any engine and calls no model, so it stays on this computer.

### Look

- shadcn/ui tokens, light and dark from `prefers-color-scheme`. No theme switch.
- System fonts only (Segoe UI Variable). Icons are bundled (lucide). Grid, scanlines and glow are removed.
- State is never shown by colour alone: each dot has a word. Motion stops under `prefers-reduced-motion`.

### States

| Panel | Loading | Empty | Error or blocked |
|---|---|---|---|
| Conversation | "Connecting…" | Example things to say | Offline banner with Retry; wrong key: "Open Friday from the link" |
| Mail | Skeleton rows until `google_view`; after 20 s, "No answer" with Retry | "Nothing to show" | Not connected, read only, work computer (each says what to do) |
| Calendar | Same | "No events today" | Same |
| Sessions | Until `hello` | "No sessions yet" | Offline |
| Usage | Until `usage` | "No calls in this range" | Offline |
| Today | Until `hello` | Zeros with a hint ("log 45 minutes of Python") | Offline |

### Keyboard

Space talks, Esc closes the top layer or cancels, Enter sends, arrows move between tabs, as now. One change: **Space on
a focused button or control presses it** instead of Talk (the mail panel branch already does this for mail). Visible
focus everywhere, a skip link to the message box, targets at least 24px.

## Privacy and safety rules (unchanged, and how each is kept)

| Rule | How |
|---|---|
| Server strings are shown as text only | React escaping; lint rule bans `dangerouslySetInnerHTML` |
| Mail and calendar stay in memory | Never written to storage, URL or console |
| Mail content never goes to a cloud engine | Server routing untouched; the no-`text`-from-content rule above |
| Work computer (fail closed) | Claude, ChatGPT and Google controls hidden or off until the server says `personal` |
| Command approval needs a button or typed yes/no | `command_id` sent only for the card on screen |
| Confirm before bulk change | Same `google_confirm` and first-look token steps |
| Nothing from the internet | Fonts removed; a `Content-Security-Policy` header limits the page to this computer |

## Code and server

- Source: `phase1/hud-app/`. `lib/protocol.ts` types every message; `lib/socket.ts` ports key, retry and close code
  4401; `lib/state.ts` is a pure function (state, message) → state; one folder per screen. No router or state library.
- Build output: `phase1/hud/app/`, committed, marked `-text` in `.gitattributes`.
- `server.py`: serve `/next` and its files, add the security header. `/ws` and every message stay as they are.
- Demo mode (`?demo`, `?state=`) is kept; tests and screenshots use it.
- Node 24 is needed only to change the HUD. Installing the npm packages downloads them from the npm registry at
  development time; the running HUD fetches nothing.
- CI gains a Windows Node job: `npm ci`, type check, lint, tests, build, then fail if the committed build differs.

## Migration plan

The old HUD stays at `/` until the new one matches it. One branch, version and PR per step, tests first.

| Step | Delivers | State |
|---|---|---|
| 1 | New page at `/next`: frame, theme, connection, orb and states | `/next`, v0.2.75 |
| 2 | Conversation, message box, question cards, voice lock, mute, a touch Talk control | `/next`, v0.2.75 |
| 3 | Engine buttons, services, settings, first run | `/next`, v0.2.75 |
| 4 | System vitals, Mail, First look, Calendar | `/next`, v0.2.75 |
| 5 | Sessions, stored conversations, Usage | `/next`, v0.2.75 |
| 6 | Parity check at 1440px and 375px, light, dark, keyboard, axe; then `/` serves the new HUD and `/classic` the old | not done (plan 6.2) |
| Later | Today's tasks, merged conversation, deleting the old page (with the owner's OK) | not done |

Two routes for building it (owner to choose):

- **A, React (as first asked):** `phase1/hud-app/`, as under Code and server. Needs npm downloads.
- **B, restyle a copy of today's page:** `phase1/hud/next.html`, the existing wiring with the new look. No downloads, far less to rewrite; no React, Tailwind or shadcn.

## Left to the builder

Exact spacing and colour values (within AA contrast), component file names, chart drawing (plain SVG, no chart library).
