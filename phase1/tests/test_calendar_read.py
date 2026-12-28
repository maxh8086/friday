"""
Today's calendar (calendar_read.py): what counts as a calendar request, how events are read from the fake Google reply,
and the spoken text, which never holds a title or a location. No network: google_fakes.py answers every call.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_calendar_read.py
"""

import json
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import calendar_read   # noqa: E402
import google_auth     # noqa: E402
from google_fakes import install, connect, json_reply   # noqa: E402

NOW = datetime(2026, 12, 28, 8, 0)
CALENDAR_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"


def local(hour, minute=0, day=28):
    return datetime(2026, 12, day, hour, minute).astimezone().isoformat()


# ---------------------------------------------------------------------------
# What counts as a calendar request
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "what's on my calendar", "what is on my calendar today", "show my calendar", "check my schedule",
    "what's my schedule today", "what are my meetings today", "do i have any meetings today",
    "do i have any events", "any meetings today", "today's meetings", "aaj ki meeting batao",
    "aaj koi meeting hai kya", "mera calendar dikhao", "आज की मीटिंग बताओ", "आज कोई मीटिंग है क्या",
    "मेरा कैलेंडर दिखाओ", "Please, what's on my calendar today?", "can you check my schedule please",
    "what meetings do i have today", "what events do i have", "what do i have on my calendar",
    "what's on my calendar for today",
])
def test_calendar_phrases_are_today(text):
    assert calendar_read.request_kind(text) == "today"


@pytest.mark.parametrize("text", [
    "what's on my calendar tomorrow", "do i have any meetings this week", "what's on my calendar yesterday",
    "show my calendar for tomorrow",
])
def test_other_days_are_other_day(text):
    assert calendar_read.request_kind(text) == "other_day"


@pytest.mark.parametrize("text", [
    "what's on my list", "what shift am i on", "remind me about the meeting at 5 pm",
    "schedule a meeting with sam tomorrow", "how do i run a good meeting", "what's next", "", "calendar",
    "what's on my calendar and also write a poem",
])
def test_ordinary_chat_is_not_a_calendar_request(text):
    assert calendar_read.request_kind(text) is None


# ---------------------------------------------------------------------------
# Reading events
# ---------------------------------------------------------------------------
def events_reply(items, next_token=None):
    body = {"items": items}
    if next_token:
        body["nextPageToken"] = next_token
    return json_reply(body)


def test_events_are_read_skipping_cancelled_and_declined_and_naming_the_times(monkeypatch):
    fake = install(monkeypatch)
    connect()
    items = [
        {"summary": "Standup SENTINEL-T1", "location": "Room SENTINEL-L1",
         "start": {"dateTime": local(9)}, "end": {"dateTime": local(9, 30)}},
        {"summary": "Cancelled SENTINEL-T2", "status": "cancelled",
         "start": {"dateTime": local(10)}, "end": {"dateTime": local(11)}},
        {"summary": "Declined SENTINEL-T3", "start": {"dateTime": local(10)}, "end": {"dateTime": local(11)},
         "attendees": [{"self": True, "responseStatus": "declined"}]},
        {"summary": "Offsite", "start": {"date": "2026-12-28"}, "end": {"date": "2026-12-29"}},
        {"start": {"dateTime": local(15, 0)}, "end": {"dateTime": local(16, 0)}},
        {"summary": "Long review", "start": {"dateTime": local(12, 0, day=27)},
         "end": {"dateTime": local(10, 0)}},
    ]
    fake.route(CALENDAR_URL, lambda m, u, h, b: events_reply(items))
    result = calendar_read.today(NOW)
    assert result["more"] is False
    assert [(e["when"], e["start"], e["title"], e["location"]) for e in result["events"]] == [
        ("9:00 am to 9:30 am", "9:00 am", "Standup SENTINEL-T1", "Room SENTINEL-L1"),
        ("All day", "", "Offsite", ""),
        ("3:00 pm to 4:00 pm", "3:00 pm", "(no title)", ""),
        ("Until 10:00 am", "", "Long review", ""),
    ]
    method, url, headers, body = fake.gets(CALENDAR_URL)[0]
    query = dict(parse_qsl(urlsplit(url).query))
    assert method == "GET" and headers["Authorization"] == "Bearer at-test"
    assert query["singleEvents"] == "true" and query["orderBy"] == "startTime" and query["maxResults"] == "50"
    assert query["timeMin"].startswith("2026-12-28T00:00:00") and query["timeMax"].startswith("2026-12-29T00:00:00")


def test_more_events_is_reported(monkeypatch):
    fake = install(monkeypatch)
    connect()
    fake.route(CALENDAR_URL, lambda m, u, h, b: events_reply([], next_token="page-2"))
    assert calendar_read.today(NOW) == {"events": [], "more": True}


def test_no_events_is_said_plainly(monkeypatch):
    fake = install(monkeypatch)
    connect()
    fake.route(CALENDAR_URL, lambda m, u, h, b: events_reply([]))
    assert calendar_read.spoken(calendar_read.today(NOW)) == "There is nothing on your calendar today."


SPOKEN = [
    ([("9:00 am", "Standup"), ("11:30 am", "Lunch"), ("3:00 pm", "Review")],
     "You have 3 events today, at 9:00 am, 11:30 am and 3:00 pm. Their names are on the screen."),
    ([("All day", "Offsite")],
     "You have 1 event today, all day. Its name is on the screen."),
    ([("9:00 am", "Standup"), ("All day", "Offsite"), ("3:00 pm", "Review")],
     "You have 3 events today, at 9:00 am and 3:00 pm, and 1 all day. Their names are on the screen."),
    ([("9:00 am", "Standup")], "You have 1 event today, at 9:00 am. Its name is on the screen."),
]


@pytest.mark.parametrize("rows, text", SPOKEN)
def test_spoken_text_counts_and_times_only(rows, text):
    events = []
    for when_or_start, title in rows:
        if when_or_start == "All day":
            events.append({"when": "All day", "start": "", "title": title, "location": "SENTINEL-PLACE"})
        else:
            events.append({"when": f"{when_or_start} to 5:00 pm", "start": when_or_start,
                           "title": title, "location": "SENTINEL-PLACE"})
    spoken = calendar_read.spoken({"events": events, "more": False})
    assert spoken == text
    assert "SENTINEL" not in spoken and "Standup" not in spoken


def test_more_than_fifty_is_said(monkeypatch):
    spoken = calendar_read.spoken({"events": [{"when": "All day", "start": "", "title": "x", "location": ""}] * 50,
                                   "more": True})
    assert spoken.startswith("You have more than 50 events today.")
