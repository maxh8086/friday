"""
The to-do list on the Friday calendar: calendar_sync.py pushes each open line as an all-day event and pulls the all-day
events back (Task 2), and the server wakes the sync when the list changes (Task 5). Google is the Calendar fake of
test_calendar_sync.py; nothing reaches the network.
"""

import asyncio
import logging
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import calendar_state   # noqa: E402
import calendar_sync    # noqa: E402
import google_auth      # noqa: E402
import memory           # noqa: E402
import tasks            # noqa: E402
from google_fakes import connect, install   # noqa: E402
from test_calendar_sync import BASE, CAL, NOW, UNREACHABLE, Calendar   # noqa: E402
from test_tasks import write_list           # noqa: E402

DAY = date.fromtimestamp(NOW)
DAY_TEXT = DAY.isoformat()


@pytest.fixture
def cal(tmp_path, monkeypatch):
    monkeypatch.setattr(calendar_state, "STATE", tmp_path / "sync" / "reminders_sync.json")
    connect()
    fake = install(monkeypatch)
    calendar = Calendar(fake)
    calendar.list_pages = [[{"id": CAL, "description": "Reminders from Friday. " + calendar_sync.MARKER,
                             "accessRole": "owner"}]]
    yield calendar


def sync(now=NOW):
    return calendar_sync.sync(now)


def open_texts():
    return [d["text"] for d in memory.directives() if not d["done"]]


def task_events(calendar):
    return {event_id: body for event_id, body in calendar.store().items()
            if (body.get("extendedProperties") or {}).get("private", {}).get("friday") == "task"}


def tick_first():
    memory.toggle_directive(0)


# ---------------------------------------------------------------------------
# Push
# ---------------------------------------------------------------------------
def test_an_open_line_becomes_an_all_day_event_on_its_day(cal):
    write_list("Call the bank")
    assert sync() == "ok"
    [(event_id, body)] = task_events(cal).items()
    assert body["summary"] == "Call the bank"
    assert body["start"] == {"date": DAY_TEXT}
    assert body["end"] == {"date": (DAY + timedelta(days=1)).isoformat()}
    assert body["reminders"] == {"useDefault": False, "overrides": []}
    assert body["id"] == event_id
    assert tasks.load()["items"][0]["synced"] is True


def test_ticking_a_line_deletes_its_event(cal):
    write_list("Call the bank")
    sync()
    [event_id] = task_events(cal)
    write_list(("Call the bank", True))
    sync()
    assert task_events(cal) == {}
    assert event_id in cal.deleted


def test_a_tick_and_untick_pushes_a_new_event_id(cal):
    write_list("Call the bank")
    sync()
    [old_id] = task_events(cal)
    write_list(("Call the bank", True))
    sync()
    write_list("Call the bank")
    sync()
    [new_id] = task_events(cal)
    assert new_id != old_id
    assert old_id in cal.deleted


def test_an_offline_add_is_sent_later(cal):
    write_list("Buy milk")
    cal.insert_error = UNREACHABLE
    assert sync() == "error"
    assert task_events(cal) == {}
    cal.insert_error = None
    assert sync() == "ok"
    assert [b["summary"] for b in task_events(cal).values()] == ["Buy milk"]


# ---------------------------------------------------------------------------
# Pull
# ---------------------------------------------------------------------------
def test_an_event_deleted_on_the_phone_ticks_the_line(cal):
    write_list("Call the bank")
    sync()
    cal.store().clear()
    sync()
    assert open_texts() == []
    assert [d["text"] for d in memory.directives()] == ["Call the bank"]


def test_an_all_day_event_made_on_the_phone_is_added_to_the_list(cal):
    write_list("Call the bank")
    cal.add_event("phone1", summary="Dentist")
    sync()
    assert open_texts() == ["Call the bank", "Dentist"]
    assert "Dentist" in tasks.foreign_texts()
    sync()                                                  # a second sync does not add it again
    assert open_texts() == ["Call the bank", "Dentist"]
    assert "phone1" in cal.store()


def test_renaming_on_the_phone_rewrites_the_line(cal):
    write_list("Call the bank")
    sync()
    [event_id] = task_events(cal)
    cal.store()[event_id]["summary"] = "Call the bank today"
    sync()
    assert open_texts() == ["Call the bank today"]
    assert tasks.load()["items"][0]["text"] == "Call the bank today"


def test_the_same_words_on_two_sides_make_one_task(cal):
    write_list("Buy milk")
    cal.add_event("phone2", summary="Buy milk")
    sync()
    assert open_texts() == ["Buy milk"]
    assert set(cal.store()) == {"phone2"}                   # the phone's event is the task: nothing pushed
    assert [item["id"] for item in tasks.load()["items"]] == ["phone2"]
    assert "Buy milk" not in tasks.foreign_texts()


def test_an_old_task_stays_pending(cal):
    write_list("Old thing")
    tasks.save({"items": [{"id": "old1", "text": "Old thing", "date": "2025-01-01", "synced": True}], "foreign": []})
    sync()
    assert open_texts() == ["Old thing"]


def test_recurring_and_timed_events_are_not_tasks(cal):
    cal.add_event("rec1", summary="Standup", recurringEventId="series1")
    cal.add_event("timed1", start=NOW, summary="Meeting")
    sync()
    assert open_texts() == []


# ---------------------------------------------------------------------------
# Failures and the Review Focus
# ---------------------------------------------------------------------------
def test_a_failing_later_page_changes_nothing(cal):
    write_list("Call the bank")
    sync()
    cal.add_event("phone3", summary="Dentist")
    before = memory.DIRECTIVES.read_text(encoding="utf-8")
    cal.second_page_status = 500
    with pytest.raises(google_auth.GoogleError):
        calendar_sync._pull_tasks(CAL, NOW)
    assert memory.DIRECTIVES.read_text(encoding="utf-8") == before
    assert "phone3" in cal.store()


def test_a_missing_list_deletes_nothing_and_changes_no_line(cal):
    write_list("Call the bank")
    sync()
    [event_id] = task_events(cal)
    memory.DIRECTIVES.unlink()
    assert sync() == "ok"
    assert event_id in cal.store()
    assert cal.deleted == []
    assert not memory.DIRECTIVES.exists()


def test_a_forgotten_calendar_ticks_nothing(cal):
    write_list("Call the bank")
    sync()
    cal.gone.add(CAL)
    assert sync() == "ok"
    assert open_texts() == ["Call the bank"]
    assert all(not item["synced"] for item in tasks.load()["items"])


def test_a_different_calendar_found_gets_the_open_lines_and_ticks_nothing(cal):
    write_list("Call the bank")
    sync()
    other = "other-friday@group.calendar.google.com"
    cal.list_pages = [[{"id": other, "description": "Reminders from Friday. " + calendar_sync.MARKER,
                        "accessRole": "owner"}]]
    calendar_state.update(lambda state: state.update(calendar_id=""))
    assert sync() == "ok"
    assert open_texts() == ["Call the bank"]
    assert len(cal.store(other)) == 1


def test_a_tick_during_the_read_is_kept_and_its_event_deleted(cal, monkeypatch):
    write_list("Call the bank")
    sync()
    [event_id] = task_events(cal)
    real_apply = tasks.apply_google

    def tick_then_apply(*args, **kwargs):
        tick_first()                     # a voice tick lands between the read and the apply
        return real_apply(*args, **kwargs)

    monkeypatch.setattr(tasks, "apply_google", tick_then_apply)
    sync()
    assert open_texts() == []
    assert [d["text"] for d in memory.directives()] == ["Call the bank"]
    assert event_id in cal.deleted
    assert task_events(cal) == {}


def test_no_sign_in_means_no_calls_and_no_state():
    write_list("Call the bank")           # no fixture signs in: any call to Google would fail the test (conftest)
    assert calendar_sync.sync(NOW) == "off"
    assert not tasks.STATE.exists()
    assert open_texts() == ["Call the bank"]


def test_no_task_words_are_logged(cal, caplog):
    write_list("Secret plan words")
    cal.insert_error = RuntimeError("boom")
    with caplog.at_level(logging.WARNING, logger="friday"):
        assert calendar_sync.sync(NOW) == "error"
    assert "Secret plan words" not in caplog.text
    assert "RuntimeError" in caplog.text


# ---------------------------------------------------------------------------
# Task 5: the server's wake-up (see the section at the end of this file)
# ---------------------------------------------------------------------------
