# Memory panel in the HUD

State: built (plan item 6.1), approved by the owner on 30 December 2026. Not reviewed. Built as the [plan](../superpowers/plans/2027-01-01-memory-panel.md) says, which differs in this: the panel is on `/next` too, a `private_state` message clears private rows at once, calendar links are not listed, and the version is assigned by CI.

## Intent

The owner can see on screen what Friday remembers. Today it is only possible by asking by voice. The idea came from
comparing Friday with [modelscope/ultron](https://github.com/modelscope/ultron), whose dashboard browses its memories.

## Goals and non-goals

Goals: a Memory row with a brain icon on the left side of the window; a list of remembered facts, newest first, with
date and source; a search box.

Not in this version: editing or forgetting from the screen (voice stays the way), mail counts and habits, the vault
files, hot/warm/cold ranking.

## Approaches

| Approach | Trade-off |
|---|---|
| A fourth tab beside Command, Sessions, Usage | Reuses the tab code, but is not where the owner asked for it |
| **A row in the left column that opens a memory view (chosen)** | Matches the owner's screenshot; one more way to switch views |
| A list inside the left column | Too narrow to read sentences |

## Design

**Left column** (`phase1/hud/index.html`, `.left`): a last panel holding one button, brain icon and "Memory". It calls
the existing `showTab` with a new view, `view-memory`. The Command tab goes back. (Builder's call on styling; follow the
existing panels.)

**View:** a heading, a search box, then rows: the sentence as it was said, the source and the date. Search filters the
rows already received. Empty and "memory can't be opened" states each say so in one line.

**Data** (`phase1/kb_store.py`): a function that returns current facts, newest first, using the existing `_FACT_SQL` and
`CURRENT`.

**Socket** (`phase1/server.py`): the HUD sends `memory_list`; the server answers `{"type": "memory", "items": [...],
"locked": n}` to that client only.

**Privacy** (the rule that matters):

- While `private_items.GATE` is closed, private facts are left out on the server. Their text, names and dates are never
  sent; only their number. The view shows "n private items (locked)" and one Unlock button.
- Unlock sends the existing `private_unlock` message (Windows Hello, 5 minutes).
- When the gate opens or closes, an open memory view asks for the list again. On lock, the HUD drops the rows it holds
  before asking.
- Opening the view never starts a Windows Hello prompt by itself.
- Nothing from the list is logged or sent to any engine.

## What must not change

Spoken memory commands, the private gate's rules and timing, what Claude and ChatGPT receive, the database schema.

## Build task

- A new worktree and branch from `main`, with the version one above the highest then in use. Add the CHANGELOG line;
  update `docs/PLAN.md`.
- Files: `phase1/kb_store.py`, `phase1/server.py`, `phase1/hud/index.html`, new `phase1/tests/test_memory_panel.py`.
- Tests first: newest first; only current facts; with the gate closed no private text is in the message and `locked`
  is right; with it open private facts are included; a database that can't be opened gives the message, not a crash.
- Acceptance, from `phase1\`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`
- Then check the view in the browser pane: locked, unlocked, re-locked, empty, search.
