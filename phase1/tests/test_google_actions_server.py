"""
Mail actions in the server (server.py): the review requests, the table's actions on keys, the "all" confirm with its
token, chunks and stop, the cap, stale views and keys, reminders, undo, the privacy of a whole act-and-undo scenario,
and the greeting's daily summary. The fake Gmail keeps labels; no network. Invented names, example.com addresses.
"""

import asyncio
import json
import logging
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server          # noqa: E402
import google_auth     # noqa: E402
import mail            # noqa: E402
import mail_actions    # noqa: E402
import reminders       # noqa: E402
import daily           # noqa: E402
import settings        # noqa: E402
import calendar_read   # noqa: E402
from google_fakes import install, connect, json_reply   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, views, friday_lines, no_model, folders, every_file_text, SENTINEL   # noqa: F401,E402

REVIEW_LINE = ("Here is your mail. Tick the mails and pick an action, or act on the whole filter. "
               "Nothing changes until you press a button, and you can skip.")


class Mailbox:
    def __init__(self, ids):
        self.ids = list(ids)
        self.labels = {}
        self.headers = {}
        self.on_post = None
        for index, mid in enumerate(self.ids):
            self.labels[mid] = ["INBOX", "UNREAD"]
            self.headers[mid] = (f"Sam <sam-{mid}@example.com>", f"Lunch {SENTINEL} {mid}")
        if len(self.ids) >= 3:
            self.labels[self.ids[0]] = ["INBOX", "UNREAD"]
            self.headers[self.ids[1]] = ("Shop <shop@example.com>", "Weekend sale")
            self.labels[self.ids[1]] = ["INBOX", "CATEGORY_PROMOTIONS"]
            self.headers[self.ids[2]] = ("Bank <bank@example.com>", "Your receipt for March")
            self.labels[self.ids[2]] = ["INBOX", "STARRED"]

    def list_reply(self, url):
        if "in%3Asent" in url:      # the user's sent mail: none in these tests, so no thread counts as replied
            return json_reply({})
        params = dict(part.split("=", 1) for part in url.split("?", 1)[1].split("&")) if "?" in url else {}
        start = int(params.get("pageToken", "0") or 0)
        size = int(params.get("maxResults", "50"))
        chunk = self.ids[start:start + size]
        body = {"messages": [{"id": i, "threadId": i} for i in chunk]}
        if start + size < len(self.ids):
            body["nextPageToken"] = str(start + size)
        return json_reply(body)

    def responder(self, method, url, headers, body):
        if method == "POST":
            if self.on_post:
                self.on_post(url)
            mid = url.rpartition("/")[0].rpartition("/")[2]
            action = url.rpartition("/")[2]
            labels = self.labels[mid]
            if action == "trash":
                self.labels[mid] = ["TRASH"]
            elif action == "untrash":
                self.labels[mid] = [x for x in labels if x != "TRASH"]
            elif action == "modify":
                payload = json.loads(body)
                labels[:] = [x for x in labels + payload.get("addLabelIds", [])
                             if x not in payload.get("removeLabelIds", [])]
            return json_reply({"id": mid})
        mid = url.split("/")[-1].split("?")[0]
        sender, subject = self.headers[mid]
        return json_reply({"id": mid, "labelIds": self.labels[mid], "payload": {"headers": [
            {"name": "From", "value": sender}, {"name": "Subject", "value": subject}]}})


@pytest.fixture
def mailbox(env, monkeypatch, tmp_path):
    monkeypatch.setattr(mail_actions, "LOG_FILE", tmp_path / "google" / "google_actions.bin")
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0, 0))
    monkeypatch.setattr(reminders, "PATH", tmp_path / "reminders.json")
    fake = install(monkeypatch)
    connect()
    box = Mailbox(["18c0a1b2c3d4e5f1", "18c0a1b2c3d4e5f2", "18c0a1b2c3d4e5f3"])
    fake.route(calendar_read.CALENDAR_URL, lambda m, u, h, b: json_reply({"items": []}))   # the summary reads it too
    fake.routes.insert(0, (mail.LIST_URL + "?", lambda m, u, h, b: box.list_reply(u)))
    fake.routes.insert(1, (mail.LIST_URL + "/", box.responder))
    box.fake = fake
    return box


def hud(env, message):
    run(env, lambda: asyncio.wait_for(env.j.mail_message(message), TIMEOUT))


def sent(env, kind):
    return [m for m in env.sent if m.get("type") == kind]


def last_result(env):
    return sent(env, "google_result")[-1]


def posts(box):
    """The changes sent to Gmail (the token refresh is also a POST, and is not a change)."""
    return [c for c in box.fake.calls if c[0] == "POST" and c[1] != google_auth.TOKEN_URL]


def open_mail(env, text="check my mail"):
    ask(env, text)
    return views(env)[-1]


# ---------------------------------------------------------------------------
# Review requests and undo requests (voice): they only open the table or offer the button
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["clean up my mail", "clean up my inbox", "review my mail", "sort my mail",
                                  "archive my mail", "delete my mail", "meri mail saaf karo", "मेरे मेल साफ़ करो"])
def test_review_requests_open_the_table_and_change_nothing(env, mailbox, no_model, text):
    ask(env, text)
    [view] = views(env)
    assert view["kind"] == "mail" and view["filter"] == "all"
    assert friday_lines(env) == [REVIEW_LINE]
    assert posts(mailbox) == []


@pytest.mark.parametrize("text", ["delete promotional mails", "delete my promotions",
                                  "delete social media mails", "clean up promotions"])
def test_review_social_opens_the_promotions_filter(env, mailbox, no_model, text):
    ask(env, text)
    assert views(env)[-1]["filter"] == "social"
    assert posts(mailbox) == []


def test_undo_request_offers_the_button_and_changes_nothing(env, mailbox, no_model):
    ask(env, "undo today's cleanup")
    assert friday_lines(env) == ["Press Undo today, below the table, to put them back."]
    result = last_result(env)
    assert result == {"type": "google_result", "message": "Press Undo today, below the table, to put them back.",
                      "undo": False, "removed": [], "changed": {}, "finished": True}
    assert posts(mailbox) == []


# ---------------------------------------------------------------------------
# Stale views and keys; keys are never Gmail ids
# ---------------------------------------------------------------------------
def test_a_stale_view_is_refused_without_a_call(env, mailbox, no_model):
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": "not-this-view", "action": "trash", "keys": [view["rows"][0]["key"]]})
    assert last_result(env)["message"] == "That list is out of date. Open your mail again."
    assert posts(mailbox) == []


def test_a_stale_key_is_refused_without_a_call(env, mailbox, no_model):
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "keys": ["no-such-key"]})
    assert last_result(env)["message"] == "That list is out of date. Open your mail again."
    assert posts(mailbox) == []


def test_rows_carry_opaque_keys_and_keep_marks(env, mailbox, no_model):
    view = open_mail(env)
    for row in view["rows"]:
        assert set(row) == {"key", "left", "main", "sub", "unread", "linkedin", "keep", "at"}
        assert not any(mid in row["key"] for mid in mailbox.ids)
    starred = [row for row in view["rows"] if row["main"].startswith("Your receipt")]
    assert starred and starred[0]["keep"] is True


# ---------------------------------------------------------------------------
# Actions on ticked rows
# ---------------------------------------------------------------------------
def test_trash_on_keys_moves_to_trash_and_says_counts_only(env, mailbox, no_model):
    view = open_mail(env)
    key = view["rows"][0]["key"]
    hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "keys": [key]})
    result = last_result(env)
    assert result["message"] == "Moved 1 mail to Trash." and result["removed"] == [key]
    assert result["undo"] is True and result["finished"] is True
    assert [c[1].rpartition("/")[2] for c in posts(mailbox)] == ["trash"]
    assert SENTINEL not in result["message"]


def test_a_ticked_keep_mail_is_acted_on(env, mailbox, no_model):
    view = open_mail(env)
    keep = [row["key"] for row in view["rows"] if row["keep"]]
    hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "keys": keep})
    assert last_result(env)["message"] == "Moved 1 mail to Trash."


def test_read_and_unread_change_the_bold_rows(env, mailbox, no_model):
    view = open_mail(env)
    key = view["rows"][0]["key"]
    hud(env, {"type": "google_action", "view": view["view"], "action": "read", "keys": [key]})
    result = last_result(env)
    assert result["changed"] == {key: {"unread": False}} and result["removed"] == []


def test_more_than_ten_reminders_are_refused(env, mailbox, no_model):
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": view["view"], "action": "remind", "when": "1h",
              "keys": [f"k{i}" for i in range(11)]})
    assert last_result(env)["message"] == "Pick at most 10 mails for a reminder."


def test_a_reminder_holds_no_sender_or_subject_in_clear_or_when_spoken(env, mailbox, no_model):
    view = open_mail(env)
    key = view["rows"][0]["key"]
    hud(env, {"type": "google_action", "view": view["view"], "action": "remind", "when": "1h", "keys": [key]})
    assert last_result(env)["message"] == "Set 1 reminder."
    [item] = reminders._load()
    assert item["text"] == "check a mail"
    raw = reminders.PATH.read_bytes()
    # "Sam <" and "@" cannot appear in the encrypted (base64) text; the bare letters "Sam" sometimes do
    assert b"Lunch " not in raw and b"Sam <" not in raw and b"@example.com" not in raw and SENTINEL.encode() not in raw
    lines, spoken = reminders.announcement([item], now=item["due"])
    assert "Sam" not in spoken and "Lunch" not in spoken and SENTINEL not in spoken


# ---------------------------------------------------------------------------
# "All in this filter": a token first, then the confirm
# ---------------------------------------------------------------------------
def test_all_asks_for_the_count_and_changes_nothing_until_confirmed(env, mailbox, no_model):
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "all": True})
    [confirm] = sent(env, "google_confirm")
    assert confirm["count"] == 3 and confirm["capped"] is False and confirm["action"] == "trash"
    assert isinstance(confirm["token"], str) and confirm["token"]
    assert posts(mailbox) == []


def test_a_wrong_token_is_refused(env, mailbox, no_model):
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "all": True})
    hud(env, {"type": "google_confirm_yes", "token": "wrong"})
    assert last_result(env)["message"] == "That list is out of date. Open your mail again."
    assert posts(mailbox) == []


def test_all_trash_skips_protected_mails_and_says_how_many(env, mailbox, no_model):
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "all": True})
    token = sent(env, "google_confirm")[-1]["token"]
    hud(env, {"type": "google_confirm_yes", "token": token})
    result = last_result(env)
    assert result["message"].startswith("Moved 2 mails to Trash.")
    assert "1 left alone" in result["message"]
    assert len(posts(mailbox)) == 2
    assert SENTINEL not in result["message"]


def test_the_confirm_runs_in_chunks_of_fifty_with_progress(env, mailbox, no_model, monkeypatch):
    mailbox.ids = [f"18c0a1b2c3d{i:05d}" for i in range(120)]
    mailbox.labels = {mid: ["INBOX", "UNREAD"] for mid in mailbox.ids}
    mailbox.headers = {mid: ("Sam <sam@example.com>", "Lunch") for mid in mailbox.ids}
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": view["view"], "action": "read", "all": True})
    token = sent(env, "google_confirm")[-1]["token"]
    hud(env, {"type": "google_confirm_yes", "token": token})
    progress = [(m["done"], m["total"]) for m in sent(env, "google_progress")]
    assert progress == [(50, 120), (100, 120), (120, 120)]
    assert len(posts(mailbox)) == 120


def test_stop_is_checked_between_chunks(env, mailbox, no_model):
    mailbox.ids = [f"18c0a1b2c3d{i:05d}" for i in range(120)]
    mailbox.labels = {mid: ["INBOX", "UNREAD"] for mid in mailbox.ids}
    mailbox.headers = {mid: ("Sam <sam@example.com>", "Lunch") for mid in mailbox.ids}
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": view["view"], "action": "read", "all": True})
    token = sent(env, "google_confirm")[-1]["token"]
    mailbox.on_post = lambda url: env.j.mail_stop.set()     # the user presses Stop during the first chunk
    hud(env, {"type": "google_confirm_yes", "token": token})
    assert [m["done"] for m in sent(env, "google_progress")] == [50]
    assert len(posts(mailbox)) == 50
    assert "Stopped" in last_result(env)["message"]


def test_all_is_capped_at_a_thousand_and_says_so(env, mailbox, no_model):
    mailbox.ids = [f"18c0a1b2c3d{i:05d}" for i in range(1005)]
    mailbox.labels = {mid: ["INBOX"] for mid in mailbox.ids}
    mailbox.headers = {mid: ("Sam <sam@example.com>", "Lunch") for mid in mailbox.ids}
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": view["view"], "action": "archive", "all": True})
    [confirm] = sent(env, "google_confirm")
    assert confirm["count"] == 1000 and confirm["capped"] is True
    assert posts(mailbox) == []


def test_a_second_job_is_refused_while_one_runs(env, mailbox, no_model):
    assert env.j.mail_job_lock.acquire(blocking=False)
    try:
        view = open_mail(env)
        hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "keys": [view["rows"][0]["key"]]})
        assert last_result(env)["message"] == "I'm still working on the last mail action."
        assert posts(mailbox) == []
    finally:
        env.j.mail_job_lock.release()


# ---------------------------------------------------------------------------
# Undo from the HUD, the status message, and the privacy of a whole scenario
# ---------------------------------------------------------------------------
def test_undo_on_the_hud_puts_the_mail_back(env, mailbox, no_model):
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "keys": [view["rows"][0]["key"]]})
    mid = posts(mailbox)[0][1].split("/")[-2]
    hud(env, {"type": "google_undo", "scope": "last"})
    assert "INBOX" in mailbox.labels[mid] and "TRASH" not in mailbox.labels[mid]
    assert last_result(env)["message"].startswith("Put back 1 mail.")


def test_google_status_says_read_only_when_it_cannot_change(env, monkeypatch):
    install(monkeypatch)
    connect(scopes=False)
    status = env.j.google_status_message()
    assert status == {"type": "google", "state": "connected", "can_change": False, "can_calendar": False,
                      "message": "Read only. Press Connect Google to allow changing mail."}
    connect()
    assert env.j.google_status_message() == {"type": "google", "state": "connected", "can_change": True,
                                             "can_calendar": True}


def test_waking_the_calendar_sync_never_blocks_or_fails_without_a_running_loop(env):
    env.j.wake_calendar()                       # no loop yet: nothing happens
    assert env.j.calendar_wake is None


def test_an_act_and_undo_scenario_leaves_no_mail_text_on_disk_or_in_the_logs(env, mailbox, folders, caplog,
                                                                             no_model):
    caplog.set_level(logging.DEBUG)
    view = open_mail(env)
    hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "keys": [view["rows"][0]["key"]]})
    hud(env, {"type": "google_undo", "scope": "today"})
    ask(env, "undo today's cleanup")
    ask(env, "clean up my mail")
    for path, text in every_file_text(folders, "google"):
        assert SENTINEL not in text, path
        assert "Lunch" not in text and "Sam <" not in text, path
    assert SENTINEL not in caplog.text
    assert mail_actions.LOG_FILE.exists() and SENTINEL.encode() not in mail_actions.LOG_FILE.read_bytes()


# ---------------------------------------------------------------------------
# The daily summary: by request, and once at the first greeting of the day
# ---------------------------------------------------------------------------
@pytest.fixture
def summary_state(env, mailbox, monkeypatch, tmp_path):
    monkeypatch.setattr(daily, "STATE_FILE", tmp_path / "daily.json")
    monkeypatch.setattr(env.j, "speak_reply", lambda text: None)
    return env


def test_the_summary_request_sends_the_view_and_speaks_counts(summary_state, no_model):
    ask(summary_state, "daily summary")
    [view] = views(summary_state)
    assert view["kind"] == "summary" and view["title"] == "Today"
    assert friday_lines(summary_state)[-1].startswith("Today you have ")
    assert daily.due_today() is False


def test_the_greeting_summary_is_sent_once_when_connected(summary_state):
    run(summary_state, lambda: asyncio.wait_for(summary_state.j._daily_after_greeting(), TIMEOUT))
    assert [v["kind"] for v in views(summary_state)] == ["summary"]
    assert daily.due_today() is False
    run(summary_state, lambda: asyncio.wait_for(summary_state.j._daily_after_greeting(), TIMEOUT))
    assert len(views(summary_state)) == 1


def test_the_greeting_summary_is_skipped_without_a_connection(summary_state, monkeypatch):
    monkeypatch.setattr(google_auth, "status", lambda: "not_set_up")
    run(summary_state, lambda: asyncio.wait_for(summary_state.j._daily_after_greeting(), TIMEOUT))
    assert views(summary_state) == [] and daily.due_today() is True


def test_the_greeting_summary_is_skipped_when_turned_off(summary_state):
    settings.save_daily_summary(False)
    run(summary_state, lambda: asyncio.wait_for(summary_state.j._daily_after_greeting(), TIMEOUT))
    assert views(summary_state) == [] and daily.due_today() is True


def test_a_failing_greeting_summary_is_logged_by_type_only(summary_state, monkeypatch, caplog):
    def broken(now=None):
        raise ValueError(f"boom {SENTINEL}")
    monkeypatch.setattr(daily, "build", broken)
    caplog.set_level(logging.ERROR)
    run(summary_state, lambda: asyncio.wait_for(summary_state.j._daily_after_greeting(), TIMEOUT))
    assert "Daily summary failed" in caplog.text and "ValueError" in caplog.text
    assert SENTINEL not in caplog.text
    assert daily.due_today() is True
