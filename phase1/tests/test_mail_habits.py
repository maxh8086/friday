"""mail_habits (M2): Friday counts what you do with mail. A fake Gmail answers every call; the database and the
mail list are in a temporary folder (conftest). Made-up mail only: no real Google, no model, no sound."""

import logging
import sqlite3
import time
import urllib.parse
from contextlib import closing
from datetime import datetime

import pytest

import google_auth
import google_fakes
import kb_commands
import kb_store
import mail
import mail_actions
import mail_habits
from google_fakes import json_reply

NOW = time.time() - 7200          # the tests' "now"; mail_actions stamps the real clock, which is later than this
DAY = 86400
API = "https://gmail.googleapis.com/gmail/v1/users/me"
PROFILE = API + "/profile"
HISTORY = API + "/history"
MESSAGES = API + "/messages/"
ACME = "Acme Deals <deals@acme.example>"


class Gmail:
    """Made-up mail. history_status 404 means Gmail no longer keeps the history."""

    def __init__(self, monkeypatch):
        self.google = google_fakes.install(monkeypatch)
        google_fakes.connect()
        self.mails = {}
        self.pages = {}
        self.history_status = 200
        self.history_id = "500"
        self.gone, self.broken = set(), set()
        self.posted = []           # (mail id, path, friday rows for that mail at the moment of the call)
        self.google.route(PROFILE, self._profile)
        self.google.route(HISTORY, self._history)
        self.google.route(MESSAGES, self._message)

    def add(self, mid, labels=("INBOX", "UNREAD"), thread=None, sender=ACME, subject="Summer sale", received=None):
        self.mails[mid] = {"thread": thread or "t-" + mid, "labels": list(labels), "sender": sender,
                           "subject": subject, "received": NOW - 3600 if received is None else received}
        return mid

    def thread(self, mid):
        return self.mails[mid]["thread"]

    def labels(self, mid):
        return self.mails[mid]["labels"]

    def _profile(self, method, url, headers, body):
        return json_reply({"historyId": self.history_id})

    def _history(self, method, url, headers, body):
        if self.history_status != 200:
            return json_reply({"error": "gone"}, self.history_status)
        token = (urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("pageToken") or [None])[0]
        return json_reply(self.pages[token])

    def _message(self, method, url, headers, body):
        rest = urllib.parse.urlsplit(url).path.split("/messages/", 1)[1]
        mid = rest.split("/")[0]
        if method == "POST":
            self.posted.append((mid, rest, db("SELECT COUNT(*) FROM mail_action WHERE msg_id = ? AND actor = 'friday'",
                                              mid)[0][0]))
            return json_reply({})
        if mid in self.gone:
            return json_reply({"error": "gone"}, 404)
        if mid in self.broken:
            return json_reply({"error": "broken"}, 500)
        item = self.mails[mid]
        return json_reply({"id": mid, "threadId": item["thread"], "labelIds": item["labels"],
                           "internalDate": str(int(item["received"] * 1000)),
                           "payload": {"headers": [{"name": "From", "value": item["sender"]},
                                                   {"name": "Subject", "value": item["subject"]}]}})


@pytest.fixture
def gmail(monkeypatch):
    return Gmail(monkeypatch)


def db(sql, *args):
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        return conn.execute(sql, args).fetchall()


def rec(gmail, new=(), added=(), removed=()):
    """One history record. new: (id, labels) pairs of added mails; added and removed: (id, labels) pairs."""
    out = {}
    if new:
        out["messagesAdded"] = [{"message": {"id": m, "threadId": gmail.thread(m), "labelIds": list(l)}}
                                for m, l in new]
    if added:
        out["labelsAdded"] = [{"message": {"id": m, "threadId": gmail.thread(m), "labelIds": gmail.labels(m)},
                               "labelIds": list(l)} for m, l in added]
    if removed:
        out["labelsRemoved"] = [{"message": {"id": m, "threadId": gmail.thread(m), "labelIds": gmail.labels(m)},
                                 "labelIds": list(l)} for m, l in removed]
    return out


def run(gmail, records, now=NOW + 100, history_id="501"):
    gmail.pages = {None: {"history": records, "historyId": history_id}}
    return mail_habits.sync(now=now)


def first_run(gmail, now=NOW):
    return mail_habits.sync(now=now)


def learn(gmail, *mids, now=NOW + 10):
    """Saves mails the way Gmail reports them new (after the first run)."""
    return run(gmail, [rec(gmail, new=[(m, gmail.labels(m)) for m in mids])], now=now)


def you(action):
    return [r[0] for r in db("SELECT msg_id FROM mail_action WHERE actor = 'you' AND action = ? ORDER BY msg_id",
                             action)]


def counted(what):
    return db("SELECT COALESCE(SUM(count), 0) FROM daily_count WHERE what = ?", what)[0][0]


def changes(gmail):
    """The calls that changed mail (none is expected from a sync)."""
    return [c for c in gmail.google.calls if c[0] == "POST" and c[1].startswith(MESSAGES)]


def api_calls(gmail):
    return [c for c in gmail.google.calls if not c[1].startswith(google_auth.TOKEN_URL)]


# ---------------------------------------------------------------------------
# Sync: the first run, the position, not connected, the lock
# ---------------------------------------------------------------------------
def test_first_run_saves_only_the_position(gmail):
    gmail.add("m1")
    assert first_run(gmail) is not None
    assert [c[1] for c in api_calls(gmail)] == [PROFILE]
    assert db("SELECT value FROM meta WHERE key = 'mail_history_id'") == [("500",)]
    assert float(db("SELECT value FROM meta WHERE key = 'mail_learning_since'")[0][0]) == NOW
    assert db("SELECT COUNT(*) FROM mail_item")[0][0] == 0


def test_nothing_happens_when_google_is_not_connected(gmail, monkeypatch):
    monkeypatch.setattr(google_auth, "status", lambda: "signed_out")
    assert mail_habits.sync(now=NOW) is None
    assert gmail.google.calls == []


def test_a_sync_already_running_does_nothing(gmail):
    first_run(gmail)
    assert mail_habits.LOCK.acquire(blocking=False)
    try:
        assert mail_habits.sync(now=NOW + 100) is None
    finally:
        mail_habits.LOCK.release()
    assert api_calls(gmail) == [api_calls(gmail)[0]]      # only the profile call from the first run


# ---------------------------------------------------------------------------
# What is saved, and the categories
# ---------------------------------------------------------------------------
def test_a_new_mail_is_saved_without_its_text_and_counted_as_received(gmail):
    first_run(gmail)
    gmail.add("m1")
    learn(gmail, "m1")
    assert db("SELECT subject, category, unread, inbox, trash FROM mail_item") == [("Summer sale", "primary", 1, 1, 0)]
    assert counted("received") == 1
    assert kb_store.search("Summer") == []


@pytest.mark.parametrize("label, category", [
    ("SPAM", "spam"), ("CATEGORY_PROMOTIONS", "promotions"), ("CATEGORY_SOCIAL", "social"),
    ("CATEGORY_UPDATES", "updates"), ("CATEGORY_FORUMS", "forums"), ("CATEGORY_PERSONAL", "primary"),
])
def test_the_category_comes_from_the_gmail_label(gmail, label, category):
    first_run(gmail)
    gmail.add("m1", labels=("INBOX", label))
    learn(gmail, "m1")
    assert db("SELECT category FROM mail_item WHERE msg_id = 'm1'") == [(category,)]


def test_drafts_and_chats_are_ignored(gmail):
    first_run(gmail)
    gmail.add("d1", labels=("DRAFT",))
    gmail.add("c1", labels=("CHAT", "INBOX"))
    learn(gmail, "d1", "c1")
    assert db("SELECT COUNT(*) FROM mail_item")[0][0] == 0
    assert counted("received") == 0


def test_a_sent_mail_is_never_saved_and_counts_as_replied_on_the_thread(gmail):
    first_run(gmail)
    gmail.add("m1", thread="t1")
    learn(gmail, "m1")
    gmail.add("s1", labels=("SENT",), thread="t1")
    run(gmail, [rec(gmail, new=[("s1", ["SENT"])])], now=NOW + 100)
    assert you("replied") == ["m1"]
    assert db("SELECT msg_id FROM mail_item ORDER BY msg_id") == [("m1",)]


# ---------------------------------------------------------------------------
# Your actions
# ---------------------------------------------------------------------------
def test_trash_restore_archive_and_read_are_counted_once_each(gmail):
    first_run(gmail)
    for mid in ("m1", "m2", "m3", "m4"):
        gmail.add(mid)
    learn(gmail, "m1", "m2", "m3", "m4")
    records = [
        rec(gmail, added=[("m1", ["TRASH"])]),
        rec(gmail, added=[("m1", ["TRASH"])]),          # the same change twice: still one
        rec(gmail, removed=[("m2", ["INBOX"])]),        # archive
        rec(gmail, removed=[("m3", ["UNREAD"])]),       # read
        rec(gmail, removed=[("m4", ["TRASH"])]),        # restore
    ]
    gmail.mails["m4"]["labels"] = ["INBOX"]
    assert run(gmail, records) is not None
    assert you("trash") == ["m1"]
    assert you("archive") == ["m2"]
    assert you("read") == ["m3"]
    assert you("restore") == ["m4"]
    assert db("SELECT COUNT(*) FROM mail_action WHERE actor = 'you' AND action = 'trash'")[0][0] == 1


def test_an_archive_is_not_counted_when_the_mail_was_also_trashed(gmail):
    first_run(gmail)
    gmail.add("m1")
    learn(gmail, "m1")
    run(gmail, [rec(gmail, added=[("m1", ["TRASH"])], removed=[("m1", ["INBOX"])])])
    assert you("trash") == ["m1"]
    assert you("archive") == []


def test_mail_fetch_returns_the_labels_and_the_time_it_arrived(gmail):
    gmail.add("m1", labels=("INBOX", "UNREAD"), received=NOW - 3600)
    row = mail.fetch("m1")
    assert row["labels"] == ["INBOX", "UNREAD"]
    assert abs(row["received"] - (NOW - 3600)) < 1


def test_bulk_changes_are_not_counted_but_the_state_is_kept(gmail):
    first_run(gmail)
    ids = [f"b{i}" for i in range(21)]
    for mid in ids:
        gmail.add(mid, labels=("TRASH",))
    run(gmail, [rec(gmail, added=[(m, ["TRASH"]) for m in ids])])
    assert you("trash") == []
    assert db("SELECT COUNT(*) FROM mail_item WHERE trash = 1")[0][0] == 21


def test_twenty_changes_in_one_record_are_still_counted(gmail):
    first_run(gmail)
    ids = [f"b{i}" for i in range(20)]
    for mid in ids:
        gmail.add(mid)
    run(gmail, [rec(gmail, added=[(m, ["TRASH"]) for m in ids])])
    assert len(you("trash")) == 20


def test_a_bulk_change_across_records_is_ignored_when_the_last_sync_was_recent(gmail):
    first_run(gmail, now=NOW)
    ids = [f"r{i}" for i in range(22)]
    for mid in ids:
        gmail.add(mid)
    records = [rec(gmail, added=[(m, ["TRASH"]) for m in ids[:11]]),
               rec(gmail, added=[(m, ["TRASH"]) for m in ids[11:]])]
    run(gmail, records, now=NOW + 300)                  # 300 s after the last sync: under 600 s
    assert you("trash") == []


def test_the_same_bulk_change_counts_when_the_last_sync_was_long_ago(gmail):
    first_run(gmail, now=NOW)
    ids = [f"r{i}" for i in range(22)]
    for mid in ids:
        gmail.add(mid)
    records = [rec(gmail, added=[(m, ["TRASH"]) for m in ids[:11]]),
               rec(gmail, added=[(m, ["TRASH"]) for m in ids[11:]])]
    run(gmail, records, now=NOW + 700)
    assert len(you("trash")) == 22


def test_an_action_is_counted_at_most_once_per_sync(gmail):
    first_run(gmail)
    gmail.add("m1")
    run(gmail, [rec(gmail, added=[("m1", ["TRASH"])]), rec(gmail, added=[("m1", ["TRASH"])])])
    assert you("trash") == ["m1"]


# ---------------------------------------------------------------------------
# Friday's own changes are never counted
# ---------------------------------------------------------------------------
def test_friday_changes_are_not_counted_but_the_saved_state_is_updated(gmail):
    first_run(gmail)
    gmail.add("m1")
    learn(gmail, "m1")
    mail_habits.note_friday(["m1"], now=NOW + 50)
    run(gmail, [rec(gmail, added=[("m1", ["TRASH"])])])
    assert you("trash") == []
    assert db("SELECT trash FROM mail_item WHERE msg_id = 'm1'") == [(1,)]


def test_friday_changes_older_than_five_minutes_before_the_last_sync_are_counted(gmail):
    first_run(gmail)
    gmail.add("m1")
    learn(gmail, "m1")
    mail_habits.note_friday(["m1"], now=NOW - 1000)
    run(gmail, [rec(gmail, added=[("m1", ["TRASH"])])])
    assert you("trash") == ["m1"]


def test_friday_trash_archive_read_and_undo_are_counted_zero_times(gmail):
    first_run(gmail)
    gmail.add("m1")
    learn(gmail, "m1")
    rows = [mail.fetch("m1")]
    assert mail_actions.apply("trash", rows, "b1") == (["m1"], [])
    assert mail_actions.apply("read", [dict(rows[0], unread=True)], "b2") == (["m1"], [])
    assert mail_actions.undo("last") == (1, 0)
    assert gmail.posted and all(friday_rows >= 1 for _, _, friday_rows in gmail.posted)
    gmail.mails["m1"]["labels"] = ["INBOX", "UNREAD"]
    run(gmail, [rec(gmail, added=[("m1", ["TRASH"])]), rec(gmail, removed=[("m1", ["UNREAD"])]),
                rec(gmail, removed=[("m1", ["TRASH"])]), rec(gmail, added=[("m1", ["UNREAD"])])],
        now=NOW + 100)
    assert you("trash") == [] and you("read") == [] and you("restore") == [] and you("archive") == []


def test_note_friday_never_raises(tmp_path, monkeypatch):
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    monkeypatch.setattr(kb_store, "PATH", blocker / "memory.db")
    assert mail_habits.note_friday(["m1"]) is None


# ---------------------------------------------------------------------------
# Failures and gaps
# ---------------------------------------------------------------------------
def test_a_failed_fetch_writes_nothing(gmail):
    first_run(gmail)
    gmail.add("m1")
    gmail.add("m2")
    gmail.broken.add("m1")
    assert run(gmail, [rec(gmail, new=[("m1", ["INBOX"]), ("m2", ["INBOX"])])]) is None
    assert db("SELECT value FROM meta WHERE key = 'mail_history_id'") == [("500",)]
    assert db("SELECT COUNT(*) FROM mail_item")[0][0] == 0
    assert counted("received") == 0


def test_a_mail_deleted_for_good_is_skipped(gmail):
    first_run(gmail)
    gmail.add("m1")
    gmail.add("m2")
    gmail.gone.add("m1")
    assert run(gmail, [rec(gmail, new=[("m1", ["INBOX"]), ("m2", ["INBOX"])])]) is not None
    assert db("SELECT msg_id FROM mail_item") == [("m2",)]


def test_an_expired_history_compares_the_known_mails(gmail):
    first_run(gmail)
    gmail.add("m1", labels=("INBOX", "UNREAD"))
    gmail.add("m2", labels=("INBOX",))
    learn(gmail, "m1", "m2")
    gmail.history_status = 404
    gmail.history_id = "900"
    gmail.mails["m1"]["labels"] = ["TRASH", "UNREAD"]
    gmail.mails["m2"]["labels"] = []
    gmail.pages = {}
    assert mail_habits.sync(now=NOW + 100) is not None
    assert you("trash") == ["m1"]
    assert you("archive") == ["m2"]
    assert db("SELECT value FROM meta WHERE key = 'mail_history_id'") == [("900",)]
    assert float(db("SELECT value FROM meta WHERE key = 'mail_gap_at'")[0][0]) == NOW + 100
    assert changes(gmail) == []


def test_error_text_and_mail_content_stay_out_of_the_log_and_the_memory(gmail, caplog):
    caplog.set_level(logging.DEBUG)
    first_run(gmail)
    gmail.add("m1", sender="Zed <zed@secret.example>", subject="Secret subject XYZ")
    gmail.broken.add("m1")
    assert run(gmail, [rec(gmail, new=[("m1", ["INBOX"])])]) is None
    gmail.broken.clear()
    gmail.add("m2", sender="Zed <zed@secret.example>", subject="Secret subject XYZ")
    assert run(gmail, [rec(gmail, new=[("m2", ["INBOX"])])], now=NOW + 200) is not None
    assert "Secret" not in caplog.text and "zed@" not in caplog.text
    assert db("SELECT COUNT(*) FROM search_text")[0][0] == 0
    assert db("SELECT COUNT(*) FROM thing")[0][0] == 0
    assert db("SELECT COUNT(*) FROM alias")[0][0] == 0
    assert db("SELECT COUNT(*) FROM link")[0][0] == 0


def test_subjects_are_blanked_after_ninety_days(gmail):
    first_run(gmail)
    gmail.add("m1")
    learn(gmail, "m1")
    run(gmail, [], now=NOW + 91 * DAY)
    assert db("SELECT subject FROM mail_item WHERE msg_id = 'm1'") == [("",)]


def test_old_mail_and_old_friday_rows_are_pruned(tmp_path):
    now = NOW
    old, recent = now - 401 * DAY, now - 10 * DAY
    kb_store.write_sync(
        mails=[{"msg_id": "old", "thread_id": "t", "address": ACME, "name": "A", "category": "primary",
                "subject": "old", "received_at": old, "unread": 0, "inbox": 0, "trash": 1},
               {"msg_id": "new", "thread_id": "t", "address": ACME, "name": "A", "category": "primary",
                "subject": "new", "received_at": recent, "unread": 0, "inbox": 0, "trash": 0}],
        actions=[{"msg_id": "old", "action": "trash", "actor": "you", "at": old},
                 {"msg_id": "f-old", "action": "change", "actor": "friday", "at": now - 46 * DAY},
                 {"msg_id": "f-new", "action": "change", "actor": "friday", "at": now - 10 * DAY}],
        counts=[{"day": "2025-01-01", "what": "received", "category": "primary", "address": ACME, "n": 1},
                {"day": "2026-12-20", "what": "received", "category": "primary", "address": ACME, "n": 1}])
    kb_store.prune(now)
    assert db("SELECT msg_id FROM mail_item") == [("new",)]
    assert db("SELECT msg_id FROM mail_action ORDER BY msg_id") == [("f-new",)]
    assert db("SELECT day FROM daily_count") == [("2026-12-20",)]


# ---------------------------------------------------------------------------
# Habits, forgetting, due, background
# ---------------------------------------------------------------------------
def test_habits_count_what_you_did_per_sender_and_category(gmail):
    first_run(gmail)
    ids = ["m1", "m2", "m3", "m4"]
    for mid in ids:
        gmail.add(mid)
    learn(gmail, *ids)
    run(gmail, [rec(gmail, added=[("m1", ["TRASH"]), ("m2", ["TRASH"])]), rec(gmail, removed=[("m3", ["INBOX"])])])
    assert db("SELECT seen, matched, status FROM habit WHERE action = 'trash'") == [(4, 2, "counting")]
    assert db("SELECT seen, matched FROM habit WHERE action = 'archive'") == [(4, 1)]


def test_due_when_never_synced_or_last_synced_long_ago(gmail):
    assert mail_habits.due(now=NOW) is True
    first_run(gmail)
    assert mail_habits.due(now=NOW + 3600) is False
    assert mail_habits.due(now=NOW + 24 * 3600) is True


def test_a_background_sync_starts_at_most_once_in_five_minutes(monkeypatch):
    started = []
    monkeypatch.setattr(mail_habits, "sync", lambda now=None: started.append(now))
    monkeypatch.setitem(mail_habits.BACKGROUND, "at", None)
    assert mail_habits.start_background(now=NOW) is True
    assert mail_habits.start_background(now=NOW + 100) is False
    assert mail_habits.start_background(now=NOW + 301) is True
    for _ in range(100):
        if len(started) == 2:
            break
        time.sleep(0.01)
    assert len(started) == 2


def test_forgetting_a_sender_removes_what_was_counted(gmail):
    first_run(gmail)
    gmail.add("m1")
    gmail.add("m2")
    learn(gmail, "m1", "m2")
    book = kb_commands.Memory(lambda *a, **k: None, lambda: "test-model", now=lambda: NOW)
    question = book.handle("forget about Acme Deals mails")
    assert question == "Forget what I counted about mail from Acme Deals (2 mails)? Say yes or no."
    assert db("SELECT COUNT(*) FROM mail_item")[0][0] == 2, "nothing is removed before the yes"
    assert book.handle("yes") == "Forgotten."
    assert db("SELECT COUNT(*) FROM mail_item")[0][0] == 0
    assert db("SELECT COUNT(*) FROM mail_sender")[0][0] == 0


def test_a_word_that_covers_several_senders_says_how_many_before_removing(gmail):
    first_run(gmail)
    ids = []
    for i in range(6):
        gmail.add(f"s{i}", sender=f"Acme Deals {i} <d{i}@acme.example>")
        ids.append(f"s{i}")
    learn(gmail, *ids)
    book = kb_commands.Memory(lambda *a, **k: None, lambda: "test-model", now=lambda: NOW)
    assert book.handle("forget about Acme mails").startswith(
        "Forget what I counted about mail from 6 senders matching Acme (6 mails)?")
    assert db("SELECT COUNT(*) FROM mail_item")[0][0] == 6


def test_forgetting_a_fact_also_removes_its_daily_counts():
    fact = kb_store.remember({"subject": {"name": "Ravi", "type": "Person", "other_names": []},
                              "link": "helps_with",
                              "object": {"name": "SVM", "type": "Project", "other_names": []}},
                             "Ravi helps with SVM.", now=NOW)
    tid = db("SELECT id FROM thing WHERE name = 'Ravi'")[0][0]
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        conn.execute("INSERT INTO daily_count (day, what, category, sender_id, thing_id, count) "
                     "VALUES ('2026-12-29', 'ask', NULL, NULL, ?, 3)", (tid,))
        conn.commit()
    kb_store.forget([fact.id])
    assert db("SELECT COUNT(*) FROM daily_count WHERE thing_id = ?", tid)[0][0] == 0


# ----- found in review -----------------------------------------------------------
@pytest.mark.parametrize("own", ["SENT", "DRAFT"])
def test_a_label_change_on_your_own_sent_mail_or_draft_saves_nothing(gmail, own):
    first_run(gmail)
    gmail.add("s1", labels=(own, "TRASH"), sender="Me <me@example.org>", subject="My own words")

    run(gmail, [rec(gmail, added=[("s1", ["TRASH"])], removed=[("s1", ["UNREAD"])])])

    assert db("SELECT COUNT(*) FROM mail_item")[0][0] == 0
    assert you("trash") == [] and you("read") == []


def test_a_sent_mail_that_history_lists_without_labels_is_still_a_reply(gmail):
    first_run(gmail)
    gmail.add("m1")
    learn(gmail, "m1")
    gmail.add("s2", labels=("SENT",), thread=gmail.thread("m1"), sender="Me <me@example.org>")

    run(gmail, [rec(gmail, new=[("s2", [])])], now=NOW + 1000, history_id="502")

    assert [r[0] for r in db("SELECT msg_id FROM mail_item")] == ["m1"]
    assert you("replied") == ["m1"]


def test_reporting_spam_is_not_counted_as_an_archive(gmail):
    first_run(gmail)
    gmail.add("m1")
    learn(gmail, "m1")
    gmail.mails["m1"]["labels"] = ["SPAM"]

    run(gmail, [rec(gmail, added=[("m1", ["SPAM"])], removed=[("m1", ["INBOX"])])], now=NOW + 1000, history_id="502")

    assert you("archive") == []


def test_a_history_too_long_to_read_is_compared_instead_and_the_sync_moves_on(gmail, monkeypatch):
    first_run(gmail)
    monkeypatch.setattr(mail_habits, "MAX_PAGES", 1)
    gmail.pages = {None: {"history": [], "historyId": "900", "nextPageToken": "more"}}
    gmail.history_id = "901"

    result = mail_habits.sync(now=NOW + 1000)

    assert result["gap"] is True
    assert kb_store.meta_get("mail_history_id") == "901"


def test_many_new_mails_soon_after_a_sync_are_all_counted_as_received(gmail):
    first_run(gmail)
    mids = [gmail.add(f"n{i}") for i in range(25)]

    run(gmail, [rec(gmail, new=[(m, gmail.labels(m))]) for m in mids], now=NOW + 60)

    assert counted("received") == 25


def test_after_a_gap_many_reads_are_counted(gmail):
    first_run(gmail)
    mids = [gmail.add(f"g{i}") for i in range(25)]
    learn(gmail, *mids)
    for mid in mids:
        gmail.mails[mid]["labels"] = ["INBOX"]
    gmail.history_status = 404

    mail_habits.sync(now=NOW + 5000)

    assert len(you("read")) == 25


def test_a_mail_without_an_arrival_time_is_not_pruned_at_once(gmail):
    first_run(gmail)
    gmail.add("m1", received=0)

    learn(gmail, "m1")

    assert db("SELECT subject FROM mail_item WHERE msg_id = 'm1'") == [("Summer sale",)]


def test_a_reply_is_counted_even_on_a_mail_friday_changed(gmail):
    first_run(gmail)
    gmail.add("m1")
    learn(gmail, "m1")
    mail_habits.note_friday(["m1"], now=NOW + 20)
    gmail.add("s1", labels=("SENT",), thread=gmail.thread("m1"), sender="Me <me@example.org>")

    run(gmail, [rec(gmail, new=[("s1", ["SENT"])])], now=NOW + 100, history_id="502")

    assert you("replied") == ["m1"]


@pytest.mark.parametrize("who, name", [("my email", "my email"), ("the mail", "the mail"), ("मेरे मेल", "मेरे मेल"),
                                       ("Acme Deals mails", "Acme Deals"), ("mail from Acme Deals", "Acme Deals")])
def test_only_a_real_name_is_cut_out_of_a_mail_request(who, name):
    assert kb_commands._mail_name(who) == name


def test_forget_about_me_never_offers_mail_senders(gmail):
    first_run(gmail)
    gmail.add("m1", sender="Me <me@example.org>")
    learn(gmail, "m1")
    book = kb_commands.Memory(None, lambda: "test-model")

    assert "mail" not in book.handle("forget about me").lower()


def test_the_daily_sync_runs_soon_after_start(monkeypatch):
    import asyncio
    import server
    waits, synced = [], []

    async def fake_sleep(seconds):
        waits.append(seconds)
        if len(waits) > 1:
            raise asyncio.CancelledError

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(mail_habits, "due", lambda now=None: True)
    monkeypatch.setattr(mail_habits, "sync", lambda now=None: synced.append(1))

    ticks = []

    class Stub:                     # the loop's own step for the mail rules is stubbed here (see test_mail_rules_server)
        cdsl_notice = False         # the CDSL scan step of the same loop (see test_cdsl_server)

        async def _cdsl_tick(self):
            pass

        async def mail_rules_tick_safely(self):
            ticks.append(1)

        async def summaries_tick_safely(self):   # the habit summaries step (M5b), stubbed here
            pass

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(server.Friday.mail_loop(Stub()))

    assert waits == [60, 3600] and synced == [1] and ticks == [1]


def test_tests_never_start_a_real_background_sync():
    assert mail_habits.start_background() is False
