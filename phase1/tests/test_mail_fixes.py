"""
Review fixes for the mail work: a read-only sign-in is told so (not "could not be changed"); undo works in chunks of
fifty with progress and Stop, mail by mail, newest entry first; LinkedIn invitations are protected; the daily summary
asks for "today's summary" and counts reads; an undo request opens the table and offers the right button. No network.
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import daily           # noqa: E402
import google_auth     # noqa: E402
import mail            # noqa: E402
import mail_actions    # noqa: E402
import server          # noqa: E402
from google_fakes import connect   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, no_model, folders, views, friday_lines   # noqa: F401,E402
from test_google_actions_server import mailbox, hud, sent, last_result, posts, open_mail   # noqa: F401,E402
from test_daily import day   # noqa: F401,E402
from test_mail_actions import box, ID_A   # noqa: F401,E402


def plain(**kw):
    base = {"id": "x1", "thread": "t9", "starred": False, "important": False, "sender": "Sam <sam@example.com>",
            "address": "sam@example.com", "subject": "Weekend plans", "linkedin": False}
    base.update(kw)
    return base


# ---------------------------------------------------------------------------
# 4. LinkedIn invitations
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("row", [
    plain(linkedin=True, subject="Sam wants to connect"),
    plain(linkedin=True, subject="I'd like to connect"),
    plain(linkedin=True, subject="You were invited to join"),
    plain(linkedin=True, address="invitations@linkedin.com", subject="Update"),
    plain(linkedin=True, address="messaging-digest@linkedin.com", subject="Update"),
    plain(linkedin=True, address="inmail-hit-reply@linkedin.com", subject="Update"),
    plain(linkedin=True, address="hit-reply@linkedin.com", subject="Update"),
])
def test_linkedin_invitations_and_messages_are_protected(row):
    assert mail.protected(row, set()) is True


def test_connect_words_are_not_protected_outside_linkedin():
    assert mail.protected(plain(subject="Let's connect for lunch"), set()) is False
    assert mail.protected(plain(address="invitations@example.com", subject="Update"), set()) is False


# ---------------------------------------------------------------------------
# 5. The daily summary: the words it answers to, and reads and unreads counted
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["today's summary", "summary for today"])
def test_more_summary_words(text):
    assert daily.is_request(text) is True


def test_reads_and_unreads_are_counted_in_the_summary(day):
    import time
    now = time.time()
    mail_actions._save(mail_actions._load() + [
        {"at": now, "batch": "b", "id": "y1", "action": "read", "was_unread": True, "was_inbox": True},
        {"at": now, "batch": "b", "id": "y2", "action": "read", "was_unread": True, "was_inbox": True},
        {"at": now, "batch": "b", "id": "y3", "action": "unread", "was_unread": False, "was_inbox": True},
    ])
    spoken, view = daily.build(None)
    assert ("With Friday you moved 2 to Trash, archived 1, marked 3 read and marked 1 unread."
            in spoken)
    assert view["note"] == "With Friday you moved 2 to Trash, archived 1, marked 3 read and marked 1 unread."


# ---------------------------------------------------------------------------
# 2. A read-only sign-in is told so, and nothing is attempted
# ---------------------------------------------------------------------------
def test_a_read_only_sign_in_is_told_for_action_all_confirm_and_undo(env, mailbox, no_model):
    view = open_mail(env)
    key = view["rows"][0]["key"]
    connect(scopes=False)
    hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "keys": [key]})
    hud(env, {"type": "google_action", "view": view["view"], "action": "trash", "all": True})
    hud(env, {"type": "google_confirm_yes", "token": "any"})
    hud(env, {"type": "google_undo", "scope": "last"})
    results = sent(env, "google_result")
    assert [r["message"] for r in results] == [google_auth.CHANGE_TEXT] * 4
    assert sent(env, "google_confirm") == []
    assert posts(mailbox) == []


def test_reminders_still_work_on_a_read_only_sign_in(env, mailbox, no_model):
    view = open_mail(env)
    connect(scopes=False)
    hud(env, {"type": "google_action", "view": view["view"], "action": "remind", "when": "1h",
              "keys": [view["rows"][0]["key"]]})
    assert last_result(env)["message"] == "Set 1 reminder."


# ---------------------------------------------------------------------------
# 6. Undo requests open the table, then offer the button (or the usual not-connected reply)
# ---------------------------------------------------------------------------
def test_undo_last_request_opens_the_table_and_offers_the_undo_button(env, mailbox, no_model):
    ask(env, "undo the cleanup")
    [view] = views(env)
    assert view["kind"] == "mail" and view["filter"] == "all"
    assert friday_lines(env) == ["Press Undo to put the last action back."]
    assert last_result(env) == {"type": "google_result", "message": "Press Undo to put the last action back.",
                                "undo": True, "removed": [], "changed": {}, "finished": True}


def test_undo_today_request_offers_the_button_below_the_table(env, mailbox, no_model):
    ask(env, "undo today's cleanup")
    assert friday_lines(env) == ["Press Undo today, below the table, to put them back."]
    assert last_result(env)["message"] == "Press Undo today, below the table, to put them back."
    assert last_result(env)["undo"] is False


def test_undo_request_without_a_connection_gets_the_usual_reply(env, no_model):
    ask(env, "undo today's cleanup")
    assert friday_lines(env) == ["Google isn't connected. Open Settings and press Connect Google."]
    assert views(env) == [] and sent(env, "google_result") == []


def test_undo_on_the_hud_sends_progress_and_honours_stop(env, mailbox, no_model):
    mailbox.ids = [f"18c0a1b2c3d{i:05d}" for i in range(120)]
    mailbox.labels = {mid: ["INBOX", "UNREAD"] for mid in mailbox.ids}
    mailbox.headers = {mid: ("Sam <sam@example.com>", "Lunch") for mid in mailbox.ids}
    mail_actions.apply("read", [{"id": mid, "unread": True, "inbox": True} for mid in mailbox.ids], "u1")
    mailbox.on_post = lambda url: env.j.mail_stop.set()     # Stop pressed during the first fifty
    hud(env, {"type": "google_undo", "scope": "last"})
    assert [m["done"] for m in sent(env, "google_progress")] == [50]
    assert "Stopped" in last_result(env)["message"]
    assert len(mail_actions._load()) == 70


# ---------------------------------------------------------------------------
# 3. Undo in chunks: counts of mails, progress, newest entry first per mail
# ---------------------------------------------------------------------------
def test_undo_counts_mails_and_reports_progress_in_fifties(box):
    ids = [f"18c0a1b2c3d{i:05d}" for i in range(120)]
    for mid in ids:
        box.labels[mid] = {"INBOX", "UNREAD"}
    mail_actions.apply("read", [{"id": mid, "unread": True, "inbox": True} for mid in ids], "u1")
    progress = []
    count, failed = mail_actions.undo("last", on_progress=lambda done, total: progress.append((done, total)))
    assert (count, failed) == (120, 0)
    assert progress == [(50, 120), (100, 120), (120, 120)]
    assert mail_actions._load() == []
    assert all("UNREAD" in box.labels[mid] for mid in ids)


def test_undo_stops_between_chunks_and_keeps_the_rest(box):
    ids = [f"18c0a1b2c3d{i:05d}" for i in range(120)]
    for mid in ids:
        box.labels[mid] = {"INBOX", "UNREAD"}
    mail_actions.apply("read", [{"id": mid, "unread": True, "inbox": True} for mid in ids], "u1")
    seen = []
    count, failed = mail_actions.undo("last", on_progress=lambda done, total: seen.append(done),
                                      should_stop=lambda: bool(seen))
    assert count == 50 and seen == [50]
    assert len(mail_actions._load()) == 70


def test_undo_puts_each_mail_back_newest_entry_first(box):
    import time
    box.labels[ID_A] = {"INBOX", "UNREAD"}
    mail_actions.apply("read", [{"id": ID_A, "unread": True, "inbox": True}], "old")
    time.sleep(0.01)
    mail_actions.apply("unread", [{"id": ID_A, "unread": False, "inbox": True}], "new")
    assert box.labels[ID_A] == {"INBOX", "UNREAD"}
    assert mail_actions.undo("today") == (1, 0)
    assert box.labels[ID_A] == {"INBOX", "UNREAD"}
    assert mail_actions._load() == []
