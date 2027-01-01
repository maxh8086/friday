# HUD parity and swap (plan item 6.2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** `/next` has everything `/` has, then (only with the owner's yes) `/` serves it and `/classic` serves the old page.

**Architecture:** Small additions to `phase1/hud/next.html`, using its existing wiring and messages. The swap is a route
change in `phase1/server.py`; neither HTML file is renamed, so the tests that read them stay valid.

**Tech Stack:** plain HTML/CSS/JS, FastAPI, pytest (pages are checked as text, then by hand in the browser pane).

**Spec:** `docs/design/2026-12-30-hud-redesign-design.md` (step 6, Keyboard, Actions and hints)

## Global Constraints

- No new or changed WebSocket message, voice command, confirm step or privacy rule.
- Nothing loaded from the internet. Server strings are written with `textContent`.
- Targets at least 24px (44px on a phone); state is never shown by colour alone.
- The memory panel (6.1) is another session's. Do not add a Memory button.
- A note in `changelog.d/feat-hud-swap.md`; never edit the version or `CHANGELOG.md`. Made-up data only.
- Tests, from `phase1\`: `python -m pytest tests -q -p no:cacheprovider` (the main folder's `.venv` python).

## Found by the check (31 December code, harness with fake data)

| # | Gap in `/next` | Seen |
|---|---|---|
| 1 | No Haiku / Sonnet buttons: with Claude chosen the model can only be changed as a default in Settings | code |
| 2 | Offline reason ("Open Friday from the link...", "Bridge offline · retrying") is hidden; only a screen reader gets it | browser |
| 3 | "Study · this week" (hours of target, bar, "log 45 minutes of Python" hint) is in a hidden block | browser |
| 4 | "Tap or press Space to talk... Esc cancels" hint is gone | browser |
| 5 | Space on a focused button (Sessions, a panel's Close) starts Talk instead of pressing it | browser |
| 6 | Arrow keys do not move between the Mail and Today's tasks tabs | browser |
| 7 | No skip link to the message box (the design asks for one; `/` has none either) | browser |

Left out on purpose, as the design says: the conversation switcher on the main screen (Open and New are in Sessions),
the "Tap to talk" label, the footer (the engine buttons and service dots say the same), today's tasks and a merged
conversation (later). Not a parity item: the design's `Content-Security-Policy` header is not in `server.py`.

## Review Focus

- Work computer: the Claude model buttons must stay hidden with the Claude button.
- A dialog open (Sessions, Usage, camera): Space and Esc belong to the dialog; no `talk_start` or `cancel` is sent.
- Typing a space in the message box or a Settings field must still type a space.
- Phone on the Mail view: the skip link must first switch to Chat, or the message box is not there.
- An old bookmark of `/next` and the link Friday opens (`/#key=`) must both still work after the swap.

---

### Task 1: Claude model buttons and the offline line (gaps 1, 2)

**Files:** Modify `phase1/hud/next.html`; Test `phase1/tests/test_hud_next.py`

**Interfaces:** uses `renderEngine()`, `setConn(cls, text)`, the existing `[data-model]` click handler. Produces
`#claude-models`, `#conn-note`.

- [ ] Failing tests:

```python
def test_the_claude_model_can_be_picked_on_the_main_screen():
    text = _next()
    assert 'id="claude-models" role="group" aria-label="Claude model"' in text
    assert 'data-model="haiku"' in text and 'data-model="sonnet"' in text
    assert "$('claude-models').hidden = engine.engine !== 'claude'" in text

def test_the_reason_for_being_offline_is_on_screen():
    text = _next()
    assert 'id="conn-note"' in text
    assert "$('conn-note').hidden = cls === 'ok'" in text
```

- [ ] Run `pytest tests/test_hud_next.py`: the two new tests FAIL.
- [ ] Add the buttons beside the Claude button, shown only when Claude answers; add `#conn-note` under the service
  dots, filled by `setConn`.
- [ ] Run again: PASS. Commit `feat(hud): Claude model buttons and offline reason on /next`.

### Task 2: Study this week and the key hint (gaps 3, 4)

**Files:** as Task 1.

- [ ] Failing tests:

```python
def test_study_this_week_is_on_screen():
    text = _next()
    hidden = text.index('<div id="legacy"')
    for i in ("g-hours", "g-of", "g-target", "g-fill", "g-ticks"):
        assert text.count(f'id="{i}"') == 1 and text.index(f'id="{i}"') < hidden, i
    assert "log 45 minutes of Python" in text

def test_the_keys_are_said_on_screen():
    assert "<kbd>Space</kbd>" in _next() and "<kbd>Esc</kbd>" in _next()
```

- [ ] Run: FAIL. Move the `g-*` elements from the hidden block into the System vitals tile as one more row; add the
  hint under `.hint2` (hidden on a phone, which has no keys). Run: PASS. Commit.

### Task 3: Keyboard (gaps 5, 6, 7)

**Files:** as Task 1.

- [ ] Failing tests:

```python
def test_space_presses_the_focused_control_and_dialogs_keep_their_keys():
    text = _next()
    assert "if (document.querySelector('dialog[open]')) return;" in text
    assert "if (e.code === 'Space' && e.target.closest('button, select, a[href], summary, [role=tab], [tabindex]')) return;" in text

def test_arrows_move_between_the_mail_and_tasks_tabs():
    text = _next()
    block = text[text.index("querySelectorAll('.tabs [role=tab]')"):][:600]
    assert "ArrowRight" in block and "ArrowLeft" in block and "tabIndex" in block

def test_a_skip_link_leads_to_the_message_box():
    text = _next()
    assert '<a class="skip" href="#ask-input">Skip to the message box</a>' in text
```

- [ ] Run: FAIL. In the document `keydown` handler, after the Settings branch, add the two returns (the mail-pane Esc
  branch stays above them). Roving `tabindex` and arrows on the two tabs. Skip link first in `<body>`, visible only
  when focused; on a phone it clicks the dock's Chat button, then focuses. Run: PASS. Commit.

### Task 4: Check in the browser

- [ ] Harness on port 8766 (temporary data). At 1440x900 and 375x812, light and dark: each gap, plus a command
  approval card, the mail pane and First look with `?demo`, Tab order and visible focus, no sideways scroll.
- [ ] Record anything not checked for the PR.

### Task 5: Swap (ONLY after the owner's yes)

**Files:** Modify `phase1/server.py` (routes), `phase1/hud/index.html` (`loadFonts`), `phase1/tests/test_hud_next.py`,
`README.md`, `phase1/README.md`, `docs/PLAN.md` (6.2, 1.6), the design's status line; Create `changelog.d/feat-hud-swap.md`

- [ ] Replace `test_server_serves_next_on_slash_next_and_index_on_slash` with tests that: `/` and `/next` return
  `HUD_NEXT`, `/classic` returns `HUD_PAGE`; and `index.html` contains neither `fonts.googleapis` nor `fonts.gstatic`.
- [ ] Run: FAIL. Change the routes; remove `FONTS_URL` and `loadFonts` from `index.html` (so `/classic` loads nothing
  from the web either). Run: PASS.
- [ ] Docs and change note; full suite; commit; open the PR (not merged).

If the answer is no: skip Task 5 except the docs and change note, and say 6.2's swap and 1.6 stay open.
