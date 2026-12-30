"""
Mail groups in the server (v0.2.53): a group request opens its table and speaks counts; "next" moves on inside the
10-minute session; a spoken action opens a yes/no and only "yes" changes Gmail; Skip changes nothing on Google and
is undone without a call; skipped mail leaves the group views and the daily summary's rows; the read-only sign-in,
the busy lock and the picker. Fake Gmail (labels kept), fake model. Made-up senders, example.com addresses only.
"""

import asyncio
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server          # noqa: E402
import google_auth     # noqa: E402
import mail            # noqa: E402
import mail_actions    # noqa: E402
import mail_groups     # noqa: E402
import mail_habits     # noqa: E402
import calendar_read   # noqa: E402
import intent          # noqa: E402
import settings        # noqa: E402
import conversations   # noqa: E402
from google_fakes import install, connect, json_reply   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, views, friday_lines, no_model, folders, every_file_text, SENTINEL   # noqa: F401,E402


INBOX = {
    # id: (sender, subject, labels)
    "g1": ("Example Bank <alerts@example.com>", "Your account balance for March", ["INBOX", "UNREAD"]),
    "g2": ("Example Bank <alerts@example.com>", "Card transaction alert", ["INBOX", "UNREAD"]),
    "g3": ("Example Bank <alerts@example.com>", "Account balance update, starred", ["INBOX", "STARRED"]),
    "g4": ("Power Co <bills@example.com>", "Your electricity bill", ["INBOX", "UNREAD"]),
    "g5": ("Shop <offers@example.com>", "Weekend sale", ["INBOX", "CATEGORY_PROMOTIONS"]),
    "g6": ("Club <club@example.com>", "You were tagged", ["INBOX", "CATEGORY_SOCIAL"]),
    "g7": ("Friend <friend@example.com>", "Lunch on Sunday", ["INBOX", "UNREAD"]),
}


class Inbox:
    """Fake Gmail: the inbox of today, the sent folder (empty), metadata, and changes."""

    def __init__(self, mails):
        self.mails = {k: (s, subj, list(labels)) for k, (s, subj, labels) in mails.items()}
        self.posts = []

    def list_reply(self, url):
        if "in%3Asent" in url:
            return json_reply({})
        return json_reply({"messages": [{"id": k, "threadId": k} for k in self.mails]})

    def responder(self, method, url, headers, body):
        if method == "POST":
            self.posts.append((url, body))
            mid = url.rpartition("/")[0].rpartition("/")[2]
            action = url.rpartition("/")[2]
            labels = self.mails[mid][2]
            if action == "trash":
                labels[:] = ["TRASH"]
            elif action == "modify":
                payload = json.loads(body)
                labels[:] = [x for x in labels + payload.get("addLabelIds", [])
                             if x not in payload.get("removeLabelIds", [])]
            return json_reply({"id": mid})
        mid = url.split("/")[-1].split("?")[0]
        sender, subject, labels = self.mails[mid]
        return json_reply({"id": mid, "labelIds": labels, "internalDate": "1767000000000",
                           "payload": {"headers": [{"name": "From", "value": sender},
                                                   {"name": "Subject", "value": subject}]}})

    def labels(self, mid):
        return self.mails[mid][2]


@pytest.fixture
def box(env, monkeypatch, tmp_path):
    monkeypatch.setattr(mail_actions, "LOG_FILE", tmp_path / "google" / "google_actions.bin")
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0, 0))
    monkeypatch.setattr(mail_habits, "note_friday", lambda ids, now=None: None)
    monkeypatch.setattr(intent, "model_ready", lambda: False)   # the fixed rules place these mails
    fake = install(monkeypatch)
    connect()
    inbox = Inbox(INBOX)
    fake.route(calendar_read.CALENDAR_URL, lambda m, u, h, b: json_reply({"items": []}))
    fake.routes.insert(0, (mail.LIST_URL + "?", lambda m, u, h, b: inbox.list_reply(u)))
    fake.routes.insert(1, (mail.LIST_URL + "/", inbox.responder))
    inbox.fake = fake
    return inbox


def say(env, text):
    ask(env, text)


def last_result(env):
    return [m for m in env.sent if m.get("type") == "google_result"][-1]


def changes(inbox):
    return [(url, body) for url, body in inbox.posts if url != google_auth.TOKEN_URL]


def group_titles(env):
    return [v["title"] for v in views(env)]


def row_subjects(view):
    return sorted(r["main"] for r in view["rows"])


def test_a_group_request_opens_its_table_and_speaks_counts_only(env, box, no_model):
    say(env, "let's check banking mails first")
    [view] = views(env)
    assert view["kind"] == "mail" and view["title"] == "Bank mail"
    assert row_subjects(view) == ["Account balance update, starred", "Card transaction alert", "Your account balance for March"]
    assert friday_lines(env) == ["3 bank mails today. They are on the screen."]
    assert all("Example Bank" not in line for line in friday_lines(env))
    assert box.posts == []


def test_the_keys_and_marks_are_the_same_as_the_mail_table(env, box, no_model):
    say(env, "bank mails first")
    [view] = views(env)
    assert set(view["rows"][0]) == {"key", "left", "main", "sub", "unread", "linkedin", "keep", "at"}
    starred = [r for r in view["rows"] if r["main"] == "Account balance update, starred"]
    assert starred[0]["keep"] is True
    assert not any(mid in r["key"] for r in view["rows"] for mid in INBOX)


def test_a_social_group_uses_gmail_s_label(env, box, no_model):
    say(env, "social media mails first")
    [view] = views(env)
    assert view["title"] == "Social mail" and row_subjects(view) == ["You were tagged"]


def test_an_empty_group_says_so(env, box, no_model):
    say(env, "health mails first")
    assert friday_lines(env) == ["There is no health mail today."]
    assert views(env)[-1]["rows"] == []


def test_next_moves_to_the_next_non_empty_group_and_wraps(env, box, no_model):
    say(env, "bank mails first")
    say(env, "next")
    assert views(env)[-1]["title"] == "Bill mail"
    assert friday_lines(env)[-1] == "1 bill mail today. It is on the screen."
    say(env, "next")                                 # health and LinkedIn are empty: social is next
    assert views(env)[-1]["title"] == "Social mail"
    say(env, "next")
    assert views(env)[-1]["title"] == "Promotions mail"
    say(env, "next")
    assert views(env)[-1]["title"] == "Other mail"
    say(env, "next")                                 # wraps round to bank
    assert views(env)[-1]["title"] == "Bank mail"


def test_next_without_a_recent_session_is_an_ordinary_request(env, box, no_model):
    say(env, "next")
    assert views(env) == []
    assert box.posts == []


def test_next_after_ten_minutes_is_an_ordinary_request(env, box, no_model):
    say(env, "bank mails first")
    env.j.mail_group["at"] -= 601
    before = len(views(env))
    say(env, "next")
    assert len(views(env)) == before


def test_skipped_mail_leaves_the_group_views_but_plain_mail_still_shows_it(env, box, no_model):
    mail_actions.apply("skip", [{"id": "g2", "inbox": True, "unread": True}], "b1")
    say(env, "bank mails first")
    assert row_subjects(views(env)[-1]) == ["Account balance update, starred", "Your account balance for March"]
    assert friday_lines(env)[-1] == "2 bank mails today. They are on the screen."
    say(env, "check my mail")
    assert any(r["main"] == "Card transaction alert" for r in views(env)[-1]["rows"])


def test_archive_these_asks_first_and_only_yes_changes_gmail(env, box, no_model):
    say(env, "bank mails first")
    say(env, "archive these")
    assert friday_lines(env)[-1] == "Archive 3 bank mails?"
    assert changes(box) == []
    say(env, "yes")
    assert len(changes(box)) == 3
    assert all("INBOX" not in box.labels(mid) for mid in ("g1", "g2", "g3"))
    result = last_result(env)
    assert result["message"] == "Archived 3 mails. Left: 1 bill, 1 social, 1 promotional, 1 other."
    assert len(result["removed"]) == 3 and result["undo"] is True
    assert SENTINEL not in json.dumps(result)


def test_no_leaves_everything_as_it_was(env, box, no_model):
    say(env, "bank mails first")
    say(env, "trash these")
    assert friday_lines(env)[-1].startswith("Move 2 bank mails to Trash?")
    say(env, "no")
    assert friday_lines(env)[-1] == "Nothing was changed."
    assert changes(box) == []


def test_trash_leaves_the_starred_mail_out_and_says_so(env, box, no_model):
    say(env, "bank mails first")
    say(env, "delete them")
    assert friday_lines(env)[-1] == "Move 2 bank mails to Trash? 1 protected one stays."
    say(env, "yes")
    trashed = [url for url, _ in changes(box) if url.endswith("/trash")]
    assert len(trashed) == 2
    assert box.labels("g3") == ["INBOX", "STARRED"]


def test_mark_read_changes_the_bold_rows_and_nothing_else(env, box, no_model):
    say(env, "bank mails first")
    say(env, "mark these as read")
    say(env, "yes")
    assert "UNREAD" not in box.labels("g1")
    assert friday_lines(env)[-1].startswith("Marked 2 mails read.")


def test_skip_changes_nothing_on_google_and_takes_the_mails_off_the_table(env, box, no_model):
    say(env, "bank mails first")
    say(env, "skip these")
    assert friday_lines(env)[-1] == "Skip 3 bank mails?"
    say(env, "yes")
    assert changes(box) == []
    assert mail_actions.skipped_ids() == {"g1", "g2", "g3"}
    assert last_result(env)["removed"] and last_result(env)["undo"] is True


def test_skip_is_undone_without_a_call(env, box, no_model):
    say(env, "bank mails first")
    say(env, "skip these")
    say(env, "yes")
    box.fake.calls.clear()
    hud_undo(env)
    assert mail_actions.skipped_ids() == set()
    assert box.fake.calls == []


def hud_undo(env):
    run(env, lambda: asyncio.wait_for(env.j.mail_message({"type": "google_undo", "scope": "last"}), TIMEOUT))


def test_nothing_to_do_says_so_without_a_question(env, box, no_model):
    say(env, "health mails first")
    say(env, "archive these")
    assert friday_lines(env)[-1] == "Nothing to change in these mails."
    assert env.j.asks.current() is None


def test_an_action_without_a_recent_group_is_an_ordinary_request(env, box, no_model):
    say(env, "archive these")
    assert env.j.asks.current() is None
    assert box.posts == [] and changes(box) == []


def test_an_action_after_the_group_left_the_screen_is_an_ordinary_request(env, box, no_model):
    say(env, "bank mails first")
    env.j.mail_view = None
    say(env, "archive these")
    assert env.j.asks.current() is None


def test_read_only_sign_in_refuses_archive_but_skip_works(env, box, monkeypatch, no_model):
    monkeypatch.setattr(google_auth, "can_change_mail", lambda: False)
    say(env, "bank mails first")
    say(env, "archive these")
    assert friday_lines(env)[-1] == google_auth.CHANGE_TEXT
    assert env.j.asks.current() is None
    say(env, "skip these")
    assert friday_lines(env)[-1] == "Skip 3 bank mails?"
    say(env, "yes")
    assert changes(box) == []
    assert mail_actions.skipped_ids() == {"g1", "g2", "g3"}


def test_a_busy_mail_job_refuses_the_yes_without_a_change(env, box, no_model):
    say(env, "bank mails first")
    say(env, "archive these")
    env.j.mail_job_lock.acquire()
    try:
        say(env, "yes")
    finally:
        env.j.mail_job_lock.release()
    assert friday_lines(env)[-1] == server.BUSY_MAIL_TEXT
    assert changes(box) == []


def test_all_in_this_view_acts_on_the_group_only(env, box, no_model):
    say(env, "bill mails first")
    run(env, lambda: asyncio.wait_for(env.j.mail_message(
        {"type": "google_action", "view": env.j.mail_view["id"], "action": "read", "all": True}), TIMEOUT))
    confirm = [m for m in env.sent if m.get("type") == "google_confirm"][-1]
    assert confirm["count"] == 1 and confirm["action"] == "read"
    token = confirm["token"]
    run(env, lambda: asyncio.wait_for(env.j.mail_message(
        {"type": "google_confirm_yes", "token": token}), TIMEOUT))
    assert "UNREAD" not in box.labels("g4")
    assert "UNREAD" in box.labels("g1")


def test_the_daily_summary_leaves_skipped_mail_out_but_keeps_its_counts(env, box, monkeypatch, no_model, tmp_path):
    mail_actions.apply("skip", [{"id": "g7", "inbox": True, "unread": True}], "b1")
    _, view = server.daily.build()
    subjects = [r["main"] for r in view["rows"] if r["sub"] == "Mail"]
    assert "Lunch on Sunday" not in subjects and "Your electricity bill" in subjects


def test_group_turns_are_private_and_never_reach_a_model_or_the_store(env, box, monkeypatch, no_model):
    stored, logged = [], []
    monkeypatch.setattr(conversations, "exchange", lambda *a, **k: stored.append(a))
    monkeypatch.setattr(server.Friday, "log", lambda self, *a, **k: logged.append(a))
    say(env, "bank mails first")
    say(env, "archive these")
    say(env, "yes")
    say(env, "next")
    assert stored == [] and logged == []


def test_leave_questions_ends_the_group_session(env, box, no_model):
    say(env, "bank mails first")
    run(env, lambda: asyncio.wait_for(env.j.leave_questions(), TIMEOUT))
    assert env.j.mail_group is None
    say(env, "archive these")
    assert env.j.asks.current() is None


def test_the_picker_opens_a_group(env, box, monkeypatch, no_model):
    monkeypatch.setattr(settings, "understand_wordings", lambda: True)
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("show_mail", {"which": "bills"}))
    say(env, "show me the stuff from the power company")
    assert views(env)[-1]["title"] == "Bill mail"
    assert friday_lines(env)[-1] == "1 bill mail today. It is on the screen."


def test_a_yes_on_a_work_computer_changes_nothing(env, box, monkeypatch, no_model):
    say(env, "bank mails first")
    say(env, "archive these")
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    say(env, "yes")
    assert changes(box) == []
    assert friday_lines(env)[-1] == settings.off_text("Google").replace("।", ".")
