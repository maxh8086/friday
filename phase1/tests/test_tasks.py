"""
The to-do list's link to the Friday calendar (tasks.py): the open lines of data\\vault\\directives.md, the side file
data\\tasks_sync.json, and the context handed to Claude. Nothing here reaches Google; tests use a temporary vault and
a temporary side file (conftest.py).
"""

import json
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import memory   # noqa: E402
import tasks    # noqa: E402

TODAY = date(2027, 1, 1)


def write_list(*lines):
    """The directives file: each argument is (text, done) or a bare text (open)."""
    body = "# Directives\n\n"
    for line in lines:
        text, done = line if isinstance(line, tuple) else (line, False)
        body += f"- [{'x' if done else ' '}] {text}\n"
    memory.DIRECTIVES.parent.mkdir(parents=True, exist_ok=True)
    memory.DIRECTIVES.write_text(body, encoding="utf-8")


def items():
    return tasks.load()["items"]


def mark_synced(event_id="evt-1"):
    state = tasks.load()
    for item in state["items"]:
        item["synced"] = True
    tasks.save(state)


def test_a_new_open_line_gets_an_id_dated_today():
    write_list("Call the bank")
    assert tasks.reconcile(TODAY) == []
    [item] = items()
    assert item["text"] == "Call the bank"
    assert item["date"] == "2027-01-01"
    assert item["synced"] is False
    assert len(item["id"]) == 32          # uuid4().hex


def test_a_ticked_line_returns_its_synced_id_for_deletion():
    write_list("Call the bank")
    tasks.reconcile(TODAY)
    mark_synced()
    event_id = items()[0]["id"]
    write_list(("Call the bank", True))
    assert tasks.reconcile(TODAY) == [event_id]
    assert items() == []


def test_unticking_gives_a_new_id():
    write_list("Call the bank")
    tasks.reconcile(TODAY)
    mark_synced()
    old_id = items()[0]["id"]
    write_list(("Call the bank", True))
    assert tasks.reconcile(TODAY) == [old_id]
    write_list("Call the bank")
    assert tasks.reconcile(TODAY) == []
    [item] = items()
    assert item["id"] != old_id
    assert item["synced"] is False


def test_two_lines_with_the_same_words_get_two_items():
    write_list("Call the bank", "Call the bank")
    tasks.reconcile(TODAY)
    ids = [item["id"] for item in items()]
    assert len(ids) == 2
    assert ids[0] != ids[1]


def test_starter_examples_and_medicine_lines_are_left_out():
    write_list(memory.STARTER_TASKS[0], memory.OLD_STARTER_TASKS[0], "take BP medicine at 9", "Call the bank")
    assert tasks.reconcile(TODAY) == []
    assert [item["text"] for item in items()] == ["Call the bank"]


def test_a_missing_list_file_changes_nothing():
    write_list("Call the bank")
    tasks.reconcile(TODAY)
    mark_synced()
    before = tasks.load()
    memory.DIRECTIVES.unlink()
    assert tasks.reconcile(TODAY) == []
    assert tasks.load() == before


def test_a_damaged_side_file_starts_empty():
    write_list("Call the bank")
    tasks.STATE.parent.mkdir(parents=True, exist_ok=True)
    tasks.STATE.write_text("{ not json", encoding="utf-8")
    assert tasks.load() == {"items": [], "foreign": []}
    assert tasks.reconcile(TODAY) == []
    assert len(items()) == 1


def test_set_date_dates_the_newest_unsynced_line():
    write_list("Call the bank")
    tomorrow = TODAY + timedelta(days=1)
    tasks.set_date("Call the bank", tomorrow)
    assert tasks.reconcile(TODAY) == []
    [item] = items()
    assert item["date"] == tomorrow.isoformat()
    assert item["synced"] is False


def test_context_leaves_out_tasks_that_came_from_google():
    write_list("Call the bank", "Dentist from the phone")
    tasks.reconcile(TODAY)
    state = tasks.load()
    state["foreign"] = ["Dentist from the phone"]
    tasks.save(state)
    context = memory.context(TODAY)
    assert "Call the bank" in context
    assert "Dentist from the phone" not in context


def test_context_leaves_out_a_google_task_after_untick():
    write_list("Dentist from the phone")
    state = tasks.load()
    state["foreign"] = ["Dentist from the phone"]
    tasks.save(state)
    write_list(("Dentist from the phone", True))
    tasks.reconcile(TODAY)
    write_list("Dentist from the phone")
    tasks.reconcile(TODAY)
    assert "Dentist from the phone" not in memory.context(TODAY)
    assert "Dentist from the phone" in [d["text"] for d in memory.directives() if not d["done"]]


def test_context_still_lists_ordinary_tasks_and_the_lock_is_an_rlock():
    write_list("Call the bank")
    assert "Open tasks: Call the bank." in memory.context(TODAY)
    with memory.directives_lock:          # re-entrant: the list functions take it again inside
        memory.add_directive("Buy milk")
    assert [d["text"] for d in memory.directives()] == ["Call the bank", "Buy milk"]


def test_set_date_never_makes_an_ineligible_line_pushable():
    write_list("take BP medicine at 9")
    tasks.set_date("take BP medicine at 9", TODAY + timedelta(days=1))
    tasks.reconcile(TODAY)
    assert tasks.pending() == []
    assert tasks.load()["items"] == []
