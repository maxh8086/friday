"""
Every path that moves more than one mail, or moves mail the user did not name, keeps mail about money, a renewal, an
account, a ticket, support, an order, a course or a job reply (mail.keeping_reason), and moves the offers from the same
sender. The paths: the cleanup rules (mail_rules), the first look's trash and archive buttons (mail_first_look), "all in
this filter" and the spoken group actions (server). One mail the user names ("delete this mail") keeps using the
protection only. All mail here is invented, and Google and the model are fakes.
"""

import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import google_auth      # noqa: E402
import mail             # noqa: E402
import mail_actions     # noqa: E402
import mail_first_look  # noqa: E402
import mail_groups      # noqa: E402
import mail_rules       # noqa: E402
import server           # noqa: E402
import settings         # noqa: E402

PAYMENT = "Premium paid for March"     # not a word the protection already keeps
RENEWAL = "Renewal due on 1 May"
OFFER = "Summer offer: 20% off everything"
INSURER = "offers@insurer.example"


def mail_row(mail_id, subject, *, address=INSURER, labels=("INBOX",), category="promotions", starred=False,
             important=False, thread=None):
    return {"id": mail_id, "subject": subject, "sender": "Sample Insurer", "address": address, "inbox": "INBOX" in labels,
            "labels": list(labels), "category": category, "unread": False, "received": 1798462800000,
            "starred": starred, "important": important, "thread": thread or f"t-{mail_id}", "linkedin": False}


# ---------------------------------------------------------------------------
# 1. The cleanup rules
# ---------------------------------------------------------------------------
def test_a_rule_keeps_a_payment_and_a_renewal_and_moves_the_offer():
    assert mail_rules.kept(mail_row("p1", PAYMENT), ["any"], set()) == "payment"
    assert mail_rules.kept(mail_row("r1", RENEWAL), ["any"], set()) == "reminder"
    assert mail_rules.kept(mail_row("o1", OFFER), ["any"], set()) == ""


def test_a_saved_confirmed_rule_keeps_a_payment_without_being_confirmed_again(monkeypatch):
    rows = {"p1": mail_row("p1", PAYMENT), "o1": mail_row("o1", OFFER)}
    monkeypatch.setattr(google_auth, "api", lambda url, params=None, timeout=None: {"messages": []})   # no mail sent to it
    monkeypatch.setattr(mail_rules, "_search_ids", lambda query, limit: list(rows))
    monkeypatch.setattr(mail, "fetch", lambda mail_id: rows[mail_id])
    monkeypatch.setattr(mail_rules.kb_store, "moved_ids", lambda: set())
    rule = {"address": INSURER, "since": 0, "categories": ["promotions"]}
    moved = [row["id"] for row in mail_rules.candidates(rule, set())]
    assert moved == ["o1"]


# ---------------------------------------------------------------------------
# 2. The first look: the reasons, the screen's sender rows, and the trash and archive buttons
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["payment", "reminder", "account", "ticket", "support", "order", "learning",
                                  "job reply"])
def test_every_keeping_reason_is_in_the_first_look_order(kind):
    assert kind in mail_first_look.REASON_ORDER      # a reason missing here crashes the screen


def test_a_payment_mail_gives_the_first_look_a_reason():
    assert mail_first_look._why(mail_row("p1", PAYMENT), set()) == "payment"
    assert mail_first_look._why(mail_row("o1", OFFER), set()) == ""


def test_a_sender_with_a_payment_is_not_pre_ticked_and_an_offer_only_sender_still_is():
    payment = mail_first_look._sender(INSURER, [mail_row("p1", PAYMENT), mail_row("o1", OFFER)], set(), {})
    assert payment["reason"] == "payment"
    offers = mail_first_look._sender("shop@example.com", [mail_row("o2", OFFER, address="shop@example.com")], set(), {})
    assert offers["reason"] == ""


def test_the_first_look_trash_button_keeps_the_payment_and_moves_the_offer(monkeypatch):
    rows = {"p1": mail_row("p1", PAYMENT), "o1": mail_row("o1", OFFER)}
    monkeypatch.setattr(mail_first_look, "_fetch_all", lambda ids, should_stop=None: ([rows[i] for i in ids], 0))
    groups = mail_first_look.fresh_mails([{"action": "trash", "ids": ["p1", "o1"]}], "trash", set())
    assert [[m["id"] for m in mails] for _, _, mails in groups] == [["o1"]]


def test_the_first_look_archive_button_keeps_the_renewal_and_archives_the_offer(monkeypatch):
    rows = {"r1": mail_row("r1", RENEWAL), "o1": mail_row("o1", OFFER)}
    monkeypatch.setattr(mail_first_look, "_fetch_all", lambda ids, should_stop=None: ([rows[i] for i in ids], 0))
    groups = mail_first_look.fresh_mails([{"action": "archive", "ids": ["r1", "o1"]}], "archive", set())
    assert [[m["id"] for m in mails] for _, _, mails in groups] == [["o1"]]


def test_a_first_look_bulk_button_where_every_mail_is_kept_moves_nothing(monkeypatch):
    rows = {"p1": mail_row("p1", PAYMENT)}
    monkeypatch.setattr(mail_first_look, "_fetch_all", lambda ids, should_stop=None: ([rows[i] for i in ids], 0))
    assert mail_first_look.fresh_mails([{"action": "trash", "ids": ["p1"]}], "trash", set()) == []


# ---------------------------------------------------------------------------
# 3. "All in this filter" and the spoken group actions (server)
# ---------------------------------------------------------------------------
def bare_friday(monkeypatch, rows, mail_ids):
    friday = server.Friday.__new__(server.Friday)
    friday.mail_focus = None
    friday.mail_stop = threading.Event()
    friday.mail_confirm = {"token": "t", "view": "v1", "action": "trash", "ids": mail_ids, "capped": False}
    friday.mail_view = {"id": "v1", "filter": "all", "query": "", "group": None, "explain": False,
                        "rows": {f"k{i}": row for i, row in enumerate(rows.values())}}
    friday.mail_group = {"view": "v1", "group": "bills", "at": time.monotonic()}
    friday.sent = []
    friday._fetch_many = lambda ids: [rows.get(i) for i in ids]
    friday._record_mail_change = lambda *args, **kwargs: None
    friday._focus_gone = lambda ids: None
    monkeypatch.setattr(google_auth, "can_change_mail", lambda: True)
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(mail, "replied_threads", lambda: set())
    monkeypatch.setattr(mail_actions, "new_batch", lambda: None)
    return friday


def test_all_in_this_filter_keeps_the_payment_and_trashes_only_the_offer(monkeypatch):
    rows = {"p1": mail_row("p1", PAYMENT), "o1": mail_row("o1", OFFER)}
    friday = bare_friday(monkeypatch, rows, ["p1", "o1"])
    applied = []
    monkeypatch.setattr(mail_actions, "apply", lambda action, mails, batch, label=None: (
        applied.append([m["id"] for m in mails]) or ([m["id"] for m in mails], [])))
    friday._job_confirm({"token": "t"}, lambda message: friday.sent.append(message))
    assert applied == [["o1"]]


def test_a_spoken_trash_of_a_group_keeps_the_payment(monkeypatch):
    rows = {"p1": mail_row("p1", PAYMENT), "o1": mail_row("o1", OFFER)}
    friday = bare_friday(monkeypatch, rows, [])
    text, question = friday._group_question("trash")
    assert question is not None
    assert [m["id"] for m in question["mails"]] == ["o1"]


def test_a_spoken_archive_of_a_group_keeps_the_renewal(monkeypatch):
    rows = {"r1": mail_row("r1", RENEWAL), "o1": mail_row("o1", OFFER)}
    friday = bare_friday(monkeypatch, rows, [])
    text, question = friday._group_question("archive")
    assert question is not None
    assert [m["id"] for m in question["mails"]] == ["o1"]


def test_a_spoken_group_where_every_mail_is_kept_says_nothing_changed(monkeypatch):
    rows = {"p1": mail_row("p1", PAYMENT)}
    friday = bare_friday(monkeypatch, rows, [])
    text, question = friday._group_question("trash")
    assert question is None
    assert text == mail_groups.NOTHING_TO_CHANGE


def test_delete_this_mail_on_a_renewal_still_asks_yes_or_no(monkeypatch):
    row = mail_row("r1", RENEWAL)
    friday = bare_friday(monkeypatch, {"r1": row}, [])
    text, question, view = friday._focus_question(row, "trash")
    assert question is not None                       # the protection alone decides for one named mail
