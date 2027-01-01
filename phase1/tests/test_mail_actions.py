"""
Changing mail (google_auth.post, mail.protected, mail_actions.py): what may be sent to Google, the retries, the log
(written before each call, encrypted, pruned), each action and its undo, and the privacy of the log. The fake Gmail
keeps labels per mail; no network. Addresses and names are invented (example.com).
"""

import json
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import google_auth      # noqa: E402
import mail             # noqa: E402
import mail_actions     # noqa: E402
from google_fakes import install, connect, json_reply   # noqa: E402

ID_A, ID_B, ID_C = "18c0a1b2c3d4e5f6", "18c0a1b2c3d4e5f7", "18c0a1b2c3d4e5f8"
MESSAGE_CALL = re.compile(r"^https://gmail\.googleapis\.com/gmail/v1/users/me/messages/[A-Za-z0-9_-]+/(modify|trash|untrash)$")
TOKEN = google_auth.TOKEN_URL


class Box:
    """Labels per mail, served by the fake Gmail. `fail` maps an id to a status for its POST calls."""

    def __init__(self, fake, labels):
        self.fake = fake
        self.labels = labels
        self.fail = {}
        self.before_post = None

    def mail(self, mid, *, unread=None, inbox=None):
        labels = self.labels[mid]
        return {"id": mid, "inbox": "INBOX" in labels, "unread": "UNREAD" in labels,
                "starred": "STARRED" in labels, "important": "IMPORTANT" in labels,
                "thread": self.labels[mid + "-thread"] if mid + "-thread" in self.labels else mid}


@pytest.fixture
def box(monkeypatch, tmp_path):
    monkeypatch.setattr(mail_actions, "LOG_FILE", tmp_path / "google" / "google_actions.bin")
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0, 0))
    fake = install(monkeypatch)
    connect()
    labels = {ID_A: {"INBOX", "UNREAD"}, ID_B: {"INBOX"}, ID_C: {"INBOX", "UNREAD", "STARRED"},
              ID_A + "-thread": "t-a"}
    state = Box(fake, labels)

    def listing(method, url, headers, body):
        return json_reply({"messages": [{"id": i, "threadId": i} for i in (ID_A, ID_B, ID_C)]})

    def meta_or_post(method, url, headers, body):
        if method == "POST":
            if state.before_post:
                state.before_post(url)
            mid = url.rpartition("/")[0].rpartition("/")[2]
            action = url.rpartition("/")[2]
            if mid in state.fail:
                return json_reply({"error": "boom"}, state.fail[mid])
            payload = json.loads(body) if body else {}
            if action == "trash":
                labels[mid] = (labels[mid] | {"TRASH"}) - {"INBOX"}
            elif action == "untrash":
                labels[mid] = labels[mid] - {"TRASH"}
            else:
                labels[mid] = (labels[mid] | set(payload.get("addLabelIds", []))) - set(
                    payload.get("removeLabelIds", []))
            return json_reply({"id": mid})
        mid = url.split("/")[-1].split("?")[0]
        return json_reply({"id": mid, "threadId": mid, "labelIds": sorted(labels[mid]),
                           "payload": {"headers": [{"name": "From", "value": "Sam <sam@example.com>"},
                                                   {"name": "Subject", "value": "Lunch"}]}})

    fake.route(mail.LIST_URL + "?", listing)
    fake.route(mail.LIST_URL + "/", meta_or_post)
    return state


def posts(box):
    """The changes sent to Gmail (the token refresh is also a POST, and is not a change)."""
    return [c for c in box.fake.calls if c[0] == "POST" and c[1] != TOKEN]


def mails(box, *ids):
    return [box.mail(i) for i in ids]


# ---------------------------------------------------------------------------
# google_auth.post: what may be sent at all
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("url", [
    "https://gmail.googleapis.com/gmail/v1/users/me/messages/abc/send",
    "https://gmail.googleapis.com/gmail/v1/users/me/messages/abc/delete",
    "https://gmail.googleapis.com/gmail/v1/users/me/messages/batchDelete",
    "https://gmail.googleapis.com/gmail/v1/users/me/messages/batchModify",
    "https://gmail.googleapis.com/gmail/v1/users/me/settings/filters",
    "https://gmail.googleapis.com/gmail/v1/users/me/settings/forwardingAddresses",
    "https://gmail.googleapis.com/gmail/v1/users/me/messages/abc/modify/extra",
    "https://gmail.googleapis.com/gmail/v1/users/me/messages/a%2Fb/trash",
    "https://gmail.googleapis.com/gmail/v1/users/me/messages/abc/trash?x=1",
    "https://evil.example.com/gmail/v1/users/me/messages/abc/trash",
    "http://gmail.googleapis.com/gmail/v1/users/me/messages/abc/trash",
])
def test_post_refuses_other_urls_with_no_network_call(box, url):
    with pytest.raises(google_auth.GoogleError):
        google_auth.post(url, None)
    assert posts(box) == [] and [c for c in box.fake.calls if c[1] == url] == []


@pytest.mark.parametrize("payload", [
    {"addLabelIds": ["STARRED"]}, {"removeLabelIds": ["IMPORTANT"]}, {"addLabelIds": ["TRASH"]},
    {"addLabelIds": ["INBOX"], "extra": 1}, {"removeLabelIds": ["SENT"]},
])
def test_post_refuses_modify_with_other_labels(box, payload):
    with pytest.raises(google_auth.GoogleError):
        google_auth.post(f"{mail.LIST_URL}/{ID_A}/modify", payload)
    assert posts(box) == []


def test_post_allows_the_three_message_endpoints(box):
    google_auth.post(f"{mail.LIST_URL}/{ID_A}/modify", {"removeLabelIds": ["INBOX"]})
    google_auth.post(f"{mail.LIST_URL}/{ID_A}/trash", None)
    google_auth.post(f"{mail.LIST_URL}/{ID_A}/untrash")
    assert [c[1].rpartition("/")[2] for c in posts(box)] == ["modify", "trash", "untrash"]


def test_a_sign_in_without_modify_cannot_change_mail(box, monkeypatch):
    connect(scopes=False)
    assert google_auth.can_change_mail() is False
    with pytest.raises(google_auth.NotConnected) as error:
        google_auth.post(f"{mail.LIST_URL}/{ID_A}/trash", None)
    assert str(error.value) == ("Google needs your approval before Friday can change mail. "
                                "Open Settings and press Connect Google.")
    assert posts(box) == []


def test_a_sign_in_with_modify_can_change_mail(box):
    assert google_auth.can_change_mail() is True


# ---------------------------------------------------------------------------
# Retries
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("status,body", [(429, b"{}"), (500, b"{}"), (502, b"{}"), (503, b"{}"),
                                         (403, b'{"error":{"reason":"rateLimitExceeded"}}'),
                                         (403, b'{"error":{"reason":"RateLimitExceeded"}}')])
def test_post_retries_rate_and_server_errors(box, monkeypatch, status, body):
    google_auth.access_token()          # the token is cached first: only the Gmail calls are scripted below
    replies = [(status, body), (status, body), (200, b"{}")]
    seen = []

    def flaky(method, url, headers, data=None, timeout=20):
        seen.append(url)
        return replies.pop(0) if replies else (200, b"{}")
    monkeypatch.setattr(google_auth, "request", flaky)
    google_auth.post(f"{mail.LIST_URL}/{ID_A}/trash", None)
    assert len(seen) == 3


def test_a_403_that_is_not_a_rate_limit_is_not_retried(box, monkeypatch):
    google_auth.access_token()
    seen = []

    def refused(method, url, headers, data=None, timeout=20):
        seen.append(url)
        return 403, b'{"error":{"reason":"forbidden"}}'
    monkeypatch.setattr(google_auth, "request", refused)
    with pytest.raises(google_auth.GoogleError):
        google_auth.post(f"{mail.LIST_URL}/{ID_A}/trash", None)
    assert len(seen) == 1


def test_retry_waits_are_one_two_and_four_seconds():
    assert google_auth.RETRY_WAITS == (1, 2, 4)


def test_reads_retry_too(box, monkeypatch):
    google_auth.access_token()
    replies = [(503, b"{}"), (200, json.dumps({"ok": 1}).encode())]
    monkeypatch.setattr(google_auth, "request", lambda m, u, h, b=None, timeout=20: replies.pop(0))
    assert google_auth.api(mail.LIST_URL, [("maxResults", "1")]) == {"ok": 1}


# ---------------------------------------------------------------------------
# mail.protected
# ---------------------------------------------------------------------------
def plain(**kw):
    base = {"id": "x1", "thread": "t9", "starred": False, "important": False, "sender": "Shop <shop@example.com>",
            "address": "shop@example.com", "subject": "Your weekly offer", "linkedin": False}
    base.update(kw)
    return base


@pytest.mark.parametrize("mail_row", [
    plain(starred=True), plain(important=True), plain(thread="t-replied"),
    plain(subject="Your receipt for March"), plain(subject="Invoice 1042 is due"), plain(subject="Payment received"),
    plain(subject="Your bank statement"), plain(subject="Tax form ready"), plain(subject="Security alert"),
    plain(subject="Reset your password"), plain(subject="Your verification code"), plain(subject="Your OTP is ready"),
    plain(subject="Your one-time code"),
    plain(linkedin=True, sender="LinkedIn <messages-noreply@linkedin.com>", address="messages-noreply@linkedin.com",
          subject="Sam left a comment on your post"),
    plain(linkedin=True, sender="LinkedIn <jobs@linkedin.com>", address="jobs@linkedin.com",
          subject="New reply to your message"),
    plain(linkedin=True, sender="LinkedIn <invitations@linkedin.com>", address="invitations@linkedin.com",
          subject="Connection request from Sam"),
    plain(linkedin=True, sender="LinkedIn <updates@linkedin.com>", address="updates@linkedin.com",
          subject="You were mentioned in a post"),
])
def test_protected_mail(mail_row):
    assert mail.protected(mail_row, {"t-replied"}) is True


@pytest.mark.parametrize("mail_row", [
    plain(), plain(subject="Weekend sale"), plain(linkedin=True, sender="LinkedIn <news@linkedin.com>",
                                                  address="news@linkedin.com", subject="Jobs picked for you"),
])
def test_unprotected_mail(mail_row):
    assert mail.protected(mail_row, {"t-other"}) is False


def test_replied_threads_is_ids_only_and_bounded(monkeypatch):
    fake = install(monkeypatch)
    connect()
    fake.route(mail.LIST_URL + "?", lambda m, u, h, b: json_reply(
        {"messages": [{"id": "s1", "threadId": "t-x"}, {"id": "s2", "threadId": "t-y"}]}))
    assert mail.replied_threads() == {"t-x", "t-y"}
    calls = [c[1] for c in fake.gets(mail.LIST_URL)]
    assert calls and all("in%3Asent" in c or "in:sent" in c for c in calls)
    assert all("format=" not in c for c in calls)


# ---------------------------------------------------------------------------
# Each action, its undo, and the labels restored as before
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("action,before,after", [
    ("trash", {"INBOX", "UNREAD"}, {"TRASH", "UNREAD"}),
    ("archive", {"INBOX", "UNREAD"}, {"UNREAD"}),
    ("read", {"INBOX", "UNREAD"}, {"INBOX"}),
    ("unread", {"INBOX"}, {"INBOX", "UNREAD"}),
])
def test_each_action_and_its_undo(box, action, before, after):
    box.labels[ID_A] = set(before)
    done, failed = mail_actions.apply(action, [box.mail(ID_A)], "b1")
    assert done == [ID_A] and failed == []
    assert box.labels[ID_A] == after
    count, failed = mail_actions.undo("last")
    assert count == 1 and failed == 0
    assert box.labels[ID_A] == before


def test_archive_undo_puts_the_mail_back_in_the_inbox_only_if_it_was(box):
    box.labels[ID_B] = {"INBOX"}
    box.labels[ID_A] = {"UNREAD"}   # not in the inbox before: archive is skipped and not logged
    done, failed = mail_actions.apply("archive", [box.mail(ID_B), box.mail(ID_A)], "b1")
    assert done == [ID_B] and box.labels[ID_B] == set() and box.labels[ID_A] == {"UNREAD"}
    mail_actions.undo("last")
    assert box.labels[ID_B] == {"INBOX"}


def test_a_trashed_mail_comes_back_with_its_labels(box):
    box.labels[ID_C] = {"INBOX", "UNREAD", "STARRED"}
    mail_actions.apply("trash", [box.mail(ID_C)], "b1")
    assert "TRASH" in box.labels[ID_C]
    mail_actions.undo("last")
    assert box.labels[ID_C] == {"INBOX", "UNREAD", "STARRED"}


def test_a_mail_already_in_that_state_is_skipped_and_not_logged(box):
    done, failed = mail_actions.apply("read", [box.mail(ID_B)], "b1")   # ID_B is already read: skipped
    assert done == [] and failed == []
    assert posts(box) == [] and mail_actions._load() == []


# ---------------------------------------------------------------------------
# The log: written before the call, failures removed, encrypted, pruned, set aside when unreadable
# ---------------------------------------------------------------------------
def test_the_log_is_written_before_each_call(box):
    seen = []

    def check(url):
        seen.append([e["id"] for e in mail_actions._load()])
    box.before_post = check
    mail_actions.apply("trash", [box.mail(ID_A), box.mail(ID_B)], "b1")
    assert seen and ID_A in seen[0]


def test_a_failed_call_removes_its_entry(box):
    box.fail[ID_B] = 500
    done, failed = mail_actions.apply("trash", [box.mail(ID_A), box.mail(ID_B)], "b1")
    assert done == [ID_A] and failed == [ID_B]
    assert [e["id"] for e in mail_actions._load()] == [ID_A]


def test_the_log_entry_fields(box):
    mail_actions.apply("read", [box.mail(ID_A)], "b7")
    [entry] = mail_actions._load()
    assert set(entry) == {"at", "batch", "id", "action", "was_unread", "was_inbox"}
    assert entry["batch"] == "b7" and entry["action"] == "read" and entry["was_unread"] is True
    assert entry["was_inbox"] is True and abs(entry["at"] - time.time()) < 60


def test_the_log_is_encrypted_on_disk(box):
    mail_actions.apply("trash", [box.mail(ID_A)], "b1")
    raw = mail_actions.LOG_FILE.read_bytes()
    assert ID_A.encode() not in raw and b"trash" not in raw
    with pytest.raises(ValueError):
        json.loads(raw.decode("utf-8", errors="ignore"))


def test_entries_older_than_45_days_are_dropped(box):
    old = {"at": time.time() - 46 * 86400, "batch": "old", "id": ID_B, "action": "read",
           "was_unread": True, "was_inbox": True}
    mail_actions._save([old])
    mail_actions.apply("read", [box.mail(ID_A)], "b1")
    assert [e["batch"] for e in mail_actions._load()] == ["b1"]


def test_an_unreadable_log_is_kept_aside_and_treated_as_empty(box):
    mail_actions.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    mail_actions.LOG_FILE.write_bytes(b"not a protected file")
    assert mail_actions._load() == []
    assert mail_actions.LOG_FILE.with_suffix(mail_actions.LOG_FILE.suffix + ".bad").exists()


def test_ours_lists_friday_actions_since_a_time(box):
    since = time.time() - 60
    mail_actions.apply("trash", [box.mail(ID_A)], "b1")
    rows = mail_actions.ours(since)
    assert [(r[0], r[1]) for r in rows] == [(ID_A, "trash")]
    assert mail_actions.ours(time.time() + 60) == []


# ---------------------------------------------------------------------------
# Undo scopes and failures
# ---------------------------------------------------------------------------
def test_undo_last_takes_only_the_newest_batch(box):
    mail_actions.apply("read", [box.mail(ID_A)], "old")
    time.sleep(0.01)
    mail_actions.apply("read", [box.mail(ID_C)], "new")
    count, _ = mail_actions.undo("last")
    assert count == 1 and box.labels[ID_C] == {"INBOX", "UNREAD", "STARRED"}
    assert box.labels[ID_A] == {"INBOX"}


def test_pending_undo_counts_the_scope_and_changes_nothing(box):
    mail_actions.apply("read", [box.mail(ID_A)], "old")
    time.sleep(0.01)
    mail_actions.apply("read", [box.mail(ID_C)], "new")
    before = [dict(e) for e in mail_actions._load()]
    assert mail_actions.pending_undo("last") == ({"new"}, 1)
    assert mail_actions.pending_undo("today") == ({"old", "new"}, 2)
    assert mail_actions._load() == before and box.labels[ID_C] == {"INBOX", "STARRED"}


def test_undo_with_batches_takes_only_the_counted_batches(box):
    mail_actions.apply("read", [box.mail(ID_A)], "old")
    time.sleep(0.01)
    mail_actions.apply("read", [box.mail(ID_C)], "new")
    count, _ = mail_actions.undo("today", batches={"old"})
    assert count == 1 and box.labels[ID_A] == {"INBOX", "UNREAD"}
    assert box.labels[ID_C] == {"INBOX", "STARRED"}              # the newer batch is not undone
    assert mail_actions.undo("today", batches=set()) == (0, 0)


def test_undo_today_takes_every_batch_since_midnight_and_keeps_failures(box):
    mail_actions.apply("read", [box.mail(ID_A)], "one")
    mail_actions.apply("trash", [box.mail(ID_B)], "two")
    box.fail[ID_B] = 500
    count, failed = mail_actions.undo("today")
    assert count == 1 and failed == 1
    assert [e["id"] for e in mail_actions._load()] == [ID_B]


def test_a_read_only_sign_in_cannot_undo_either(box):
    mail_actions.apply("read", [box.mail(ID_A)], "one")
    connect(scopes=False)
    count, failed = mail_actions.undo("last")
    assert count == 0 and failed == 1
    assert len(mail_actions._load()) == 1


def test_the_only_calls_are_the_token_and_the_three_message_endpoints(box):
    mail_actions.apply("trash", [box.mail(ID_A)], "b1")
    mail_actions.apply("read", [box.mail(ID_B)], "b2")
    mail_actions.undo("today")
    for call in box.fake.calls:
        if call[0] == "POST":
            assert call[1] == TOKEN or MESSAGE_CALL.match(call[1]), call[1]
