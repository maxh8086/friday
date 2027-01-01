# Picked reminders (local model actions, stage 2) Implementation Plan

**Status:** built in v0.2.76. Checked against the code on 31 December 2026. Ticked boxes mean the deliverable is in the merged code; on 31 December 2026 the new test file was run against the code from just before its feature, and failed there (whether it was seen to fail at the time is not recorded).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** reminders can be asked in other words, and every new reminder is read back and stored only on yes.

**Architecture:** `reminders.py` stops storing new reminders itself: it returns a `Draft` that `server.py` puts in a yes/no question. When the fixed rules cannot read one, or none matches, the local picker (`intent.py`) returns the user's words and a simple English time, and code turns that into a `Draft`.

**Tech Stack:** Python, pytest, llama-server tool calling.

**Spec:** `docs/design/archive/2026-12-29-local-model-actions-design.md`, section "Stage 2: reminders".

## Global Constraints

- Branch `feat/v0.2.72-picked-reminders`; version `0.2.72`; one pull request. If `main` has moved past 0.2.71, take the next free number.
- Tests, from `phase1\`: `..\..\..\..\phase1\.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` (the venv is in the main checkout).
- No new dependency. No weekdays or dates.
- Every new reminder asked by voice or typing is stored only after yes. Timers and the mail Remind button stay immediate.
- When the picker cannot run, wordings the fixed rules cannot read get today's refusal.
- Missing-details line, exactly: `What should I remind you, and when? Say it in one sentence, with a time today or tomorrow, or in minutes or hours.`
- English question: `Set a reminder at 6:00 pm today: paani peena. Yes or no?`; with no words: `Set a reminder at 6:00 pm today. Yes or no?`
- Keep each file's line endings.

## Review Focus

- "remind me to do the dishes": "do" is also Hindi 2 and must not count as a time (Task 1).
- Devanagari words with vowel marks must pass the words check (Task 1).
- A yes that arrives after the reminder's time has passed stores nothing and says so (Task 2).
- A second reminder asked while a question is open: the first is dropped, only the second can be confirmed (Task 2).
- The question is logged as it was said, not as "Asked before searching the web." (Task 2).

---

### Task 1: Read a model's reminder safely

**Files:**
- Modify: `phase1/reminders.py`
- Create: `phase1/tests/test_reminder_draft.py`

**Interfaces:**
- Produces: `Draft` (frozen dataclass: `text: str`, `due: float`; text `"reminder"` when there are no words)
- Produces: `draft_from(what: str, when: str, said: str, now: float | None = None) -> Draft | None`. Pure: stores nothing.

Rules:
- `when`, whole string, case-insensitive: `in <n> minutes|hours` or `[today |tomorrow ]at <clock>`, using `DUR`/`CLOCK`, `_dur_minutes` and `_resolve_clock`. Past time, zero, or more than 365 days ahead: `None`.
- `said` must hold a digit, a number word, `noon` or `midnight`. Number words: `NUMW`, the `HI_NUM` words, and `dedh dhai sava paune gyarah baarah barah डेढ़ ढाई सवा पौने ग्यारह बारह`. `do` and `das` count only when followed by `baje`, `bje`, `minute(s)`, `ghante` or `ghanta`.
- Every word of `what` is in `said` (casefolded; a Devanagari word keeps its vowel marks, as in `websearch.answer_kind`). `HI_CMD` and `HI_FILLER` matches are removed from `what` before `_task_text`.

- [x] **Step 1: Write the failing tests**

```python
NOW = datetime(2026, 12, 29, 14, 5).timestamp()
def at(h, m=0, day=29): return datetime(2026, 12, day, h, m).timestamp()

@pytest.mark.parametrize("what, when, said, expected", [
    ("paani peene", "at 6", "mujhe 6 baje paani peene ka yaad dilana", ("paani peene", at(18))),
    ("दवा लेने", "tomorrow at 9 am", "कल सुबह नौ बजे दवा लेने की याद दिलाना", ("दवा लेने", at(9, day=30))),
    ("call the bank", "in 20 minutes", "nudge me in 20 minutes to call the bank", ("call the bank", at(14, 25))),
    ("", "at 6 pm", "shaam 6 baje yaad dilana", ("reminder", at(18))),
])
def test_a_good_reply_becomes_a_draft(what, when, said, expected):
    d = reminders.draft_from(what, when, said, NOW)
    assert (d.text, d.due) == expected
    assert reminders._load() == []

@pytest.mark.parametrize("what, when, said", [
    ("chai", "now", "6 baje chai"),
    ("chai", "on monday at 6", "monday 6 baje chai"),
    ("chai", "today at 9 am", "9 baje chai"),                       # passed
    ("chai", "in 9000 hours", "9000 ghante baad chai"),             # over a year
    ("chai", "at 6 pm", "chai ka yaad dilana"),                     # no number: the model invented it
    ("the dishes", "at 6 pm", "remind me to do the dishes"),        # "do" is not 2 here
    ("call the doctor", "at 6", "6 baje chai"),                     # words not said
])
def test_a_bad_reply_is_refused(what, when, said):
    assert reminders.draft_from(what, when, said, NOW) is None
```

Use the store fixture from `test_reminders.py` so no real file is touched.

- [x] **Step 2:** run `pytest tests\test_reminder_draft.py`. Expected: FAIL, no attribute `draft_from`.
- [x] **Step 3:** implement `Draft` and `draft_from`.
- [x] **Step 4:** run again. Expected: PASS; then the whole suite passes.
- [x] **Step 5:** commit `feat: read a reminder from the model's words and time`.

### Task 2: Confirm every new reminder

**Files:**
- Modify: `phase1/reminders.py`, `phase1/server.py`, `phase1/hindi_replies.py`
- Test: `phase1/tests/test_reminders.py`, `test_hindi_reminder.py`, `test_calendar_sync.py`; create `phase1/tests/test_reminder_confirm.py`

**Interfaces:**
- Consumes: `Draft`
- Produces: `handle(text, now=None, hindi=False) -> str | Draft | None`: a readable new reminder returns a `Draft` and stores nothing; timers, list, cancel and "already passed" return `str` as today.
- Produces: `class Unread(str)`: today's refusal, returned only for a **new reminder** (`REMIND` or `HINDI_COMMAND`, not alarm or timer) the rules cannot read.
- Produces: `question(draft, hindi=False, now=None) -> str`; `confirm(draft, hindi=False, now=None) -> str` (stores, and returns the reply `_store` gives today; if `draft.due <= now`, stores nothing and returns `That time has passed, so I didn't set it.`)
- Produces: `Friday._ask_reminder(draft, said, hindi) -> tuple[str, int]` (question, ask id); ask payload `{"kind": "reminder", "draft": draft, "hindi": hindi, ...}` built like `portfolio_confirm`, through `_with_print`.

Server rules:
- `_answer_ask` gets a `"reminder"` branch: yes → `confirm`, then `wake_calendar()`; no → `Not set.`. It returns the instant route label. Without this branch a yes falls into the Claude branch.
- The answer turn is `tier 1`, `store_engine "instant"`, not private.
- The request log records the question text, not `Asked before searching the web.`.
- Hindi lines go in `hindi_replies`: question `आज 6:00 pm पर reminder लगाऊँ: paani peena. हाँ या नहीं?` (`कल` for tomorrow, no `: …` when there are no words), plus Hindi forms of set, not set and passed.

- [x] **Step 1: Write the failing tests** in `test_reminder_confirm.py`, with the `env`, `ask`, `friday_lines` helpers `test_intent.py` imports:

```python
def test_a_new_reminder_asks_first_and_stores_nothing(env):
    ask(env, "remind me to call the bank in 20 minutes")
    assert friday_lines(env)[-1].startswith("Set a reminder at ")
    assert friday_lines(env)[-1].endswith(": call the bank. Yes or no?")
    assert reminders._load() == []

def test_yes_stores_it(env):
    ask(env, "remind me to call the bank in 20 minutes"); ask(env, "yes")
    assert [r["text"] for r in reminders._load()] == ["call the bank"]

@pytest.mark.parametrize("reply", ["no", "nahi"])
def test_no_stores_nothing(env, reply): ...          # line "Not set.", store empty

def test_a_second_request_replaces_the_first(env): ...   # tea, then milk, then yes: only "milk" stored
def test_a_late_yes_stores_nothing(env): ...             # confirm(Draft("x", now - 1)) returns the passed line
def test_a_timer_is_still_immediate(env): ...            # "set a timer for 10 minutes": stored, no "Yes or no?"
def test_hindi_request_gets_a_hindi_question_and_reply(env): ...   # "10 minute baad chai yaad dilana", "haan"
def test_the_question_is_logged_as_said(env, monkeypatch): ...     # capture Friday.log: its reply arg ends "Yes or no?"
```

- [x] **Step 2:** run them. Expected: FAIL (stored at once, no question).
- [x] **Step 3:** implement. Then update old tests that expect a reminder stored by `handle`: in `test_reminders.py` make the `reply()` helper call `confirm(draft, now=now)` when `handle` returns a `Draft`, and route the direct `handle("remind me ...")` calls through it. Do the same in the other two files. No assertion on reply text changes.
- [x] **Step 4:** whole suite passes.
- [x] **Step 5:** commit `feat: every new reminder is confirmed before it is stored`.

### Task 3: Ask the picker

**Files:**
- Modify: `phase1/intent.py`, `phase1/server.py`, `phase1/turnlog.py`
- Test: `phase1/tests/test_intent.py`

**Interfaces:**
- Consumes: `Draft`, `draft_from`, `Unread`, `_ask_reminder`
- Produces: `intent.pick` returns `("set_reminder", {"what": str, "when": str})`; a missing or non-string value becomes `""`.

Rules:
- Add the `set_reminder(what, when)` tool; add it to `TOOL_NAMES` and `turnlog.TOOLS`.
- In `SYSTEM`, remove "and requests to set a new reminder" from the no-tool list and add: `If the user asks to be reminded of something, call set_reminder. Copy "what" from the user's words in the same script. Write "when" in simple English as one of: in N minutes, in N hours, at H, today at H, tomorrow at H; add am or pm only when the user's words say which. Timers and alarms get no tool.`
- `server.handle`, way in 1: `handle` returned `Unread` and `settings.understand_wordings()` → `intent.pick`; on `set_reminder`, `draft_from(what, when, text)` → ask, or the missing-details line. Any other outcome keeps the `Unread` text. Set `pick_outcome`.
- Way in 2: the unmatched path treats `set_reminder` the same way; `last_question` is restored as for other picked actions.

- [x] **Step 1: Write the failing tests** (use `pick_returns`):

```python
def test_set_reminder_is_picked(fake_llama): ...       # chat("set_reminder", {"what": "chai", "when": "at 6"})
def test_a_hinglish_clock_time_is_asked_then_stored(env, no_model, monkeypatch):
    pick_returns(monkeypatch, "set_reminder", {"what": "paani peene", "when": "at 6"})
    ask(env, "mujhe 6 baje paani peene ka yaad dilana")
    assert reminders._load() == [] and "paani peene" in friday_lines(env)[-1]
    ask(env, "haan")
    assert [r["text"] for r in reminders._load()] == ["paani peene"]

def test_an_unmatched_wording_is_asked_too(env, ...): ...   # "nudge me at 5 to call the bank"
def test_an_untrustworthy_reply_gets_the_missing_line(env, ...): ...   # when "now": exact line, store empty
@pytest.mark.parametrize("outcome", ["none", "skipped"])
def test_without_a_pick_the_refusal_is_as_today(env, ...): ...   # starts "I couldn't set that."
def test_setting_off_never_calls_the_picker(env, ...): ...
def test_a_readable_wording_never_calls_the_picker(env, ...): ...
```

Update the existing `SYSTEM` and `TOOL_NAMES` expectations.

- [x] **Step 2:** run. Expected: FAIL.
- [x] **Step 3:** implement.
- [x] **Step 4:** whole suite passes.
- [x] **Step 5:** commit `feat: the local model sets reminders asked in other words`.

### Task 4: Score on the real model, document, release

**Files:**
- Modify: `phase1/tests/e2e/score_intent.py`, `CHANGELOG.md`, `README.md`, `docs/PLAN.md`, the spec, `phase1/turnlog.py` (`VERSION`) and the three tests that assert it

- [x] **Step 1:** in `score_intent.py`, move the two reminder phrases out of `NONE` and add `REMINDERS`: at least 30 `(phrase, expected_text_words, expected_due)` rows in English, Hindi and Hinglish, with a fixed `now`. A row is right only when the tool is `set_reminder`, `draft_from` returns the expected time, and the text holds the expected words. Count them separately; exit 1 under 90%.
- [x] **Step 2:** run it with llama-server and Gemma loaded. Expected: stage 1 at least 90% with no "nothing" phrase triggering, reminders at least 90%. If it cannot run or misses the bar, stop and report the output; do not merge.
- [x] **Step 3:** version, CHANGELOG, PLAN item 1.2 (stage 2 built), spec status, and the README line "A reminder request never reaches a model": now the local model may read one the rules cannot, and every new reminder asks yes or no.
- [x] **Step 4:** whole suite passes.
- [x] **Step 5:** commit, push, open the pull request. Merging needs the owner's yes.
