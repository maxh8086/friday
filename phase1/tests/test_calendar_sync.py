"""
Copying reminders to the Friday calendar (calendar_sync.py) and its state (calendar_state.py). Google is a fake:
google_fakes.install() answers every call from an in-memory calendar. Nothing reaches the network, and the state file
is redirected to a temporary folder by this module's fixture.
"""

import json
import logging
import sys
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import calendar_state   # noqa: E402
import calendar_sync    # noqa: E402
import google_auth      # noqa: E402
import reminders        # noqa: E402
from google_fakes import connect, install, json_reply   # noqa: E402

NOW = datetime(2026, 12, 28, 12, 0).timestamp()
BASE = "https://www.googleapis.com/calendar/v3"
CAL = "friday-test@group.calendar.google.com"
MARKER = "friday-reminders-v1"
UNREACHABLE = google_auth.GoogleError("I can't reach Google. Check the internet connection.")


def iso(ts):
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


class Calendar:
    """An in-memory Google Calendar behind google_auth.request."""

    def __init__(self, fake):
        self.fake = fake
        self.list_pages = [[]]         # calendarList pages
        self.events = {}               # calendar id -> {event id: body}
        self.gone = set()              # calendar ids that answer 404
        self.second_page_status = None  # events: a 2nd page answers this status
        self.insert_error = None       # an exception raised on an event insert
        self.created = []              # (summary, description) of calendars made
        self.deleted = []              # event ids deleted
        fake.route(BASE, self.dispatch)

    def store(self, cal=CAL):
        return self.events.setdefault(cal, {})

    def dispatch(self, method, url, headers, body=None, timeout=20):
        if method == "POST" and url.endswith("/events") and self.insert_error is not None:
            raise self.insert_error
        parts = urllib.parse.urlsplit(url)
        path = parts.path[len("/calendar/v3"):]
        query = urllib.parse.parse_qs(parts.query)
        if method == "GET" and path == "/users/me/calendarList":
            index = int((query.get("pageToken") or ["0"])[0])
            reply = {"items": self.list_pages[index]}
            if index + 1 < len(self.list_pages):
                reply["nextPageToken"] = str(index + 1)
            return json_reply(reply)
        if method == "POST" and path == "/calendars":
            data = json.loads(body.decode("utf-8"))
            self.created.append((data.get("summary"), data.get("description")))
            self.events.setdefault(CAL, {})
            return json_reply({"id": CAL, "summary": data.get("summary")})
        segments = path.split("/")          # ["", "calendars", cal, "events", event?]
        cal = urllib.parse.unquote(segments[2])
        if cal in self.gone:
            return json_reply({"error": {"code": 404}}, 404)
        if method == "GET" and len(segments) == 4:
            if (query.get("pageToken") or [""])[0]:
                return json_reply({"error": {"code": 500}}, self.second_page_status)
            reply = {"items": list(self.store(cal).values())}
            if self.second_page_status is not None:
                reply["nextPageToken"] = "next"
            return json_reply(reply)
        if method == "POST" and len(segments) == 4:
            event = json.loads(body.decode("utf-8"))
            if event["id"] in self.store(cal):
                return json_reply({"error": {"code": 409}}, 409)
            self.store(cal)[event["id"]] = event
            return json_reply(event)
        if method == "DELETE" and len(segments) == 5:
            event_id = urllib.parse.unquote(segments[4])
            self.deleted.append(event_id)
            if self.store(cal).pop(event_id, None) is None:
                return json_reply({"error": {"code": 404}}, 404)
            return 204, b""
        raise AssertionError(f"unexpected fake call: {method} {url}")

    def add_event(self, event_id, start=None, summary="Call", **extra):
        body = {"id": event_id, "summary": summary, "start": {"dateTime": iso(start)} if start else {"date": "2026-12-28"}}
        body.update(extra)
        self.store()[event_id] = body


@pytest.fixture
def cal(tmp_path, monkeypatch):
    monkeypatch.setattr(calendar_state, "STATE", tmp_path / "sync" / "reminders_sync.json")
    connect()
    fake = install(monkeypatch)
    calendar = Calendar(fake)
    calendar.list_pages = [[{"id": CAL, "description": "Reminders from Friday. " + MARKER, "accessRole": "owner"}]]
    yield calendar


def items():
    return reminders._load()


def put(new_items):
    reminders._save(new_items)


def synced_item(event_id, text, due, **extra):
    item = {"id": event_id, "text": text, "due": int(due), "created": int(NOW), "synced": True}
    item.update(extra)
    return item


def test_finds_the_owned_friday_calendar_across_pages_and_creates_nothing(cal):
    cal.list_pages = [
        [{"id": "other@group.calendar.google.com", "description": MARKER, "accessRole": "reader"}],
        [{"id": CAL, "description": "Reminders from Friday. " + MARKER, "accessRole": "owner"}],
    ]
    assert calendar_sync.sync(NOW) == "ok"
    assert calendar_state.load()["calendar_id"] == CAL
    assert cal.created == []


def test_creates_the_calendar_when_no_owned_marked_one_exists(cal):
    cal.list_pages = [[{"id": "x@group.calendar.google.com", "description": "Friday", "accessRole": "owner"}]]
    assert calendar_sync.sync(NOW) == "ok"
    assert cal.created == [("Friday", "Reminders from Friday. " + MARKER)]
    assert calendar_state.load()["calendar_id"] == CAL


def test_push_sends_the_reminder_with_local_offset_and_five_minutes(cal):
    reminders.add("call the bank", NOW + 600)
    assert calendar_sync.sync(NOW) == "ok"
    event = cal.store()[items()[0]["id"]]
    assert event["summary"] == "call the bank"
    assert event["start"] == {"dateTime": iso(NOW + 600)}
    assert event["end"] == {"dateTime": iso(NOW + 900)}
    assert event["reminders"] == {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]}
    assert event["extendedProperties"] == {"private": {"friday": "reminder"}}
    assert "description" not in event
    assert items()[0]["synced"] is True


def test_a_private_detail_goes_into_the_description_only(cal):
    reminders.add("check a mail", NOW + 600, private="Sam Example: Quarterly figures")
    assert calendar_sync.sync(NOW) == "ok"
    event = cal.store()[items()[0]["id"]]
    assert event["description"] == "Sam Example: Quarterly figures"


def test_a_409_means_the_event_is_already_there_and_the_item_is_marked_synced(cal):
    reminders.add("call the bank", NOW + 600)
    cal.add_event(items()[0]["id"], NOW + 600, summary="call the bank")   # already on the calendar from an earlier push
    assert calendar_sync.sync(NOW) == "ok"
    assert items()[0]["synced"] is True


def test_offline_keeps_the_item_and_a_later_sync_sends_it(cal):
    reminders.add("call the bank", NOW + 600)
    cal.insert_error = UNREACHABLE
    assert calendar_sync.sync(NOW) == "error"
    assert items() and "synced" not in items()[0]
    cal.insert_error = None
    assert calendar_sync.sync(NOW) == "ok"
    assert items()[0]["id"] in cal.store() and items()[0]["synced"] is True


def test_timers_are_never_sent(cal):
    reminders.add(reminders.TIMER_TEXT, NOW + 600)
    assert calendar_sync.sync(NOW) == "ok"
    assert cal.store() == {}
    assert "synced" not in items()[0]


def test_pull_adds_updates_and_removes_and_ignores_all_day_and_cancelled(cal):
    calendar_state.update(lambda s: s.update(calendar_id=CAL))
    put([synced_item("s2", "old", NOW + 3600), synced_item("s3", "gone elsewhere", NOW + 3600),
         synced_item("far", "far away", NOW + calendar_sync.AHEAD_SECONDS + 10 * 86400)])
    cal.add_event("s2", NOW + 7200, summary="new")
    cal.add_event("e1", NOW + 600, summary="  Call\x07 the   bank  ", description="Sam Example: Figures")
    cal.add_event("e2", None, summary="all day")
    cal.add_event("e3", NOW + 900, summary="cancelled one", status="cancelled")
    assert calendar_sync.sync(NOW) == "ok"
    by_id = {i["id"]: i for i in items()}
    assert set(by_id) == {"s2", "e1", "far"}
    assert by_id["s2"]["text"] == "new" and by_id["s2"]["due"] == int(NOW + 7200)
    assert by_id["e1"]["text"] == "Call the bank" and by_id["e1"]["synced"] is True
    assert by_id["e1"]["due"] == int(NOW + 600)
    assert reminders._private_text(by_id["e1"]) == "Sam Example: Figures"
    assert "private" not in by_id["s2"]


def test_an_announced_reminder_is_not_added_again_and_not_deleted(cal):
    reminders.add("call the bank", NOW + 600)
    assert calendar_sync.sync(NOW) == "ok"
    event_id = items()[0]["id"]
    reminders.remove([event_id])
    assert event_id in calendar_state.load()["done"]
    assert calendar_sync.sync(NOW + 700) == "ok"
    assert items() == [] and cal.deleted == []
    assert event_id in cal.store()


def test_cancelling_a_synced_reminder_deletes_its_event(cal):
    reminders.add("call the bank", NOW + 600)
    assert calendar_sync.sync(NOW) == "ok"
    event_id = items()[0]["id"]
    assert reminders.handle("cancel all reminders", now=NOW + 1) == "Cancelled all 1 reminders and timers."
    assert calendar_state.load()["delete"] == [event_id]
    assert calendar_sync.sync(NOW + 2) == "ok"
    assert cal.deleted == [event_id] and event_id not in cal.store()
    assert calendar_state.load()["delete"] == []


def test_an_item_cancelled_while_its_push_was_in_flight_ends_in_delete(cal, monkeypatch):
    reminders.add("call the bank", NOW + 600)
    event_id = items()[0]["id"]
    real_send = cal.dispatch

    def cancel_during_push(method, url, headers, body=None, timeout=20):
        if method == "POST" and url.endswith("/events"):
            reminders.handle("cancel all reminders", now=NOW)   # the user cancels while the insert is in flight
        return real_send(method, url, headers, body, timeout)

    cal.fake.routes = [(prefix, cancel_during_push if prefix == BASE else responder)
                       for prefix, responder in cal.fake.routes]
    assert calendar_sync.sync(NOW) == "ok"
    assert cal.deleted == [event_id] and event_id not in cal.store()
    assert items() == []


def test_a_404_on_the_calendar_forgets_it_and_removes_nothing(cal):
    calendar_state.update(lambda s: s.update(calendar_id=CAL))
    put([synced_item("s2", "kept", NOW + 3600)])
    cal.gone.add(CAL)
    assert calendar_sync.sync(NOW) == "ok"
    assert calendar_state.load()["calendar_id"] == ""
    assert [i["id"] for i in items()] == ["s2"] and "synced" not in items()[0]


def test_a_failing_later_page_removes_nothing(cal):
    calendar_state.update(lambda s: s.update(calendar_id=CAL))
    put([synced_item("s2", "kept", NOW + 3600)])
    cal.second_page_status = 500
    assert calendar_sync.sync(NOW) == "error"
    assert [i["id"] for i in items()] == ["s2"]


def test_no_permission_or_no_sign_in_means_no_calls(tmp_path, monkeypatch):
    monkeypatch.setattr(calendar_state, "STATE", tmp_path / "sync" / "reminders_sync.json")
    fake = install(monkeypatch)
    reminders.add("call the bank", NOW + 600)
    assert calendar_sync.sync(NOW) == "off"                      # no client, no sign-in
    connect(scopes=False)                                        # a sign-in from before this version
    assert calendar_sync.sync(NOW) == "off"
    assert fake.calls == []
    assert not calendar_state.STATE.exists()


def test_no_mail_detail_or_reminder_text_is_logged(cal, caplog):
    caplog.set_level(logging.DEBUG)
    reminders.add("check a mail", NOW + 600, private="Sam Example: Quarterly figures")
    cal.insert_error = google_auth.GoogleError("Google returned error 500.", status=500)
    assert calendar_sync.sync(NOW) == "error"
    assert "Quarterly" not in caplog.text and "check a mail" not in caplog.text and "Sam Example" not in caplog.text


def test_nothing_is_written_to_the_state_file_when_no_calendar_is_in_use(cal):
    reminders.add("call the bank", NOW + 600)
    reminders.remove([items()[0]["id"]])
    reminders.handle("cancel all reminders", now=NOW)
    assert not calendar_state.STATE.exists()


def test_an_announcement_during_the_insert_keeps_the_event(cal):
    reminders.add("call the bank", NOW + 600)
    event_id = items()[0]["id"]
    real = cal.dispatch

    def announce_during_insert(method, url, headers, body=None, timeout=20):
        if method == "POST" and url.endswith("/events"):
            reminders.remove([event_id])          # announced while its insert is in flight
        return real(method, url, headers, body, timeout)

    cal.fake.routes = [(prefix, announce_during_insert if prefix == BASE else responder)
                       for prefix, responder in cal.fake.routes]
    assert calendar_sync.sync(NOW) == "ok"
    assert event_id in cal.store() and cal.deleted == []
    assert items() == []
    assert event_id in calendar_state.load()["done"]


def _change_between_read_and_apply(cal, change):
    """Runs change() once, right after the next events GET has been answered and before the pull applies it."""
    real = cal.dispatch
    ran = []

    def hook(method, url, headers, body=None, timeout=20):
        reply = real(method, url, headers, body, timeout)
        if method == "GET" and "/events" in url and not ran:
            ran.append(True)
            change()
        return reply

    cal.fake.routes = [(prefix, hook if prefix == BASE else responder) for prefix, responder in cal.fake.routes]


def test_an_announcement_between_the_read_and_the_apply_is_not_added_again(cal):
    reminders.add("call the bank", NOW + 600)
    assert calendar_sync.sync(NOW) == "ok"
    event_id = items()[0]["id"]
    _change_between_read_and_apply(cal, lambda: reminders.remove([event_id]))
    assert calendar_sync.sync(NOW + 1) == "ok"
    assert items() == [] and cal.deleted == [] and event_id in cal.store()


def test_a_cancel_between_the_read_and_the_apply_is_not_added_again(cal):
    reminders.add("call the bank", NOW + 600)
    assert calendar_sync.sync(NOW) == "ok"
    event_id = items()[0]["id"]
    _change_between_read_and_apply(cal, lambda: reminders.handle("cancel all reminders", now=NOW))
    assert calendar_sync.sync(NOW + 1) == "ok"
    assert items() == [] and event_id not in cal.store()
    assert calendar_state.load()["delete"] == []


def test_list_changes_are_saved_while_the_list_lock_is_held(monkeypatch):
    reminders.add("call the bank", NOW + 600)
    held = []
    real_save = reminders._save

    def checked_save(saved):
        held.append(reminders._lock._is_owned())
        real_save(saved)

    monkeypatch.setattr(reminders, "_save", checked_save)
    reminders.handle("cancel all reminders", now=NOW)
    assert held and all(held)


@pytest.mark.parametrize("text", ["take BP medicine", "take my dawai", "tablet at night", "goli lena",
                                  "दवा लेनी है"])
def test_a_plain_reminder_that_names_a_medicine_is_not_copied_to_the_calendar(cal, text):
    reminders.add(text, NOW + 600)
    assert calendar_sync.sync(NOW) == "ok"
    assert cal.store() == {}
    assert "synced" not in items()[0]


def test_a_reminder_that_names_a_stored_medicine_is_not_copied(cal):
    import medicines
    medicines.confirm(medicines.Change("add", "", "vitamin D", ("09:00",)), NOW)
    reminders.add("take vitamin D before lunch", NOW + 600)
    assert calendar_sync.sync(NOW) == "ok"
    assert cal.store() == {}


def test_a_reminder_that_names_no_medicine_is_still_copied(cal):
    reminders.add("call the bank", NOW + 600)
    assert calendar_sync.sync(NOW) == "ok"
    assert len(cal.store()) == 1
