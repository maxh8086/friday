"""
The to-do list on the Friday calendar: calendar_sync.py pushes each open line as an all-day event and pulls the all-day
events back (Task 2), and the server wakes the sync when the list changes (Task 5). Google is the Calendar fake of
test_calendar_sync.py; nothing reaches the network.
"""

import asyncio
import contextlib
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
import reminders        # noqa: E402
import server           # noqa: E402
import tasks            # noqa: E402
from google_fakes import connect, install   # noqa: E402
from test_calendar_sync import BASE, CAL, NOW, UNREACHABLE, Calendar   # noqa: E402
from test_listening import env              # noqa: E402  (the real server.Friday, heavy parts replaced)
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
# Task 5: the server wakes the sync when the list changes, and sends panels when a sync changed it
# ---------------------------------------------------------------------------
class Spy:
    def __init__(self):
        self.calls = 0

    def __call__(self):
        self.calls += 1


def test_a_voice_add_a_voice_tick_and_a_hud_box_each_call_on_change(monkeypatch):
    import router
    spy = Spy()
    monkeypatch.setattr(memory, "on_change", spy)
    write_list("Call the bank")
    router.route("add a task buy milk")
    assert spy.calls == 1
    router.route("tick off call the bank")
    assert spy.calls == 2
    memory.toggle_directive(0)                 # what a HUD box sends
    assert spy.calls == 3


def test_the_sync_does_not_call_on_change(cal, monkeypatch):
    spy = Spy()
    monkeypatch.setattr(memory, "on_change", spy)
    write_list("Call the bank")
    cal.add_event("phone4", summary="Dentist")
    sync()
    sync()
    assert open_texts() == ["Call the bank", "Dentist"]
    assert spy.calls == 0


def test_the_server_wakes_the_calendar_on_list_changes(env):
    assert memory.on_change == env.j.wake_calendar


def _loop_friday():
    friday = server.Friday.__new__(server.Friday)
    friday.calendar_wake = asyncio.Event()
    friday.sent = []

    async def send(message):
        friday.sent.append(message)

    friday.send = send
    return friday


async def _one_wake(friday):
    task = asyncio.create_task(friday.calendar_sync_loop())
    friday.calendar_wake.set()
    await asyncio.sleep(0.2)                   # the fake sync runs in a thread
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


def test_a_sync_that_changed_the_list_sends_new_panels(monkeypatch):
    friday = _loop_friday()

    def sync_adds_a_line(now=None):
        write_list("Call the bank", "Dentist")
        return "ok"

    monkeypatch.setattr(calendar_sync, "sync", sync_adds_a_line)
    asyncio.run(_one_wake(friday))
    assert [m["type"] for m in friday.sent] == ["panels"]
    assert [d["text"] for d in friday.sent[0]["data"]["directives"]] == ["Call the bank", "Dentist"]


def test_a_sync_that_changed_nothing_sends_no_panels(monkeypatch):
    friday = _loop_friday()
    write_list("Call the bank")
    monkeypatch.setattr(calendar_sync, "sync", lambda now=None: "ok")
    asyncio.run(_one_wake(friday))
    assert friday.sent == []


# ---------------------------------------------------------------------------
# Review fixes
# ---------------------------------------------------------------------------
def test_a_phone_event_naming_a_medicine_is_kept_across_syncs(cal):
    write_list("Call the bank")           # the list must exist: a missing list changes nothing
    cal.add_event("phone5", summary="take BP medicine")
    sync()
    sync()
    assert "phone5" in cal.store()
    assert cal.deleted == []
    assert open_texts() == ["Call the bank", "take BP medicine"]


def test_a_phone_event_equal_to_a_starter_example_is_kept_across_syncs(cal):
    write_list("Call the bank")
    cal.add_event("phone6", summary=memory.STARTER_TASKS[0])
    sync()
    sync()
    assert "phone6" in cal.store()
    assert cal.deleted == []
    assert open_texts() == ["Call the bank", memory.STARTER_TASKS[0]]


def test_a_long_or_double_spaced_line_is_not_rewritten_by_the_pull(cal):
    raw = "Call  the   bank " + "x" * 250
    write_list(raw)
    sync()
    sync()
    assert open_texts() == [raw.strip()]
    [body] = task_events(cal).values()
    assert body["summary"] == calendar_sync._title(raw)


def test_a_title_renamed_on_google_is_added_to_foreign(cal):
    write_list("Call the bank")
    sync()
    [event_id] = task_events(cal)
    cal.store()[event_id]["summary"] = "Call the bank now"
    sync()
    assert open_texts() == ["Call the bank now"]
    assert "Call the bank now" in tasks.foreign_texts()


def test_a_failing_task_insert_still_syncs_the_reminders(cal, monkeypatch):
    write_list("Call the bank")
    reminders.add("call mum", NOW + 3600)
    real_write = google_auth.calendar_write

    def refuse_task_inserts(method, url, payload=None):
        if method == "POST" and payload and "date" in payload.get("start", {}):
            raise google_auth.GoogleError("refused", status=400)
        return real_write(method, url, payload)

    monkeypatch.setattr(google_auth, "calendar_write", refuse_task_inserts)
    assert sync() == "error"
    reminder_events = [b for b in cal.store().values() if "dateTime" in b["start"]]
    assert len(reminder_events) == 1
    assert [item["synced"] for item in reminders._load()] == [True]
