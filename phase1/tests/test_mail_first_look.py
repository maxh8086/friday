"""
The mail first look (mail_first_look.py) and the parts it needs: why a mail is protected (mail.py), the saved choices
(kb_store.py), the tag action with its undo (mail_actions.py, google_auth.post), the tags you add counted (mail_habits.py)
and the daily summary with a tag change. A fake Gmail answers every call; made-up mail only (example.com and
example.org); no network, no real data folder.
"""

import json
import sqlite3
import time
import urllib.parse
from contextlib import closing

import pytest

import daily
import google_auth
import kb_store
import mail
import mail_actions
import mail_first_look as fl
import mail_habits
from google_fakes import install, connect, json_reply

API = "https://gmail.googleapis.com/gmail/v1/users/me"
DAY = 86400
BASE = 1_750_000_000.0          # made-up arrival time of the newest mail
STATE_LABEL = {"trash": ["TRASH"], "spam": ["SPAM"], "inbox": ["INBOX"], "archived": []}
CATEGORY_LABEL = {"promotions": "CATEGORY_PROMOTIONS", "social": "CATEGORY_SOCIAL", "main": None}


def mk(mid, address="deals@example.com", state="archived", days=0.0, unread=False, category="main", tags=(),
       subject="Summer sale", starred=False, important=False, thread=None):
    """One mail as mail.fetch returns it (already read: no Google call)."""
    labels = list(STATE_LABEL[state])
    if unread:
        labels.append("UNREAD")
    if CATEGORY_LABEL[category]:
        labels.append(CATEGORY_LABEL[category])
    if starred:
        labels.append("STARRED")
    if important:
        labels.append("IMPORTANT")
    labels += list(tags)
    return {"id": mid, "thread": thread or "t-" + mid, "sender": address.split("@")[0].title(), "address": address,
            "subject": subject, "unread": unread, "inbox": "INBOX" in labels, "starred": starred,
            "important": important, "category": category, "linkedin": False, "labels": labels,
            "received": BASE + days * DAY}


def many(address, n, span=10.0, **kw):
    """n mails from one sender: the first on day 0, the last on day span."""
    return [mk(f"{address}-{i}", address=address, days=span * i / max(n - 1, 1), **kw) for i in range(n)]


def groups(screen):
    return {g["key"]: g["rows"] for g in screen["groups"]}


def key_of(screen):
    return {r["address"]: r["key"] for g in screen["groups"] for r in g["rows"]}


class Gmail:
    """A made-up mailbox. fail maps a mail id to the status its metadata call answers with. page_size sets how many
    mails one list call returns. Every call is recorded in google.calls (the install helper's fake)."""

    def __init__(self, monkeypatch):
        self.google = install(monkeypatch)
        connect()
        self.messages = {}          # id -> made-up metadata, in the order Gmail lists them (newest first)
        self.sent_threads = []
        self.email = "Me@Example.com"
        self.page_size = 500
        self.fail = {}
        self.list_calls = []
        self.user_labels = [{"id": "Label_1", "name": "Clients", "type": "user"},
                            {"id": "CATEGORY_X", "name": "X", "type": "system"}]
        self.google.route(API, self._route)

    def add(self, mid, labels=(), sender="Deals <deals@example.com>", subject="Summer sale", thread=None):
        self.messages[mid] = {"labels": list(labels), "sender": sender, "subject": subject,
                              "thread": thread or "t-" + mid, "received": BASE - 3600}

    def _route(self, method, url, headers, body=None):
        if method != "GET":
            raise AssertionError("the first look only reads mail")
        path, _, query = url.partition("?")
        params = urllib.parse.parse_qs(query)
        if path == API + "/profile":
            return json_reply({"emailAddress": self.email, "historyId": "1"})
        if path == API + "/labels":
            return json_reply({"labels": self.user_labels})
        if path == API + "/messages":
            q = params.get("q", [""])[0]
            self.list_calls.append((q, params.get("includeSpamTrash")))
            if q.startswith("in:sent"):
                return json_reply({"messages": [{"id": "s-" + t, "threadId": t} for t in self.sent_threads]})
            ids = list(self.messages)
            start = int(params.get("pageToken", ["0"])[0])
            size = min(int(params.get("maxResults", ["500"])[0]), self.page_size)
            reply = {"messages": [{"id": i, "threadId": self.messages[i]["thread"]}
                                  for i in ids[start:start + size]]}
            if start + size < len(ids):
                reply["nextPageToken"] = str(start + size)
            return json_reply(reply)
        if path.startswith(API + "/messages/"):
            mid = path.rsplit("/", 1)[1]
            if mid in self.fail:
                return json_reply({"error": "made up"}, self.fail[mid])
            m = self.messages.get(mid)
            if m is None:
                return json_reply({"error": "made up"}, 404)
            return json_reply({"id": mid, "threadId": m["thread"], "labelIds": m["labels"],
                               "internalDate": str(int(BASE * 1000)),
                               "payload": {"headers": [{"name": "From", "value": m["sender"]},
                                                       {"name": "Subject", "value": m["subject"]}]}})
        raise AssertionError("unexpected Google call: " + url)


@pytest.fixture
def gmail(monkeypatch):
    return Gmail(monkeypatch)


# ---------------------------------------------------------------------------
# mail.py: why a mail is protected
# ---------------------------------------------------------------------------
def test_protection_gives_the_first_reason_and_protected_agrees():
    linkedin = mk("e", address="messages-noreply@linkedin.com", subject="New comment on your post")
    linkedin["linkedin"] = True
    assert mail.protection(mk("a", starred=True), set()) == "starred"
    assert mail.protection(mk("b", important=True), set()) == "marked important"
    assert mail.protection(mk("c", thread="t-r"), {"t-r"}) == "you replied"
    assert mail.protection(mk("d", subject="Your invoice"), set()) == "bill or security"
    assert mail.protection(linkedin, set()) == "LinkedIn"
    assert mail.protection(mk("f"), set()) == ""
    assert mail.protected(mk("g", starred=True), set()) is True
    assert mail.protected(mk("h"), set()) is False


# ---------------------------------------------------------------------------
# kb_store.py: saved choices, the meta delete, forgetting a sender
# ---------------------------------------------------------------------------
def test_save_choices_keeps_one_row_per_sender_and_action():
    kb_store.save_choices([
        {"address": "deals@example.com", "name": "Deals", "action": "trash", "status": "confirmed", "seen": 12,
         "matched": 11},
        {"address": "news@example.org", "name": "News", "action": "archive", "status": "refused", "seen": 10,
         "matched": 2},
        {"address": "deals@example.com", "name": "Deals", "action": "tag:Label_1", "status": "confirmed",
         "seen": 10, "matched": 9},
    ])
    kb_store.save_choices([{"address": "deals@example.com", "name": "Deals", "action": "trash",
                            "status": "refused", "seen": 12, "matched": 11}])
    assert kb_store.choices() == {("deals@example.com", "trash"): "refused",
                                  ("news@example.org", "archive"): "refused",
                                  ("deals@example.com", "tag:Label_1"): "confirmed"}


def test_meta_delete_and_forget_senders_remove_the_choices():
    kb_store.meta_set("first_look_done", "x@example.com")
    kb_store.meta_delete("first_look_done")
    assert kb_store.meta_get("first_look_done") is None
    kb_store.save_choices([{"address": "deals@example.com", "name": "Deals", "action": "trash",
                            "status": "confirmed", "seen": 12, "matched": 11}])
    ids = [s["id"] for s in kb_store.senders_matching("deals")]
    assert ids
    kb_store.forget_senders(ids)
    assert kb_store.choices() == {}
    assert kb_store.senders_matching("deals") == []


# ---------------------------------------------------------------------------
# google_auth.post: your own labels, nothing else
# ---------------------------------------------------------------------------
def changes(fake):
    """The calls to Gmail's change addresses (the sign-in's token call is a POST too, and is not a change)."""
    return [c for c in fake.posts() if c[1].startswith(mail.LIST_URL)]


@pytest.fixture
def modify(monkeypatch):
    fake = install(monkeypatch)
    connect()
    fake.route(mail.LIST_URL, lambda m, u, h, b: json_reply({}))
    return fake


def test_post_accepts_inbox_unread_and_your_own_labels(modify):
    url = mail.LIST_URL + "/abc123/modify"
    google_auth.post(url, {"addLabelIds": ["Label_1-x"]})
    google_auth.post(url, {"removeLabelIds": ["INBOX", "UNREAD"]})
    assert [json.loads(c[3]) for c in changes(modify)] == [{"addLabelIds": ["Label_1-x"]},
                                                          {"removeLabelIds": ["INBOX", "UNREAD"]}]


@pytest.mark.parametrize("payload", [{"addLabelIds": ["STARRED"]}, {"addLabelIds": ["SPAM"]},
                                     {"addLabelIds": ["TRASH"]}, {"addLabelIds": ["IMPORTANT"]},
                                     {"addLabelIds": ["CATEGORY_PROMOTIONS"]}, {"addLabelIds": ["Label_"]},
                                     {"addLabelIds": ["Label_a b"]}])
def test_post_refuses_every_other_label_before_any_call(modify, payload):
    with pytest.raises(google_auth.GoogleError):
        google_auth.post(mail.LIST_URL + "/abc123/modify", payload)
    assert changes(modify) == []


def test_post_cannot_create_a_label(modify):
    with pytest.raises(google_auth.GoogleError):
        google_auth.post(API + "/labels", {"name": "New"})
    assert changes(modify) == []


# ---------------------------------------------------------------------------
# mail_actions.py: the tag action and its undo
# ---------------------------------------------------------------------------
@pytest.fixture
def log(monkeypatch, tmp_path):
    monkeypatch.setattr(mail_actions, "LOG_FILE", tmp_path / "google" / "google_actions.bin")
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0, 0))
    fake = install(monkeypatch)
    connect()
    fake.route(mail.LIST_URL, lambda m, u, h, b: json_reply({}))
    return fake


def test_tag_adds_your_label_and_undo_removes_only_that_label(log):
    done, failed = mail_actions.apply("tag", [mk("m1", state="inbox")], "b1", label="Label_1")
    assert (done, failed) == (["m1"], [])
    assert json.loads(changes(log)[0][3]) == {"addLabelIds": ["Label_1"]}
    assert [(i, a) for i, a, _ in mail_actions.ours(0)] == [("m1", "tag")]
    assert mail_actions.undo("last") == (1, 0)
    assert len(changes(log)) == 2
    assert json.loads(changes(log)[1][3]) == {"removeLabelIds": ["Label_1"]}


def test_tag_needs_your_label_and_skips_mail_that_has_it(log):
    with pytest.raises(ValueError):
        mail_actions.apply("tag", [mk("m2", state="inbox")], "b2")
    with pytest.raises(ValueError):
        mail_actions.apply("tag", [mk("m2", state="inbox")], "b2", label="STARRED")
    assert changes(log) == []
    tagged = mk("m3", state="inbox", tags=("Label_1",))
    assert mail_actions.apply("tag", [tagged], "b2", label="Label_1") == ([], [])
    assert changes(log) == []


def test_unknown_action_raises_and_is_never_reverted_as_unread(log):
    with pytest.raises(ValueError):
        mail_actions._change("bogus", mk("m4", state="inbox"))
    entry = {"at": time.time(), "batch": "b", "id": "m4", "action": "bogus", "was_unread": True,
             "was_inbox": True}
    with pytest.raises(ValueError):
        mail_actions._revert(entry)
    assert changes(log) == []


def test_old_undo_entries_still_load_and_undo(log):
    assert mail_actions.NEEDED == ("at", "batch", "id", "action", "was_unread", "was_inbox")
    mail_actions._save([{"at": time.time(), "batch": "old", "id": "m5", "action": "archive",
                         "was_unread": False, "was_inbox": True}])
    assert mail_actions.undo("last") == (1, 0)
    assert json.loads(changes(log)[-1][3]) == {"addLabelIds": ["INBOX"]}


def test_daily_summary_handles_a_tag_change(log, monkeypatch):
    monkeypatch.setattr(daily.calendar_read, "today", lambda now=None: {"events": [], "more": False})
    monkeypatch.setattr(daily.mail, "today", lambda now=None: {"mails": [], "more": False})
    mail_actions.apply("tag", [mk("m6", state="inbox")], "b6", label="Label_1")
    spoken, _view = daily.build()
    assert isinstance(spoken, str)
    assert "tag" not in spoken.lower()


# ---------------------------------------------------------------------------
# mail_habits.py: a tag you add is counted; Friday's own is not
# ---------------------------------------------------------------------------
def test_a_tag_you_add_is_counted_and_friday_own_is_not(monkeypatch):
    fake = install(monkeypatch)
    connect()
    now = time.time()
    kb_store.meta_set("mail_history_id", "500")
    kb_store.meta_set("mail_synced_at", repr(now - 3600))
    mail_habits.note_friday(["m-friday"], now - 60)
    records = [{"labelsAdded": [{"message": {"id": "m-you", "threadId": "t1"}, "labelIds": ["Label_1"]}]},
               {"labelsAdded": [{"message": {"id": "m-friday", "threadId": "t2"}, "labelIds": ["Label_1"]}]}]
    fake.route(mail_habits.HISTORY_URL, lambda m, u, h, b: json_reply({"history": records, "historyId": "501"}))
    for mid in ("m-you", "m-friday"):
        fake.route(mail.LIST_URL + "/" + mid, lambda m, u, h, b, mid=mid: json_reply(
            {"id": mid, "threadId": "t", "labelIds": ["INBOX", "Label_1"], "internalDate": str(int(now * 1000)),
             "payload": {"headers": [{"name": "From", "value": "Deals <deals@example.com>"}]}}))
    assert mail_habits.sync(now) is not None
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        rows = conn.execute("SELECT msg_id, action FROM mail_action WHERE action LIKE 'tag%'").fetchall()
    assert rows == [("m-you", "tag:Label_1")]


# ---------------------------------------------------------------------------
# mail_first_look.read and account
# ---------------------------------------------------------------------------
def test_account_is_the_gmail_address_in_lower_case(gmail):
    assert fl.account() == "me@example.com"


def test_read_skips_own_mail_and_finds_replies_and_your_tags(gmail):
    gmail.add("a1", labels=["INBOX", "UNREAD"], thread="t-a")
    gmail.add("a2", labels=["TRASH"], thread="t-a")
    gmail.add("s1", labels=["SENT"], sender="Me <me@example.com>")
    gmail.add("d1", labels=["DRAFT"])
    gmail.add("c1", labels=["CHAT"])
    gmail.add("x1", labels=["SPAM"], sender="Spam <spam@example.org>")
    gmail.sent_threads = ["t-a"]
    result = fl.read()
    assert sorted(r["id"] for r in result["rows"]) == ["a1", "a2", "x1"]
    assert result["replied"] == {"t-a"}
    assert result["tags"] == {"Label_1": "Clients"}
    assert result["capped"] is False and result["missed"] == 0
    assert any(q.startswith("in:anywhere newer_than:30d") and inc == ["true"] for q, inc in gmail.list_calls)
    assert all(c[0] == "GET" for c in gmail.google.calls if c[1].startswith(API))


def test_read_keeps_the_newest_cap_and_says_it_was_capped(gmail, monkeypatch):
    monkeypatch.setattr(fl, "CAP", 3)
    gmail.page_size = 2
    for mid in ("n1", "n2", "n3", "n4", "n5"):
        gmail.add(mid, labels=["INBOX"])
    result = fl.read()
    assert [r["id"] for r in result["rows"]] == ["n1", "n2", "n3"]
    assert result["capped"] is True


def test_read_counts_a_mail_it_cannot_read_after_one_retry(gmail):
    for mid in ("a1", "a2", "a3", "a4"):
        gmail.add(mid, labels=["INBOX"])
    gmail.fail = {"a4": 404}
    result = fl.read()
    assert result["missed"] == 1
    assert sorted(r["id"] for r in result["rows"]) == ["a1", "a2", "a3"]
    assert sum(1 for c in gmail.google.calls if c[1].partition("?")[0].endswith("/a4")) == 2


def test_read_fails_when_more_than_half_cannot_be_read(gmail):
    for mid in ("a1", "a2", "a3"):
        gmail.add(mid, labels=["INBOX"])
    gmail.fail = {"a1": 404, "a2": 404}
    with pytest.raises(google_auth.GoogleError):
        fl.read()


def test_read_lets_a_sign_in_problem_through(gmail, monkeypatch):
    gmail.add("a1", labels=["INBOX"])

    def signed_out(mid):
        raise google_auth.NotConnected("signed out")
    monkeypatch.setattr(mail, "fetch", signed_out)
    with pytest.raises(google_auth.NotConnected):
        fl.read()


# ---------------------------------------------------------------------------
# mail_first_look.analyse: the groups, thresholds, ticks and choices (pure)
# ---------------------------------------------------------------------------
def test_trash_group_needs_ten_promotions_over_a_week_and_ninety_percent():
    rows = many("deals@example.com", 10, span=7.0, state="trash", category="promotions")
    row = groups(fl.analyse(rows, set(), {}, {}))["trash"][0]
    assert row["action"] == "trash" and row["ticked"] is True and row["refused_before"] is False
    assert row["count"] == 10 and row["percent"] == 100 and len(row["ids"]) == 10
    assert row["tag"] == "" and row["reason"] == ""


@pytest.mark.parametrize("trashed, in_trash", [(9, True), (8, False)])
def test_ninety_percent_trashed_is_the_trash_edge(trashed, in_trash):
    rows = [mk(f"d-{i}", address="deals@example.com", state="trash" if i < trashed else "inbox",
               days=7.0 * i / 9, category="promotions") for i in range(10)]
    screen_groups = groups(fl.analyse(rows, set(), {}, {}))
    assert ("trash" in screen_groups) is in_trash
    if not in_trash:
        assert screen_groups["usually_trash"][0]["ticked"] is False


def test_archive_is_ticked_unless_a_mail_is_protected():
    rows = many("news@example.org", 10, span=7.0)
    shop = many("shop@example.net", 10, span=7.0)
    shop[0] = mk("shop-0", address="shop@example.net", starred=True, days=0.0)
    archive = {r["address"]: r for r in groups(fl.analyse(rows + shop, set(), {}, {}))["archive"]}
    assert archive["news@example.org"]["ticked"] is True
    assert archive["news@example.org"]["action"] == "archive"
    assert archive["shop@example.net"]["ticked"] is False
    assert archive["shop@example.net"]["reason"] == "starred"


def test_archive_needs_seven_days_so_a_shorter_run_is_usually_archive():
    rows = many("short@example.org", 10, span=6.0)
    g = groups(fl.analyse(rows, set(), {}, {}))
    assert "archive" not in g
    assert g["usually_archive"][0]["ticked"] is False


def test_a_protected_sender_with_no_archive_is_never_trashed():
    rows = many("vip@example.com", 3, span=1.0, state="inbox", starred=True)
    g = groups(fl.analyse(rows, set(), {}, {}))
    assert list(g) == ["never_trashed"]
    row = g["never_trashed"][0]
    assert row["action"] is None and row["ticked"] is False and row["reason"] == "starred"


def test_unread_promotions_and_read_mail_groups():
    unread = many("news@example.org", 5, span=1.0, state="inbox", category="promotions", unread=True)
    read = many("letters@example.com", 4, span=1.0, state="inbox")
    g = groups(fl.analyse(unread + read, set(), {}, {}))
    assert g["unread"][0]["action"] == "trash" and g["unread"][0]["ticked"] is False
    assert g["unread"][0]["percent"] == 100
    assert g["read"][0]["action"] is None and g["read"][0]["ticked"] is False


def test_tag_group_uses_your_most_used_tag_and_ticks_at_ninety_percent():
    rows = [mk(f"c-{i}", address="client@example.com", days=7.0 * i / 9, tags=("Label_1",) if i < 9 else ())
            for i in range(10)]
    screen = fl.analyse(rows, set(), {"Label_1": "Clients"}, {})
    assert screen["groups"][0]["key"] == "tag"
    row = groups(screen)["tag"][0]
    assert row["action"] == "tag:Label_1" and row["tag"] == "Clients"
    assert row["ticked"] is True and row["percent"] == 90 and row["count"] == 10
    assert screen["tags_used"] == [{"id": "Label_1", "name": "Clients", "count": 9}]


def test_job_mail_is_protected_and_never_offered_for_trash():
    rows = many("jobs@example.com", 12, span=7.0, state="trash", category="promotions",
                subject="Interview invitation for you")
    g = groups(fl.analyse(rows, set(), {}, {}))
    assert "trash" not in g and "usually_trash" not in g
    assert g["never_trashed"][0]["reason"] == "job mail"


def test_totals_percentages_and_spam_count():
    rows = [mk("a", state="trash"), mk("b", state="inbox", unread=True), mk("c", state="spam"), mk("d")]
    screen = fl.analyse(rows, set(), {}, {})
    assert screen["total"] == 4 and screen["senders"] == 1 and screen["spam_count"] == 1
    assert screen["percent"] == {"trash": 25, "inbox": 25, "archived": 25, "spam": 25, "unread": 25}
    odd = [mk("a", state="trash"), mk("b", state="inbox"), mk("c")]
    p = fl.analyse(odd, set(), {}, {})["percent"]
    assert p["trash"] + p["inbox"] + p["archived"] + p["spam"] == 100


def test_saved_choices_set_the_start_state():
    deals = many("deals@example.com", 10, span=7.0, state="trash", category="promotions")
    pair = many("pair@example.com", 4, span=1.0, state="trash")
    choices = {("deals@example.com", "trash"): "refused", ("pair@example.com", "trash"): "confirmed"}
    g = groups(fl.analyse(deals + pair, set(), {}, choices))
    assert g["trash"][0]["ticked"] is False and g["trash"][0]["refused_before"] is True
    assert g["usually_trash"][0]["ticked"] is True and g["usually_trash"][0]["refused_before"] is False


# ---------------------------------------------------------------------------
# mail_first_look: the buttons (choice_items, picked, fresh_mails)
# ---------------------------------------------------------------------------
def test_choice_items_save_what_you_kept_and_what_you_unticked():
    deals = many("deals@example.com", 10, span=7.0, state="trash", category="promotions")
    pair = many("pair@example.com", 4, span=1.0, state="trash")
    screen = fl.analyse(deals + pair, set(), {}, {})
    keys = key_of(screen)
    items = fl.choice_items(screen, {keys["pair@example.com"]})
    got = sorted((i["address"], i["action"], i["status"], i["seen"], i["matched"]) for i in items)
    assert got == [("deals@example.com", "trash", "refused", 10, 10),
                   ("pair@example.com", "trash", "confirmed", 4, 4)]
    assert all(set(i) >= {"address", "name", "action", "status", "seen", "matched"} for i in items)


def test_picked_returns_only_ticked_rows_of_the_kind():
    deals = many("deals@example.com", 10, span=7.0, state="trash", category="promotions")
    archived = many("news@example.org", 10, span=7.0)
    screen = fl.analyse(deals + archived, set(), {}, {})
    keys = key_of(screen)
    assert [r["address"] for r in fl.picked(screen, "trash", {keys["deals@example.com"]})] == ["deals@example.com"]
    assert fl.picked(screen, "trash", set()) == []
    assert [r["address"] for r in fl.picked(screen, "archive", {keys["news@example.org"]})] == ["news@example.org"]


def test_fresh_mails_rereads_and_drops_what_no_longer_fits(gmail):
    gmail.add("t1", labels=["TRASH"])
    gmail.add("t2", labels=["INBOX"])
    gmail.add("t3", labels=["INBOX", "STARRED"])
    gmail.add("t4", labels=["INBOX"], subject="Your invoice is ready")
    gmail.add("t5", labels=["INBOX", "Label_1"])
    row = {"key": "trash:deals@example.com", "address": "deals@example.com", "action": "trash",
           "ids": ["t1", "t2", "t3", "t4", "gone"]}
    assert [(a, lbl, [m["id"] for m in ms]) for a, lbl, ms in fl.fresh_mails([row], "trash", set())] == [
        ("trash", None, ["t2"])]
    archive = dict(row, action="archive")     # t4 is an invoice: a payment is kept by archive too (mail kinds)
    assert [(a, [m["id"] for m in ms]) for a, _, ms in fl.fresh_mails([archive], "archive", set())] == [
        ("archive", ["t2", "t3"])]
    tag = dict(row, action="tag:Label_1", ids=["t1", "t2", "t5"])
    assert [(a, lbl, [m["id"] for m in ms]) for a, lbl, ms in fl.fresh_mails([tag], "tag", set())] == [
        ("tag", "Label_1", ["t2"])]
    assert all(c[0] == "GET" for c in gmail.google.calls if c[1].startswith(API))


# ---------------------------------------------------------------------------
# mail_first_look: when it runs (kb_store meta keys)
# ---------------------------------------------------------------------------
def test_first_look_runs_once_per_account(gmail):
    assert fl.on_connected() is True
    assert fl.pending() is True
    fl.answered()
    assert fl.pending() is False
    assert fl.on_connected() is False            # the same account, already answered
    gmail.email = "Other@Example.org"
    assert fl.on_connected() is True
    assert kb_store.meta_get("first_look_pending") == "other@example.org"


def test_an_unanswered_first_look_runs_again(gmail):
    assert fl.on_connected() is True
    assert fl.on_connected() is True


def test_a_different_account_starts_the_mail_history_again(gmail):
    kb_store.meta_set("mail_account", "old@example.com")
    kb_store.meta_set("mail_history_id", "9")
    kb_store.meta_set("mail_synced_at", "1.0")
    kb_store.meta_set("mail_learning_since", "1.0")
    gmail.email = "new@example.com"
    assert fl.on_connected() is True
    for key in ("mail_history_id", "mail_synced_at", "mail_learning_since"):
        assert kb_store.meta_get(key) is None
    assert kb_store.meta_get("mail_account") == "new@example.com"


def test_pending_needs_a_connected_sign_in(gmail, monkeypatch):
    fl.on_connected()
    monkeypatch.setattr(google_auth, "status", lambda: "signed_out")
    assert fl.pending() is False


# ---------------------------------------------------------------------------
# mail_first_look.answered: records the account when none was noted
# ---------------------------------------------------------------------------
def test_answered_records_the_account_when_none_was_noted(gmail):
    assert kb_store.meta_get("mail_account") is None
    assert kb_store.meta_get("first_look_pending") is None
    fl.answered()
    assert kb_store.meta_get("mail_account") == "me@example.com"
    assert kb_store.meta_get("first_look_done") == "me@example.com"
    assert fl.on_connected() is False            # the reconnect does not run the first look again


def test_answered_records_nothing_when_account_fails_and_does_not_raise(gmail, monkeypatch):
    def broken():
        raise google_auth.GoogleError("made up")
    monkeypatch.setattr(fl, "account", broken)
    fl.answered()
    assert kb_store.meta_get("mail_account") is None
    assert kb_store.meta_get("first_look_done") is None


def test_answered_survives_a_network_error_from_account(gmail, monkeypatch):
    def offline():
        raise OSError("made up")
    monkeypatch.setattr(fl, "account", offline)
    fl.answered()
    assert kb_store.meta_get("mail_account") is None
    assert kb_store.meta_get("first_look_done") is None


def test_answered_does_not_call_account_when_an_account_is_noted(gmail, monkeypatch):
    kb_store.meta_set("mail_account", "old@example.com")
    calls = []

    def spy():
        calls.append(1)
        return "new@example.com"
    monkeypatch.setattr(fl, "account", spy)
    fl.answered()
    assert calls == []
    assert kb_store.meta_get("first_look_done") == "old@example.com"
