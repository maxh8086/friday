"""
The daily summary (daily.py): the request words, the counts it speaks, the rows it sends to the HUD, and the once-a-day
state. No network: google_fakes answers the calendar and mail calls. Only counts are spoken.
"""

import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import calendar_read   # noqa: E402
import daily           # noqa: E402
import mail            # noqa: E402
import mail_actions    # noqa: E402
from google_fakes import install, connect, json_reply   # noqa: E402

SENTINEL = "ZEBRA-SENTINEL-9913"
TODAY = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.setattr(daily, "STATE_FILE", tmp_path / "daily.json")
    monkeypatch.setattr(mail_actions, "LOG_FILE", tmp_path / "google" / "google_actions.bin")
    fake = install(monkeypatch)
    connect()
    items = [{"summary": f"Design review {SENTINEL}", "location": "Room 2",
              "start": {"dateTime": TODAY.replace(hour=9).astimezone().isoformat()},
              "end": {"dateTime": TODAY.replace(hour=10).astimezone().isoformat()}}]
    fake.route(calendar_read.CALENDAR_URL, lambda m, u, h, b: json_reply({"items": items}))
    mails = {
        "m1": (["UNREAD", "CATEGORY_PERSONAL"], f"Sam <sam-{SENTINEL}@example.com>", f"Lunch {SENTINEL}"),
        "m2": (["CATEGORY_PROMOTIONS"], "Shop <shop@example.com>", "Sale"),
        "m3": (["CATEGORY_SOCIAL"], "LinkedIn <messages-noreply@linkedin.com>", "Profile"),
    }

    def listing(m, u, h, b):
        return json_reply({"messages": [{"id": i} for i in mails]})

    def metadata(m, u, h, b):
        mid = u.split("/")[-1].split("?")[0]
        labels, sender, subject = mails[mid]
        return json_reply({"id": mid, "labelIds": labels, "payload": {"headers": [
            {"name": "From", "value": sender}, {"name": "Subject", "value": subject}]}})
    fake.route(mail.LIST_URL + "?", listing)
    fake.route(mail.LIST_URL + "/", metadata)
    now = time.time()
    mail_actions._save([
        {"at": now, "batch": "b", "id": "x1", "action": "trash", "was_unread": False, "was_inbox": True},
        {"at": now, "batch": "b", "id": "x2", "action": "trash", "was_unread": False, "was_inbox": True},
        {"at": now, "batch": "b", "id": "x3", "action": "archive", "was_unread": False, "was_inbox": True},
        {"at": now, "batch": "b", "id": "x4", "action": "read", "was_unread": True, "was_inbox": True},
    ])
    return fake


@pytest.mark.parametrize("text", [
    "daily summary", "give me my daily summary", "summary of my day", "summarise my day", "summarize my day",
    "my day summary", "aaj ka summary", "आज का सार बताओ",
])
def test_summary_requests(text):
    assert daily.is_request(text) is True


@pytest.mark.parametrize("text", [
    "what's on my calendar", "check my mail", "summary of the book", "what time is it", "clean up my mail",
])
def test_other_requests_are_not_summaries(text):
    assert daily.is_request(text) is False


def test_the_spoken_summary_counts_only(day):
    spoken, view = daily.build(datetime.now())
    assert spoken == ("Today you have 1 event and 3 mails in your inbox, 1 unread. "
                      "With Friday you moved 2 to Trash, archived 1 and marked 1 read. Details are on the screen.")
    assert SENTINEL not in spoken and "Lunch" not in spoken and "Sam" not in spoken


def test_the_view_lists_events_then_main_mail_only(day):
    spoken, view = daily.build(datetime.now())
    assert view["type"] == "google_view" and view["kind"] == "summary" and view["title"] == "Today"
    assert view["more"] is False
    assert view["note"] == "With Friday you moved 2 to Trash, archived 1 and marked 1 read."
    assert [row["sub"] for row in view["rows"]] == ["Event", "Mail"]
    assert view["rows"][0]["main"] == f"Design review {SENTINEL}"
    assert view["rows"][1] == {"left": "Sam", "main": f"Lunch {SENTINEL}", "sub": "Mail",
                               "unread": True, "linkedin": False}
    assert all(set(row) == {"left", "main", "sub", "unread", "linkedin"} for row in view["rows"])


def test_no_actions_no_sentence(day):
    mail_actions._save([])
    spoken, view = daily.build(datetime.now())
    assert spoken == "Today you have 1 event and 3 mails in your inbox, 1 unread. Details are on the screen."
    assert "note" not in view or view["note"] == ""


def test_an_action_from_before_today_is_not_counted(day):
    old = time.time() - 3 * 86400
    mail_actions._save([{"at": old, "batch": "o", "id": "x9", "action": "trash", "was_unread": False,
                         "was_inbox": True}])
    spoken, _ = daily.build(datetime.now())
    assert "With Friday" not in spoken


def test_due_once_a_day(day):
    assert daily.due_today() is True
    daily.mark_shown()
    assert daily.due_today() is False


def test_yesterdays_mark_is_not_today(day):
    yesterday = (datetime.now().date() - timedelta(days=1)).isoformat()
    daily.STATE_FILE.write_text(json.dumps({"shown": yesterday}), encoding="utf-8")
    assert daily.due_today() is True


def test_a_damaged_state_file_counts_as_not_shown(day):
    daily.STATE_FILE.write_text("{ not json", encoding="utf-8")
    assert daily.due_today() is True
