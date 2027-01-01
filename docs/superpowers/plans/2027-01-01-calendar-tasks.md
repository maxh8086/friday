# Tasks as All-Day Events Implementation Plan (PLAN 2.1)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.
> Steps use checkbox (`- [ ]`) syntax for tracking.

**Status:** approved by the owner 2027-01-01 and built; not tried on a real Google account or phone.

**Goal:** Friday's to-do list is copied to the Friday calendar as all-day events, so the phone and other PCs see it,
add to it and finish from it.

**Architecture:** `data\vault\directives.md` stays the working list (it works offline and can be edited by hand). A new
`phase1\tasks.py` keeps a side file, `data\tasks_sync.json`, that links each open line to one event. Each sync compares
the two, then `calendar_sync.py` pushes and pulls with the calls it already has.

**Tech Stack:** Python, pytest, the existing fake Google (`tests\google_fakes.py`). No new package, no new permission.

**Spec:** `docs/design/2026-12-29-friday-device-sync-design.md` section 7.

## Where the design and the code differ

| Design §7 says | The code today | This plan |
|---|---|---|
| "A task is an all-day event" (no word on an existing list) | a to-do list already exists: "add a task", "tick off", "what's on my list", HUD boxes | that list **is** the tasks; no second list |
| on its day, today if none is given | a to-do line has no date | the day is kept in the side file; "today", "tomorrow", "day after tomorrow" and "on <weekday>" are read |
| done: deleted | done: the line is ticked `[x]` | the line is ticked as today, and the event is deleted |
| reminders built this way | `_pull` ignores all-day events | all-day events are read by a second request |
| says nothing on models | open tasks go into the model context, Claude included | tasks that **came from Google** are left out of it |

## Global Constraints

- Friday writes only to the calendar named "Friday"; `google_auth.py` is not changed (POST and DELETE already allowed).
- Without a Google sign-in, and on a Work PC, the list works exactly as today and nothing is called.
- A line naming a medicine (`medicines.names_medicine`) never goes to the calendar.
- The two untouched starter examples (`memory.STARTER_TASKS`, `OLD_STARTER_TASKS`) are not copied.
- Only the Google status or exception type is logged, never a task's words.
- Tests first; tests fake Google; no personal data in the repo; no version or `CHANGELOG.md` edit.

## Review Focus

1. `directives.md` missing or unreadable during a sync: no event is deleted and no line is changed.
2. The Friday calendar deleted, or a different one found: no line is ticked; the open ones are sent to the new one.
3. A later page of the Google read fails: no line is ticked or added.
4. A line ticked and unticked again: the new event has a **new** id (Google refuses a deleted id with 409, which
   `_push` would read as "already there").
5. A repeating all-day event (a birthday typed into the Friday calendar): ignored, not turned into many tasks.

---

### Task 1: The link between the list and the events

**Files:** create `phase1\tasks.py`, `phase1\tests\test_tasks.py`; modify `phase1\memory.py`, `phase1\tests\conftest.py`
(redirect `tasks.STATE`, if data files are redirected there).

**Interfaces (produces):**
- Side file: `{"items": [{"id": str, "text": str, "date": "YYYY-MM-DD", "synced": bool}], "foreign": [str]}`
- `tasks.STATE: Path` (`data\tasks_sync.json`), `tasks.load() -> dict`, `tasks.save(state) -> None`
- `tasks.reconcile(today: date) -> list[str]`: makes `items` match the open lines and returns the ids of synced events
  that must now be deleted. A new line gets `uuid4().hex` and `today`; a ticked, removed or reworded line loses its item.
- `tasks.set_date(text: str, day: date) -> None`
- `memory.directives_lock` (an `RLock` held by `add_directive`, `toggle_directive`, `complete_directive`)

- [ ] **Step 1:** write failing tests: `test_a_new_open_line_gets_an_id_dated_today`,
  `test_a_ticked_line_returns_its_synced_id_for_deletion`, `test_unticking_gives_a_new_id`,
  `test_two_lines_with_the_same_words_get_two_items`, `test_starter_examples_and_medicine_lines_are_left_out`,
  `test_a_missing_list_file_changes_nothing`, `test_a_damaged_side_file_starts_empty`.
- [ ] **Step 2:** `.venv\Scripts\python.exe -m pytest tests/test_tasks.py -q -p no:cacheprovider` fails.
- [ ] **Step 3:** implement (load, save and damaged-file handling as in `calendar_state.py`).
- [ ] **Step 4:** the tests pass. **Step 5:** commit.

### Task 2: Push and pull

**Files:** modify `phase1\calendar_sync.py`; create `phase1\tests\test_calendar_tasks.py` (reuse the `Calendar` fake of
`test_calendar_sync.py`).

**Interfaces:** consumes Task 1. Produces `_push_tasks(cal)`, `_pull_tasks(cal, now)`, `TASK_PAST_SECONDS = 365 * 86400`.

Order inside `_sync`: reconcile (ids to delete go into `calendar_state`'s `delete` list), send deletes, **pull tasks**,
reconcile, push tasks, then the reminders as today. Pulling first lets a line already typed here adopt an event with the
same words instead of making a second one.

Pushed event: `{"id", "summary": _title(text), "start": {"date": d}, "end": {"date": d + 1 day},
"reminders": {"useDefault": False, "overrides": []}, "extendedProperties": {"private": {"friday": "task"}}}`.

Pull: events with `start.date` and no `recurringEventId`, from `now - TASK_PAST_SECONDS` to `now + TASK_PAST_SECONDS`.
Unknown id not queued for deletion: adopt an unsynced item with the same words, else add the line and record its words
in `foreign`. Known id: a new title rewrites the line, a new date updates the item. Synced item dated inside the range
whose event is gone: the line is ticked.

- [ ] **Step 1:** failing tests: `test_an_open_line_becomes_an_all_day_event_on_its_day`,
  `test_ticking_a_line_deletes_its_event`, `test_an_event_deleted_on_the_phone_ticks_the_line`,
  `test_an_all_day_event_made_on_the_phone_is_added_to_the_list`, `test_renaming_on_the_phone_rewrites_the_line`,
  `test_the_same_words_on_two_sides_make_one_task`, `test_an_old_task_stays_pending`,
  `test_recurring_and_timed_events_are_not_tasks`, `test_offline_add_is_sent_later`,
  `test_a_forgotten_calendar_ticks_nothing`, `test_a_failing_later_page_changes_nothing`,
  `test_no_sign_in_means_no_calls`, `test_no_task_words_are_logged`.
- [ ] **Step 2:** they fail. **Step 3:** implement; `_clear_synced` also clears the items' `synced`.
- [ ] **Step 4:** new tests and `test_calendar_sync.py` pass. **Step 5:** commit.

### Task 3: The day words

**Files:** modify `phase1\router.py` (`add_task`), `phase1\tests\test_router.py`.

A day phrase at the **end** of the task only: `today`, `tomorrow`, `day after tomorrow`, `on <weekday>` (the next such
day, never today). It is removed from the words and passed to `tasks.set_date`. Reply: "Added to your list for
tomorrow: Call the bank." (today: the reply stays as it is). Anything else ("on 5 January", "next Monday") stays in the
words and the task is dated today.

- [ ] Failing tests for each phrase, for "prepare for Monday" and "read tomorrow's notes" (unchanged words), and for
  "add tomorrow to my list" (words kept, no empty task). Then implement, pass, commit.

### Task 4: Tasks from Google stay out of the model context

**Files:** modify `phase1\memory.py` (`context`), `phase1\tests\test_tasks.py`.

- [ ] Failing test `test_context_leaves_out_tasks_that_came_from_google` (also after untick). Then filter the open
  tasks by the side file's `foreign`, pass, commit. They are still shown, listed and ticked off like any other.

### Task 5: The server

**Files:** modify `phase1\memory.py`, `phase1\server.py`, `phase1\tests\test_calendar_tasks.py`.

- [ ] Failing tests: a voice add, a voice tick-off and a HUD box each call `wake_calendar()`; a sync that changed the
  list sends new `panels`. Implement with `memory.on_change: Callable[[], None] | None`, called by the user functions
  only (not by the sync), and a before/after compare in `calendar_sync_loop`. Pass, commit.

### Task 6: Documents and the pull request

**Files:** `docs\PLAN.md` (2.1 built; 0.3 still open), the design's status line, `phase1\README.md`, create
`changelog.d\feat-calendar-tasks.md`.

- [ ] Full suite from `phase1\`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` passes.
- [ ] Commit, push, open the pull request. Not merged.

## Not covered

- Never tried against real Google or a phone (check 0.3, and after it a task seen on the phone).
- No Hindi "add a task": there is none today.
- The privacy page on `gh-pages` names reminder events only; it needs a line on tasks before this is released.
