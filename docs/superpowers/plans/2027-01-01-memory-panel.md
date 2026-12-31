# Memory panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** See on screen what Friday remembers (plan item 6.1), on `/` and on `/next`.

**Architecture:** `kb_store` returns the current facts, leaving private ones out when asked. `server.py` answers a new
`memory_list` message to the asking page only, and tells pages at once when private items open or close. Each screen
gets a Memory view with a search box that filters the rows already received.

**Tech Stack:** Python, SQLite, FastAPI WebSocket, plain HTML/JS. No new dependency.

**Spec:** [memory panel design](../../design/2026-12-30-memory-panel-design.md)

## What differs from the design (checked against the code, 1 January 2027)

1. **`/next` too.** The design names only `index.html`. `/` is still the default (6.2 not done), and
   `tests/test_hud_next.py` requires `next.html` to have every id and message type of `index.html`.
   So: `/` gets the button as the last panel of the left column (as designed); `/next` has no left column, so it gets
   a "Memory" button beside Sessions and Usage that opens a dialog like theirs.
2. **A new `private_state` message.** The design says the view asks again when the gate opens or closes, but today the
   pages only get a resent transcript, and during a turn that is delayed. Rows would stay on screen after a lock.
3. **Calendar links are left out** (owner to confirm). M6 (pull request 90) adds generated private facts for meetings
   ("X attends Y on date"). The design lists "the sentence as it was said".
4. The version is assigned by CI: a `changelog.d/` note only (the design's build task is older than that rule).

## Global Constraints

- While `private_items.GATE` is closed, a private fact's text, names and dates are never sent; only their number.
- Opening the view never starts a Windows Hello prompt. Unlock sends the existing `private_unlock`.
- Nothing from the list is logged or sent to any engine.
- No editing or forgetting from the screen. No schema change. Spoken memory commands and gate timing unchanged.
- The pages write fact text with `textContent` only, and load nothing from the web.
- Tests use invented data only.
- Branch `feat/memory-panel` from the latest `origin/main`. Depends on no open pull request.

## Review Focus

- The gate closes while the list is being read: the reply must hold no private row (test in Task 2).
- A lock during a long turn: rows are dropped at once, not after the turn (Task 2).
- A fact containing `<script>` or other markup is shown as text (Task 3).
- A reply arriving after a lock, or after the socket drops: no old private rows remain (Task 3).
- A web fact with several long addresses: the row shows host names only (Task 2).

---

### Task 1: The facts to show

**Files:** Modify `phase1/kb_store.py`; create `phase1/tests/test_memory_panel.py`.

**Interfaces:** Produces `panel_facts(include_private: bool) -> tuple[list[Fact], int]`: current facts, newest first
(`created_at DESC, id DESC`), without `source_kind = 'calendar'`; the int is how many private ones were left out
(0 when included). Uses `_FACT_SQL` and `CURRENT`. Raises `KBError` as the other readers do.

- [ ] Failing tests: newest first; forgotten and replaced facts absent; `include_private=False` returns no private
  `Fact` and the right count; `True` returns them with count 0; a calendar row (inserted by SQL) is neither listed nor
  counted; an empty database gives `([], 0)`.
- [ ] Run `python -m pytest tests/test_memory_panel.py -q -p no:cacheprovider`; expect failure (no `panel_facts`).
- [ ] Implement, run again, expect pass, commit.

### Task 2: The socket

**Files:** Modify `phase1/server.py`; extend `phase1/tests/test_memory_panel.py`.

**Interfaces:**
- `Friday.memory_message() -> dict` (async, reads in a thread):
  `{"type": "memory", "state": "ok" | "error", "items": [{"text": str, "source": str, "date": "YYYY-MM-DD"}], "locked": int}`
- `source`: `said` → "You said", `web` → "Web: <site_names>", anything else → the kind with a capital.
- Socket: `memory_list` → `Friday._send_memory(ws)` as its own task.
- `_private_changed(state)` sends `{"type": "private_state", "open": bool(state)}` to all pages **before** its busy check.

- [ ] Failing tests: locked message contains no private text, subject or date anywhere in `json.dumps` of it, and
  `locked` is right; open includes them; gate closes during the read → filtered; unreadable database →
  `state: "error"`, no crash; only the asking client receives it; `private_state` is sent while `busy` is true; opening
  the list never calls `GATE.unlock`; nothing from a fact appears in `caplog`.
- [ ] Run, expect failure. Implement (check `GATE.unlocked()` again after the read), run, expect pass, commit.

### Task 3: The two screens

**Files:** Modify `phase1/hud/index.html`, `phase1/hud/next.html`; extend `phase1/tests/test_memory_panel.py`.

**Interfaces:** Ids in both pages: `memory-open`, `view-memory`, `memory-search`, `memory-rows`, `memory-note`,
`memory-locked`, `memory-unlock`. `next.html` wraps the view in `dialog#panel-memory`.

- Open: `showTab('memory')` then `send({type:'memory_list'})`. On `/` the Command tab goes back; Memory is not a
  fourth tab. On `/next` closing the dialog returns to Command.
- `private_state`: when `open` is false, clear the held rows and the list first; if the view is open, ask again.
- Disconnect also clears the held rows. Leaving the view clears them.
- Lines: "Nothing remembered yet.", "No match.", "Memory can't be opened.", "n private items (locked)" with Unlock.
- Search: case-insensitive substring over text and source.

- [ ] Failing tests (read as text, like the other HUD tests): the ids in both pages; the brain icon button in `.left`;
  `memory_list`, `memory`, `private_state`, `private_unlock` handled in both; the render function has no `innerHTML`;
  rows cleared before the new request.
- [ ] Run, expect failure. Implement following the existing panels, run with `tests/test_hud_next.py`, commit.

### Task 4: Check, record, open the pull request

**Files:** `docs/PLAN.md` (6.1 and the documents table), the design's `State:` line,
`changelog.d/feat-memory-panel.md`.

- [ ] Full suite from `phase1\`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`.
- [ ] Browser check with `tests/hud_harness.py` (port 8766, temporary memory database, invented facts, a fake gate so no
  Windows Hello prompt): locked, unlocked, re-locked, empty, search, error; both pages; a narrow window.
- [ ] `design-superpowers:design-review` on the view; fix what it finds.
- [ ] Update the documents, run the suite again, commit, merge the latest `origin/main`, push, open the pull request.
  Do not merge. Do not restart Friday.
