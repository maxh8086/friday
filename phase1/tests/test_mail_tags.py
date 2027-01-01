"""
Sender tags, step 1 (storage and effects): a sender's "To do" and "Not to do" tags stored in kb_store, cleaned and read
by mail_tags.py, and honoured by the first look (mail_first_look), the mail rules (mail_rules) and the two bulk paths in
server.py ("all in this filter" and the spoken group actions). Made-up example.com data only; Google is a fake.
"""
import threading
import time

import pytest

import kb_store
import mail
import mail_actions
import mail_first_look as fl
import mail_rules as mr
import mail_tags as mt
import google_auth
import server
import settings
from test_mail_first_look import many, gmail, DAY   # noqa: F401
from test_mail_rules import box, rule, confirm, start, row as rule_row, ACME, NOW   # noqa: F401

BILL = "bills@example.com"
ADS = "ads@example.com"
LABELS = {"Label_1": "Clients"}


# ---------------------------------------------------------------------------
# mail_tags.py (pure)
# ---------------------------------------------------------------------------
def test_clean_drops_unknown_column_state_and_tag():
    rows = [("maybe", "trash", "on"), ("do", "trash", "sometimes"), ("do", "fly", "on"), ("do", "trash", "on")]
    assert mt.clean(rows, LABELS) == [("do", "trash", "on")]


def test_clean_label_needs_an_id_you_have():
    rows = [("do", "label:Label_1", "on"), ("do", "label:Label_9", "on"), ("not", "label:CATEGORY_X", "on")]
    assert mt.clean(rows, LABELS) == [("do", "label:Label_1", "on")]


def test_clean_note_is_stripped_single_spaced_cut_to_sixty_and_empty_is_dropped():
    long_text = "  Pay   the  car  loan   " + "x" * 80
    cleaned = mt.clean([("do", "note:" + long_text, "on"), ("do", "note:   \t  ", "on")], LABELS)
    assert len(cleaned) == 1
    text = cleaned[0][1][len("note:"):]
    assert text.startswith("Pay the car loan xxx") and len(text) == 60
    assert "  " not in text and text == text.strip()


def test_clean_same_tag_on_in_both_columns_keeps_not():
    rows = [("do", "archive", "on"), ("not", "archive", "on"), ("do", "trash", "on")]
    assert mt.clean(rows, LABELS) == [("not", "archive", "on"), ("do", "trash", "on")]


def test_blocked_wanted_and_overridden_read_only_on_rows():
    tags = [("not", "trash", "on"), ("do", "archive", "on"), ("not", "archive", "off")]
    assert mt.blocked(tags, "trash") and not mt.blocked(tags, "archive")
    assert mt.wanted(tags, "archive") and not mt.wanted(tags, "trash")
    assert not mt.overridden(tags)
    assert mt.overridden([("not", "trash", "off")])
    assert not mt.blocked([("not", "trash", "refused")], "trash")
    assert not mt.blocked([], "trash") and not mt.wanted([], "archive") and not mt.overridden([])


def test_summarize_and_trash_or_archive_tags():
    rows = [("do", "summarize_trash", "on"), ("not", "summarize_archive", "on")]
    assert mt.clean(rows, LABELS) == rows
    assert mt.wanted(rows, "trash") and not mt.wanted(rows, "archive")
    assert mt.blocked(rows, "archive") and not mt.blocked(rows, "trash")


# ---------------------------------------------------------------------------
# kb_store: storage
# ---------------------------------------------------------------------------
def test_sender_tags_round_trip_sorted_and_filtered_by_address():
    kb_store.set_sender_tags(ADS, "Ads", [("not", "trash", "on"), ("do", "label:Label_1", "on")])
    kb_store.set_sender_tags(BILL, "Bills", [("not", "trash", "off")])
    everything = kb_store.sender_tags()
    assert everything[ADS] == [("do", "label:Label_1", "on"), ("not", "trash", "on")]
    assert everything[BILL] == [("not", "trash", "off")]
    assert kb_store.sender_tags([ADS]) == {ADS: everything[ADS]}
    assert kb_store.sender_tags([]) == {}


def test_set_sender_tags_replaces_the_senders_rows():
    kb_store.set_sender_tags(ADS, "Ads", [("not", "trash", "on"), ("do", "archive", "on")])
    kb_store.set_sender_tags(ADS, "Ads", [("do", "note:check monthly", "on")])
    assert kb_store.sender_tags([ADS]) == {ADS: [("do", "note:check monthly", "on")]}


def test_forget_senders_removes_their_tags_and_no_one_elses():
    kb_store.set_sender_tags(ADS, "Ads", [("not", "trash", "on")])
    kb_store.set_sender_tags(BILL, "Bills", [("not", "trash", "off")])
    with kb_store._db() as conn:
        sid = conn.execute("SELECT id FROM mail_sender WHERE address = ?", (ADS,)).fetchone()[0]
    kb_store.forget_senders([sid])
    assert kb_store.sender_tags([ADS]) == {}
    assert kb_store.sender_tags([BILL]) == {BILL: [("not", "trash", "off")]}


# ---------------------------------------------------------------------------
# mail_first_look.fresh_mails
# ---------------------------------------------------------------------------
def _trash_row(address, ids, action="trash"):
    return {"key": f"{action}:{address}", "address": address, "action": action, "ids": list(ids)}


def test_blocked_sender_is_left_out_by_fresh_mails_for_trash_archive_and_tag(gmail):
    gmail.add("a1", labels=["INBOX"], sender=f"Ads <{ADS}>", subject="Summer sale")
    gmail.add("a2", labels=["INBOX", "Label_1"], sender=f"Ads <{ADS}>", subject="Summer sale")
    tags = {ADS: [("not", "trash", "on"), ("not", "archive", "on"), ("not", "label:Label_1", "on")]}
    assert fl.fresh_mails([_trash_row(ADS, ["a1"])], "trash", set(), tags=tags) == []
    assert fl.fresh_mails([_trash_row(ADS, ["a1"], "archive")], "archive", set(), tags=tags) == []
    assert fl.fresh_mails([_trash_row(ADS, ["a1"], "tag:Label_1")], "tag", set(), tags=tags) == []


def test_blocking_trash_leaves_archive_of_the_same_sender_alone(gmail):
    gmail.add("a1", labels=["INBOX"], sender=f"Ads <{ADS}>", subject="Summer sale")
    tags = {ADS: [("not", "trash", "on")]}
    archived = fl.fresh_mails([_trash_row(ADS, ["a1"], "archive")], "archive", set(), tags=tags)
    assert [(a, [m["id"] for m in ms]) for a, _, ms in archived] == [("archive", ["a1"])]


def test_overridden_lets_a_bill_subject_be_trashed_but_not_a_mail_already_in_trash(gmail):
    gmail.add("b1", labels=["INBOX"], sender=f"Bills <{BILL}>", subject="Your security code")
    gmail.add("b2", labels=["TRASH"], sender=f"Bills <{BILL}>", subject="Your security code")
    row = _trash_row(BILL, ["b1", "b2"])
    assert fl.fresh_mails([row], "trash", set()) == []                       # protected by its subject
    overridden = {BILL: [("not", "trash", "off")]}
    out = fl.fresh_mails([row], "trash", set(), tags=overridden)
    assert [(a, [m["id"] for m in ms]) for a, _, ms in out] == [("trash", ["b1"])]


def test_adding_no_tags_changes_nothing_in_fresh_mails(gmail):
    gmail.add("t1", labels=["INBOX"], subject="Summer sale")
    gmail.add("t2", labels=["INBOX"], subject="Your invoice is ready")
    row = _trash_row("deals@example.com", ["t1", "t2"])
    plain = fl.fresh_mails([row], "trash", set())
    assert fl.fresh_mails([row], "trash", set(), tags={}) == plain
    assert fl.fresh_mails([row], "trash", set(), tags={"other@example.com": []}) == plain
    assert [(a, [m["id"] for m in ms]) for a, _, ms in plain] == [("trash", ["t1"])]


# ---------------------------------------------------------------------------
# mail_first_look.analyse: tags, defaults and the start state
# ---------------------------------------------------------------------------
def _rows_of(screen):
    return {r["address"]: r for g in screen["groups"] for r in g["rows"]}


def test_analyse_rows_gain_tags_and_defaults_and_a_blocked_row_starts_unticked():
    ads = many(ADS, 12, span=10, state="trash", category="promotions")
    screen = fl.analyse(ads, set(), {}, {}, sender_tags={ADS: [("not", "trash", "on")]})
    row = _rows_of(screen)[ADS]
    assert row["action"] == "trash" and row["ticked"] is False
    assert row["tags"] == [("not", "trash", "on")]
    assert row["defaults"] == [{"col": "do", "tag": "trash", "why": "what you did"}]


def test_a_wanted_tag_starts_ticked_and_a_protected_sender_gets_a_not_trash_default():
    bills = many(BILL, 12, span=10, state="archived", subject="Your receipt for March")
    screen = fl.analyse(bills, set(), {}, {}, sender_tags={BILL: [("do", "archive", "on")]})
    row = _rows_of(screen)[BILL]
    assert row["action"] == "archive" and row["ticked"] is True
    assert row["tags"] == [("do", "archive", "on")]
    assert {"col": "not", "tag": "trash", "why": "bill or security"} in row["defaults"]
    assert not any(d["col"] == "do" and d["tag"] == "trash" for d in row["defaults"])


def test_analyse_without_sender_tags_has_empty_tags_and_the_same_start_state():
    ads = many(ADS, 12, span=10, state="trash", category="promotions")
    plain = _rows_of(fl.analyse(ads, set(), {}, {}))[ADS]
    assert plain["tags"] == [] and plain["ticked"] is True


# ---------------------------------------------------------------------------
# mail_rules: candidates and run
# ---------------------------------------------------------------------------
def test_candidates_skip_a_blocked_sender(box):
    box.add("m1", ACME, received=NOW + DAY)
    kb_store.set_sender_tags(ACME, "Acme Deals", [("not", "trash", "on")])
    assert mr.candidates(rule(), set()) == []
    kb_store.set_sender_tags(ACME, "Acme Deals", [])
    assert [m["id"] for m in mr.candidates(rule(), set())] == ["m1"]


def test_overridden_lets_a_bill_subject_be_a_rule_candidate(box):
    box.add("m1", ACME, received=NOW + DAY, subject="Your security code")
    assert mr.candidates(rule(), set()) == []
    kb_store.set_sender_tags(ACME, "Acme Deals", [("not", "trash", "off")])
    assert [m["id"] for m in mr.candidates(rule(), set())] == ["m1"]


def test_a_rule_run_moves_nothing_for_a_blocked_sender(box):
    sid = confirm()
    start(sid)
    kb_store.set_sender_tags(ACME, "Acme Deals", [("not", "trash", "on")])
    box.add("m1", ACME, received=NOW + DAY)
    result = mr.run(NOW + 8 * DAY, True)
    assert box.posts() == []
    assert result["moved"] == 0


# ---------------------------------------------------------------------------
# server.py bulk paths: "all in this filter" and the spoken group actions
# ---------------------------------------------------------------------------
def bulk_row(mail_id, subject, address, category="promotions", labels=("INBOX",)):
    return rule_row(mail_id, address=address, name=address.split("@")[0].title(), subject=subject,
                    category=category, labels=labels)


def bare_friday(monkeypatch, rows, mail_ids, group="bills", action="trash"):
    friday = server.Friday.__new__(server.Friday)
    friday.mail_focus = None
    friday.mail_stop = threading.Event()
    friday.mail_confirm = {"token": "t", "view": "v1", "action": action, "ids": mail_ids, "capped": False}
    friday.mail_view = {"id": "v1", "filter": "all", "query": "", "group": None, "explain": False,
                        "rows": {f"k{i}": r for i, r in enumerate(rows.values())}}
    friday.mail_group = {"view": "v1", "group": group, "at": time.monotonic()}
    friday.sent = []
    friday._fetch_many = lambda ids: [rows.get(i) for i in ids]
    friday._record_mail_change = lambda *args, **kwargs: None
    friday._focus_gone = lambda ids: None
    monkeypatch.setattr(google_auth, "can_change_mail", lambda: True)
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(mail, "replied_threads", lambda: set())
    monkeypatch.setattr(mail_actions, "new_batch", lambda: None)
    return friday


def _applied(monkeypatch):
    applied = []
    monkeypatch.setattr(mail_actions, "apply", lambda action, mails, batch, label=None: (
        applied.append([m["id"] for m in mails]) or ([m["id"] for m in mails], [])))
    return applied


def test_all_in_this_filter_leaves_out_a_blocked_sender(monkeypatch):
    rows = {"b1": bulk_row("b1", "Summer sale", ADS), "o1": bulk_row("o1", "Weekend offer", "shop@example.org")}
    kb_store.set_sender_tags(ADS, "Ads", [("not", "trash", "on")])
    friday = bare_friday(monkeypatch, rows, ["b1", "o1"])
    applied = _applied(monkeypatch)
    friday._job_confirm({"token": "t"}, lambda message: friday.sent.append(message))
    assert applied == [["o1"]]


def test_all_in_this_filter_trashes_a_bill_for_an_overridden_sender(monkeypatch):
    rows = {"s1": bulk_row("s1", "Your security code", BILL, category="main")}
    friday = bare_friday(monkeypatch, rows, ["s1"])
    applied = _applied(monkeypatch)
    friday._job_confirm({"token": "t"}, lambda message: friday.sent.append(message))
    assert "s1" not in sum(applied, [])                                   # protected: kept
    kb_store.set_sender_tags(BILL, "Bills", [("not", "trash", "off")])
    friday = bare_friday(monkeypatch, rows, ["s1"])
    friday._job_confirm({"token": "t"}, lambda message: friday.sent.append(message))
    assert sum(applied, []) == ["s1"]


def test_spoken_trash_group_leaves_out_a_blocked_sender(monkeypatch):
    rows = {"b1": bulk_row("b1", "Summer sale", ADS), "o1": bulk_row("o1", "Weekend offer", "shop@example.org")}
    kb_store.set_sender_tags(ADS, "Ads", [("not", "trash", "on")])
    friday = bare_friday(monkeypatch, rows, [])
    text, question = friday._group_question("trash")
    assert question is not None
    assert [m["id"] for m in question["mails"]] == ["o1"]


def test_spoken_trash_group_takes_a_bill_for_an_overridden_sender(monkeypatch):
    rows = {"s1": bulk_row("s1", "Your security code", BILL, category="main"),
            "o1": bulk_row("o1", "Weekend offer", "shop@example.org")}
    kb_store.set_sender_tags(BILL, "Bills", [("not", "trash", "off")])
    friday = bare_friday(monkeypatch, rows, [])
    text, question = friday._group_question("trash")
    assert [m["id"] for m in question["mails"]] == ["s1", "o1"]


def test_spoken_archive_group_leaves_out_a_blocked_sender(monkeypatch):
    rows = {"b1": bulk_row("b1", "Summer sale", ADS), "o1": bulk_row("o1", "Weekend offer", "shop@example.org")}
    kb_store.set_sender_tags(ADS, "Ads", [("not", "archive", "on")])
    friday = bare_friday(monkeypatch, rows, [], action="archive")
    text, question = friday._group_question("archive")
    assert [m["id"] for m in question["mails"]] == ["o1"]
