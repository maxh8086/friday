"""
The mail cleanup rule engine (mail_rules.py, M5 Task 2): what a rule may move, the preview, the move through
mail_actions.apply, the restore check that pauses a rule, and the run's time. Every Google call goes to a fake Gmail
(google_fakes.install); made-up mail only (example.com and example.org style addresses); no real data folder.
"""

import ast
import json
import urllib.parse
from pathlib import Path

import pytest

import google_auth
import kb_store
import mail
import mail_actions
import mail_rules as mr
from google_fakes import install, connect, json_reply

DAY = 86400
NOW = 1_800_000_000.0
ACME = "deals@acme.example"
OTHER = "news@other.example"
MODEL_MODULES = {"llama", "local_chat", "chatgpt", "brain", "intent", "kb_embed", "kb_ontology", "kb_search",
                 "kb_mcp", "mail_groups", "mail_explain", "mail_followup", "askclaude", "router", "recall",
                 "normalizer"}


# ---------------------------------------------------------------------------
# A fake Gmail: made-up mail, the list and metadata calls, and the three change calls
# ---------------------------------------------------------------------------
class Mailbox:
    def __init__(self, monkeypatch):
        self.google = install(monkeypatch)
        connect()
        self.mails = {}          # id -> made-up metadata and labels
        self.sent_to = set()     # addresses you wrote to
        self.sent_threads = []   # threads you sent (in:sent newer_than)
        self.meta_fail = {}      # id -> status of a metadata read
        self.post_fail = {}      # id -> status of a change
        self.list_fail = {}      # query prefix -> status of a list call
        self.google.route(mail.LIST_URL, self._route)

    def add(self, mid, address=ACME, received=NOW + DAY, category="promotions", inbox=True, subject="Summer sale",
            name="Acme Deals", thread=None, extra=()):
        labels = set(extra)
        if inbox:
            labels.add("INBOX")
        if category == "promotions":
            labels.add("CATEGORY_PROMOTIONS")
        elif category == "social":
            labels.add("CATEGORY_SOCIAL")
        self.mails[mid] = {"address": address, "name": name, "subject": subject, "thread": thread or "t-" + mid,
                           "received": received, "labels": labels}
        return mid

    def labels(self, mid):
        return self.mails[mid]["labels"]

    def restore_to_inbox(self, mid):
        """What you do in Gmail: the mail comes back to the inbox (out of the trash, or unarchived)."""
        self.mails[mid]["labels"] = (self.mails[mid]["labels"] - {"TRASH"}) | {"INBOX"}

    def posts(self):
        """The changes to mail (the sign-in's token POST is not one)."""
        return [c for c in self.google.calls if c[0] == "POST" and c[1].startswith(mail.LIST_URL)]

    def _route(self, method, url, headers, body=None):
        path, _, query = url.partition("?")
        rest = path[len(mail.LIST_URL):]
        if rest == "":
            return self._list(urllib.parse.parse_qs(query).get("q", [""])[0])
        mid, _, action = rest[1:].partition("/")
        if method == "POST":
            if mid in self.post_fail:
                return json_reply({"error": "made up"}, self.post_fail[mid])
            if mid not in self.mails:
                return json_reply({"error": "made up"}, 404)
            labels = self.mails[mid]["labels"]
            if action == "trash":
                self.mails[mid]["labels"] = (labels - {"INBOX"}) | {"TRASH"}
            elif action == "untrash":
                self.mails[mid]["labels"] = labels - {"TRASH"}
            elif action == "modify":
                payload = json.loads(body)
                labels = (labels | set(payload.get("addLabelIds", []))) - set(payload.get("removeLabelIds", []))
                self.mails[mid]["labels"] = labels
            else:
                raise AssertionError(f"unexpected change: {action}")
            return json_reply({"id": mid})
        if mid in self.meta_fail:
            return json_reply({"error": "made up"}, self.meta_fail[mid])
        m = self.mails.get(mid)
        if m is None:
            return json_reply({"error": "made up"}, 404)
        return json_reply({"id": mid, "threadId": m["thread"], "labelIds": sorted(m["labels"]),
                           "internalDate": str(int(m["received"] * 1000)),
                           "payload": {"headers": [{"name": "From", "value": f'{m["name"]} <{m["address"]}>'},
                                                   {"name": "Subject", "value": m["subject"]}]}})

    def _list(self, q):
        for prefix, status in self.list_fail.items():
            if q.startswith(prefix):
                return json_reply({"error": "made up"}, status)
        if q.startswith("in:sent to:"):
            address = q[len("in:sent to:"):]
            found = [{"id": "sent-1", "threadId": "st-1"}] if address in self.sent_to else []
        elif q.startswith("in:sent newer_than"):
            found = [{"id": "sent-" + t, "threadId": t} for t in self.sent_threads]
        elif q.startswith("in:inbox from:"):
            parts = q.split()
            from_address = parts[1][len("from:"):]
            after = int(parts[2][len("after:"):])
            found = [{"id": mid, "threadId": m["thread"]} for mid, m in self.mails.items()
                     if "INBOX" in m["labels"] and from_address in m["address"] and m["received"] >= after]
        else:
            raise AssertionError(f"unexpected search: {q}")
        return json_reply({"messages": found})


@pytest.fixture
def box(monkeypatch):
    return Mailbox(monkeypatch)


def row(mid="m1", address=ACME, name="Acme Deals", subject="Summer sale", category="promotions", inbox=True,
        starred=False, important=False, thread=None, labels=()):
    """One mail as mail.fetch gives it (made up)."""
    return {"id": mid, "thread": thread or "t-" + mid, "sender": name, "address": address, "subject": subject,
            "unread": False, "inbox": inbox, "starred": starred, "important": important, "category": category,
            "linkedin": False, "labels": list(labels), "received": NOW}


def rule(address=ACME, action="trash", categories=("promotions",), since=NOW, shown=NOW, sender_id=1):
    return {"sender_id": sender_id, "address": address, "name": "Acme Deals", "action": action,
            "categories": set(categories), "since": since, "shown": shown}


def confirm(address=ACME, action="trash", categories=("promotions",), name="Acme Deals"):
    """Makes a confirmed habit in the store, as your yes does, and returns the sender id."""
    seed = {"msg_id": "seed-" + address, "thread_id": "seed", "address": address, "name": name,
            "category": categories[0], "subject": "seed", "received_at": NOW - 50 * DAY, "unread": False,
            "inbox": True, "trash": False}
    kb_store.write_sync(mails=[seed], actions=[])
    with kb_store._db() as conn:
        sid = conn.execute("SELECT id FROM mail_sender WHERE address = ?", (address,)).fetchone()[0]
    for category in categories:
        kb_store.set_habit(sid, category, action, "confirmed")
    return sid


def start(sid, action="trash", now=NOW):
    """The rule's row is made (since = now) and its preview has been on screen once."""
    kb_store.rules(now)
    kb_store.mark_rules_shown([(sid, "promotions", action)], now + 1)


# ---------------------------------------------------------------------------
# kept: what a rule never moves
# ---------------------------------------------------------------------------
def test_plain_promotion_may_move():
    assert mr.kept(row(), {"promotions"}, set()) == ""


def test_keeps_mail_that_is_not_in_the_inbox():
    assert mr.kept(row(inbox=False), {"promotions"}, set()) != ""


def test_keeps_main_category_unless_any_is_in_the_categories():
    assert mr.kept(row(category="main"), {"promotions"}, set()) != ""
    assert mr.kept(row(category="main"), {"any"}, set()) == ""


def test_social_mail_is_a_habit_category_of_its_own():
    assert mr.kept(row(category="social"), {"social"}, set()) == ""
    assert mr.kept(row(category="social"), {"promotions"}, set()) == "another category"
    assert mr.kept(row(category="promotions"), {"social"}, set()) == "another category"


def test_keeps_starred_mail():
    assert mr.kept(row(starred=True), {"promotions"}, set()) != ""


def test_keeps_important_mail():
    assert mr.kept(row(important=True), {"promotions"}, set()) != ""


def test_keeps_a_thread_you_replied_to():
    assert mr.kept(row(thread="t-9"), {"promotions"}, {"t-9"}) != ""
    assert mr.kept(row(thread="t-9"), {"promotions"}, {"t-other"}) == ""


def test_keeps_bill_or_security_mail():
    assert mr.kept(row(subject="Your invoice 1042"), {"promotions"}, set()) != ""


def test_keeps_job_mail_by_subject_sender_or_address():
    assert mr.kept(row(subject="Job offer for you"), {"promotions"}, set()) != ""
    assert mr.kept(row(name="Hiring Team"), {"promotions"}, set()) != ""
    assert mr.kept(row(address="recruiters@acme.example"), {"promotions"}, set()) != ""


@pytest.mark.parametrize("subject, address", [
    ("New comment on your post", ACME),                     # comment in the subject, any sender
    ("Invitation to connect", ACME),                        # invitation in the subject, any sender
    ("Weekly digest", "messages@acme.example"),             # message in the address, any sender
    ("Weekly digest", "invitations@acme.example"),          # sender-only word in the address
])
def test_keeps_linkedin_words_for_every_sender(subject, address):
    assert mr.kept(row(subject=subject, address=address), {"promotions"}, set()) == "LinkedIn"


def test_plain_mail_from_any_sender_may_move():
    assert mr.kept(row(subject="Weekly digest", address="digest@acme.example"), {"promotions"}, set()) == ""


# ---------------------------------------------------------------------------
# candidates: read only, exact address, first week, sent check
# ---------------------------------------------------------------------------
def test_lookalike_address_is_not_moved(box):
    box.add("ours", ACME, received=NOW + DAY)
    box.add("look1", "deals@acme.example.net", received=NOW + DAY)
    box.add("look2", "xdeals@acme.example", received=NOW + DAY)
    assert [m["id"] for m in mr.candidates(rule(), set())] == ["ours"]


def test_only_mail_that_arrived_since_the_rule_is_a_candidate(box):
    box.add("old", ACME, received=NOW - DAY)
    box.add("new", ACME, received=NOW + DAY)
    assert [m["id"] for m in mr.candidates(rule(since=NOW), set())] == ["new"]


def test_a_sender_you_wrote_to_gives_nothing(box):
    box.add("ours", ACME, received=NOW + DAY)
    box.sent_to.add(ACME)
    assert mr.candidates(rule(), set()) == []


def test_an_address_with_unsafe_characters_gives_nothing_and_calls_nothing(box):
    box.add("x", "a@b.example", received=NOW + DAY)
    for address in ('a b@acme.example', 'a"b@acme.example', 'a(b@acme.example', 'a{b@acme.example'):
        assert mr.candidates(rule(address=address), set()) == []
    assert box.google.calls == []


def test_a_moved_mail_is_never_a_candidate_again(box):
    box.add("moved", ACME, received=NOW + DAY)
    kb_store.add_moved([("moved", 1, "trash", "promotions")], NOW)
    assert mr.candidates(rule(), set()) == []
    assert not any(c[1].endswith("/moved") for c in box.google.gets(mail.LIST_URL))


def test_a_404_on_one_candidate_skips_only_that_mail(box):
    box.add("gone", ACME, received=NOW + DAY)
    box.add("here", ACME, received=NOW + DAY)
    box.meta_fail["gone"] = 404
    assert [m["id"] for m in mr.candidates(rule(), set())] == ["here"]


def test_another_error_on_a_candidate_propagates(box):
    box.add("here", ACME, received=NOW + DAY)
    box.meta_fail["here"] = 500
    with pytest.raises(google_auth.GoogleError):
        mr.candidates(rule(), set())


def test_a_failed_sent_check_propagates(box):
    box.add("here", ACME, received=NOW + DAY)
    box.list_fail["in:sent to:"] = 500
    with pytest.raises(google_auth.GoogleError):
        mr.candidates(rule(), set())


# ---------------------------------------------------------------------------
# run: the preview, the move, the run's time
# ---------------------------------------------------------------------------
def test_preview_week_moves_nothing(box):
    sid = confirm()
    start(sid)
    box.add("m1", ACME, received=NOW + DAY)
    result = mr.run(NOW + 6 * DAY, True)
    assert box.posts() == []
    assert result["moved"] == 0
    assert result["preview"][0]["days_left"] == 1
    assert [m["id"] for m in result["preview"][0]["mails"]] == ["m1"]


def test_day_seven_without_preview_shown_moves_nothing(box):
    confirm()
    kb_store.rules(NOW)                     # the rule exists, its preview never shown
    box.add("m1", ACME, received=NOW + DAY)
    result = mr.run(NOW + 7 * DAY, True)
    assert box.posts() == []
    assert result["moved"] == 0


def test_move_false_moves_nothing(box):
    sid = confirm()
    start(sid)
    box.add("m1", ACME, received=NOW + DAY)
    result = mr.run(NOW + 8 * DAY, False)
    assert box.posts() == []
    assert result["moved"] == 0
    assert [m["id"] for m in result["preview"][0]["mails"]] == ["m1"]


def test_days_left_rounds_up_and_is_zero_when_over(box):
    sid = confirm()
    start(sid)
    assert mr.run(NOW + 2 * DAY + DAY // 2, False)["preview"][0]["days_left"] == 5
    assert mr.run(NOW + 8 * DAY, False)["preview"][0]["days_left"] == 0
    assert sid is not None


def test_trash_uses_trash_url_and_is_undoable(box):
    sid = confirm()
    start(sid)
    box.add("m1", ACME, received=NOW + DAY)
    result = mr.run(NOW + 8 * DAY, True)
    assert result["moved"] == 1 and result["failed"] == 0
    assert [c[1] for c in box.posts()] == [mail.LIST_URL + "/m1/trash"]
    assert "TRASH" in box.labels("m1")
    assert mail_actions.undo("today") == (1, 0)
    assert "TRASH" not in box.labels("m1") and "INBOX" in box.labels("m1")


def test_archive_rule_removes_the_inbox_label(box):
    sid = confirm(action="archive")
    start(sid, "archive")
    box.add("m1", ACME, received=NOW + DAY)
    assert mr.run(NOW + 8 * DAY, True)["moved"] == 1
    assert box.posts()[0][1] == mail.LIST_URL + "/m1/modify"
    assert "INBOX" not in box.labels("m1")


def test_no_delete_request_ever(box):
    sid = confirm()
    start(sid)
    box.add("m1", ACME, received=NOW + DAY)
    mr.run(NOW + 8 * DAY, True)
    assert {c[0] for c in box.google.calls} <= {"GET", "POST"}
    assert all(c[1].startswith(mail.LIST_URL) for c in box.google.calls if c[0] == "POST" and "oauth" not in c[1])
    assert all(c[1].endswith("/trash") or c[1].endswith("/modify") for c in box.posts())
    assert "DELETE" not in Path(mr.__file__).read_text(encoding="utf-8")


def test_a_failed_change_is_counted_and_stays_waiting(box):
    sid = confirm()
    start(sid)
    box.add("bad", ACME, received=NOW + DAY)
    box.add("good", ACME, received=NOW + 2 * DAY)
    box.post_fail["bad"] = 500
    result = mr.run(NOW + 8 * DAY, True)
    assert result["moved"] == 1 and result["failed"] == 1
    assert [m["id"] for m in result["preview"][0]["mails"]] == ["bad"]
    assert kb_store.moved_ids() == {"good"}


def test_run_limit(box, monkeypatch):
    monkeypatch.setattr(mr, "RUN_LIMIT", 3)
    sid = confirm()
    start(sid)
    for i in range(5):
        box.add(f"m{i}", ACME, received=NOW + (i + 1) * 60)
    result = mr.run(NOW + 8 * DAY, True)
    assert result["moved"] == 3
    assert len(box.posts()) == 3
    assert len(result["preview"][0]["mails"]) == 2


def test_restored_mail_pauses_rule_and_is_not_moved_again(box):
    sid = confirm()
    start(sid)
    box.add("m1", ACME, received=NOW + DAY)
    mr.run(NOW + 8 * DAY, True)
    box.restore_to_inbox("m1")                     # you put it back
    result = mr.run(NOW + 9 * DAY, True)
    assert result["paused"] == 1
    assert kb_store.rules(NOW + 9 * DAY) == []
    box.add("m2", ACME, received=NOW + 8 * DAY)
    assert mr.run(NOW + 10 * DAY, True)["moved"] == 0
    assert all(c[1] != mail.LIST_URL + "/m1/trash" for c in box.posts()[1:])
    assert "m1" not in [m["id"] for m in mr.candidates(rule(), set())]   # back in the inbox, never moved again


def test_a_restored_archive_pauses_its_rule(box):
    sid = confirm(action="archive")
    start(sid, "archive")
    box.add("m1", ACME, received=NOW + DAY)
    mr.run(NOW + 8 * DAY, True)
    assert "INBOX" not in box.labels("m1")
    box.restore_to_inbox("m1")
    assert mr.run(NOW + 9 * DAY, True)["paused"] == 1


def test_a_404_on_a_moved_mail_is_not_a_restore(box):
    sid = confirm()
    start(sid)
    box.add("m1", ACME, received=NOW + DAY)
    mr.run(NOW + 8 * DAY, True)
    del box.mails["m1"]                            # gone for good
    assert mr.check_restored(NOW + 9 * DAY) == 0
    assert [r["restored"] for r in kb_store.moved_since(NOW)] == [None]
    assert kb_store.rules(NOW + 9 * DAY)[0]["sender_id"] == sid   # the rule is not paused


def test_check_restored_marks_only_the_mails_back_in_the_inbox(box):
    box.add("back", ACME, received=NOW + DAY)
    box.add("still", ACME, received=NOW + DAY)
    kb_store.add_moved([("back", 1, "trash", "promotions"), ("still", 1, "trash", "promotions")], NOW)
    box.mails["back"]["labels"] = {"INBOX"}
    box.mails["still"]["labels"] = {"TRASH"}
    assert mr.check_restored(NOW + DAY) == 1
    restored = {r["msg_id"]: r["restored"] for r in kb_store.moved_since(NOW)}
    assert restored["back"] is not None and restored["still"] is None


def test_google_error_moves_nothing(box):
    start(confirm(ACME))
    start(confirm(OTHER))
    box.add("a1", ACME, received=NOW + DAY)
    box.add("b1", OTHER, received=NOW + DAY)
    box.meta_fail["b1"] = 500
    with pytest.raises(google_auth.GoogleError):
        mr.run(NOW + 8 * DAY, True)
    assert box.posts() == []
    assert kb_store.moved_ids() == set()
    assert kb_store.meta_get("mail_rules_run_at") is None


def test_a_finished_run_records_its_time(box):
    mr.run(NOW, False)
    assert float(kb_store.meta_get("mail_rules_run_at")) == NOW


def test_due_after_23_hours_or_when_never_run():
    assert mr.due(NOW) is True                             # never run
    kb_store.meta_set("mail_rules_run_at", NOW)
    assert mr.due(NOW + 3600) is False
    assert mr.due(NOW + 23 * 3600) is True
    kb_store.meta_set("mail_rules_run_at", "not a number")
    assert mr.due(NOW) is True


def test_module_imports_no_model():
    tree = ast.parse(Path(mr.__file__).read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    assert not names & MODEL_MODULES


# A no-reply address is not a reply: the word "reply" inside these forms must not keep the mail.
@pytest.mark.parametrize("address", [
    "noreply@shop.example", "no-reply@shop.example", "no_reply@shop.example",
    "donotreply@shop.example", "do-not-reply@shop.example",
])
def test_no_reply_address_is_not_kept_as_a_reply(address):
    assert mr.kept(row(subject="Weekly digest", address=address), {"promotions"}, set()) == ""


@pytest.mark.parametrize("subject", ["Do not reply to this mail", "no-reply offer inside"])
def test_no_reply_subject_is_not_kept_as_a_reply(subject):
    assert mr.kept(row(subject=subject, address="digest@acme.example"), {"promotions"}, set()) == ""


@pytest.mark.parametrize("address", ["replies@x.example", "hit-reply@x.example"])
def test_real_reply_addresses_are_still_kept(address):
    assert mr.kept(row(subject="Weekly digest", address=address), {"promotions"}, set()) == "LinkedIn"
