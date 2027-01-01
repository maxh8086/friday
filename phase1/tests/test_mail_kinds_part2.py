"""
Mail Kinds Part 2 core backend tests:
1. mail.classify_kind and mail.is_movable_kind
2. kb_store mail_item.kind migration, write_sync persistence, backfill_mail_kinds, NULL/unknown fallback,
   and friday_tag / tag_map CRUD
3. mail_tags ftag:<key> validation, parsing, and cleaning without changing label:<Gmail id>
4. mail_first_look n >= 3 pre-filter before _fit() and per-sender content kind breakdown on rows
5. mail_tag_suggest.suggest_protections protective-only invariant, is_secret filter, and error/timeout safety

Made-up example.com / example.org data only; no network, no real data folder, no real model.
"""

import asyncio
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

import intent
import kb_store
import llama
import mail
import mail_first_look as fl
import mail_tag_suggest as mts
import mail_tags as mt
from google_fakes import json_reply
from test_listening import env, run   # noqa: F401
from test_first_look_server import (API, changeable, canned, in_inbox, last, sent, ticked_keys,   # noqa: F401
                                    trash_rows, url_safe, usual_rows)
from test_mail_first_look import gmail, mk, many, groups   # noqa: F401

HUD = Path(__file__).resolve().parents[1] / "hud"


# ---------------------------------------------------------------------------
# 1. mail.classify_kind & mail.is_movable_kind
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("subject, expected", [
    ("Premium receipt for March", "payment"),
    ("Renewal due on 15 April", "reminder"),
    ("Monthly statement ready", "account"),
    ("PNR 987654 confirmed", "ticket"),
    ("Ticket number 4412 updated", "support"),
    ("Your order has shipped", "order"),
    ("Assignment 2 feedback", "learning"),
    ("Offer letter from Acme", "job reply"),
    ("Renew now, 10% off your premium", "payment"),
])
def test_classify_kind_checks_keeping_reason_first_even_in_promotions(subject, expected):
    row = {"subject": subject, "category": "promotions", "labels": ["INBOX", "CATEGORY_PROMOTIONS"]}
    assert mail.classify_kind(row) == expected
    assert mail.is_movable_kind(expected) is False


@pytest.mark.parametrize("subject", [
    "Summer sale: 20% off everything",
    "Weekend offer on shoes",
    "Flash sale - flat 50% off",
    "Exclusive coupon code inside",
    "Mega deals this Friday",
])
def test_classify_kind_detects_explicit_offer_terms_in_main(subject):
    row = {"subject": subject, "category": "main", "labels": ["INBOX"]}
    assert mail.classify_kind(row) == "offer"
    assert mail.is_movable_kind("offer") is True


def test_classify_kind_promotions_category_or_label_with_no_keeping_reason_is_offer():
    assert mail.classify_kind({"subject": "Weekly digest", "category": "promotions", "labels": ["INBOX"]}) == "offer"
    assert mail.classify_kind({"subject": "Weekly digest", "category": "main",
                                "labels": ["INBOX", "CATEGORY_PROMOTIONS"]}) == "offer"


@pytest.mark.parametrize("row", [
    {"subject": "Hello from the team", "category": "main", "labels": ["INBOX"]},
    {"subject": "Notes from Tuesday sync", "category": "social", "labels": ["INBOX", "CATEGORY_SOCIAL"]},
    {},
    None,
])
def test_classify_kind_defaults_safely_to_other_and_not_movable(row):
    assert mail.classify_kind(row) == "other"
    assert mail.is_movable_kind("other") is False


# ---------------------------------------------------------------------------
# 2. kb_store: mail_item.kind migration, write_sync, backfill, friday_tag & tag_map
# ---------------------------------------------------------------------------
def _sync_mail(mid, subject="Summer sale", category="promotions", address="deals@example.com", **extra):
    row = {"msg_id": mid, "thread_id": "t-" + mid, "address": address, "name": "Sender",
           "category": category, "subject": subject, "received_at": 1_750_000_000.0,
           "unread": 0, "inbox": 1, "trash": 0}
    row.update(extra)
    return row


def test_mail_item_kind_persists_on_write_sync_and_defaults_null_or_unknown_to_other():
    kb_store.write_sync(mails=[
        _sync_mail("m-offer", subject="Weekend sale 30% off", category="main"),
        _sync_mail("m-pay", subject="Invoice 101 ready", category="promotions"),
        _sync_mail("m-other", subject="Quarterly update", category="primary"),
        _sync_mail("m-explicit", subject="Hello", category="primary", kind="ticket"),
    ])
    known = kb_store.mail_known(["m-offer", "m-pay", "m-other", "m-explicit"])
    assert known["m-offer"]["kind"] == "offer"
    assert known["m-pay"]["kind"] == "payment"
    assert known["m-other"]["kind"] == "other"
    assert known["m-explicit"]["kind"] == "ticket"

    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        with conn:
            conn.execute("UPDATE mail_item SET kind = NULL WHERE msg_id = 'm-offer'")
            conn.execute("UPDATE mail_item SET kind = 'mystery' WHERE msg_id = 'm-pay'")
    reloaded = kb_store.mail_known(["m-offer", "m-pay"])
    assert reloaded["m-offer"]["kind"] == "other"
    assert reloaded["m-pay"]["kind"] == "other"


def test_mail_item_kind_alter_table_migration_on_legacy_db():
    kb_store.PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        with conn:
            for stmt in kb_store.SCHEMA:
                if "CREATE TABLE IF NOT EXISTS mail_item " in stmt:
                    conn.execute(
                        "CREATE TABLE mail_item (msg_id TEXT PRIMARY KEY, thread_id TEXT, sender_id INTEGER, "
                        "category TEXT, subject TEXT, received_at REAL, unread INTEGER, inbox INTEGER, trash INTEGER)"
                    )
                else:
                    conn.execute(stmt)
            conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', '1')")
            conn.execute("INSERT INTO mail_sender (id, address, name, thing_id) VALUES (1, 'a@example.com', 'A', NULL)")
            conn.execute(
                "INSERT INTO mail_item (msg_id, thread_id, sender_id, category, subject, received_at, unread, inbox, trash) "
                "VALUES ('old-1', 't1', 1, 'promotions', 'Flat 20% off', 1000.0, 0, 1, 0)"
            )
    known = kb_store.mail_known(["old-1"])
    assert known["old-1"]["kind"] == "other"
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(mail_item)")}
    assert "kind" in cols


def test_backfill_mail_kinds_updates_null_with_subject_and_skips_pruned_or_existing():
    kb_store.write_sync(mails=[
        _sync_mail("m-null-offer", subject="Summer sale", category="main"),
        _sync_mail("m-null-pay", subject="Premium receipt", category="primary"),
        _sync_mail("m-pruned-empty", subject="", category="promotions"),
        _sync_mail("m-pruned-none", subject=None, category="promotions"),
        _sync_mail("m-already", subject="Weekend sale", category="promotions", kind="account"),
    ])
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        with conn:
            conn.execute("UPDATE mail_item SET kind = NULL WHERE msg_id != 'm-already'")
    updated = kb_store.backfill_mail_kinds()
    assert updated == 2
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        rows = dict(conn.execute("SELECT msg_id, kind FROM mail_item").fetchall())
    assert rows["m-null-offer"] == "offer"
    assert rows["m-null-pay"] == "payment"
    assert rows["m-pruned-empty"] is None
    assert rows["m-pruned-none"] is None
    assert rows["m-already"] == "account"
    assert kb_store.mail_known(["m-pruned-empty", "m-pruned-none"])["m-pruned-empty"]["kind"] == "other"


def test_backfill_mail_kinds_supports_custom_classifier_and_sanitizes_unknown():
    kb_store.write_sync(mails=[
        _sync_mail("m1", subject="Custom subject", category="primary"),
        _sync_mail("m2", subject="Bogus subject", category="primary"),
    ])
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        with conn:
            conn.execute("UPDATE mail_item SET kind = NULL")
    calls = []

    def fake_clf(row):
        calls.append(row["msg_id"])
        return "reminder" if row["msg_id"] == "m1" else "not-a-kind"

    assert kb_store.backfill_mail_kinds(classifier=fake_clf) == 2
    assert set(calls) == {"m1", "m2"}
    known = kb_store.mail_known(["m1", "m2"])
    assert known["m1"]["kind"] == "reminder"
    assert known["m2"]["kind"] == "other"


def test_friday_tag_and_tag_map_crud():
    assert kb_store.list_friday_tags() == []
    t1 = kb_store.upsert_friday_tag("Work Bills!", "Work & Bills", now=100.0)
    assert t1 == {"key": "work-bills", "name": "Work & Bills", "created_at": 100.0}
    t1_updated = kb_store.upsert_friday_tag("work-bills", "Utilities & Bills", now=200.0)
    assert t1_updated == {"key": "work-bills", "name": "Utilities & Bills", "created_at": 100.0}
    kb_store.upsert_friday_tag("tax_2027", "Tax 2027", now=150.0)
    assert [t["key"] for t in kb_store.list_friday_tags()] == ["tax_2027", "work-bills"]

    with pytest.raises(ValueError):
        kb_store.upsert_friday_tag("!!!", "Bad")
    with pytest.raises(ValueError):
        kb_store.upsert_friday_tag("ok", "   ")

    # Optional 0-or-1 provider mapping per (tag_key, provider)
    kb_store.set_tag_map("Work Bills!", "Gmail", "Label_1", "Bills")
    kb_store.set_tag_map("work-bills", "gmail", "Label_2", "Bills New")
    kb_store.set_tag_map("work-bills", "outlook", "cat-bills", "Bills")
    assert kb_store.get_tag_maps(tag_key="work-bills") == [
        {"tag_key": "work-bills", "provider": "gmail", "external_id": "Label_2", "external_name": "Bills New"},
        {"tag_key": "work-bills", "provider": "outlook", "external_id": "cat-bills", "external_name": "Bills"},
    ]
    assert kb_store.get_tag_maps(provider="outlook") == [
        {"tag_key": "work-bills", "provider": "outlook", "external_id": "cat-bills", "external_name": "Bills"},
    ]

    kb_store.set_sender_tags("bills@example.com", "Bills", [("do", "ftag:work-bills", "on")])
    assert kb_store.delete_friday_tag("work-bills") is True
    assert kb_store.delete_friday_tag("work-bills") is False
    assert [t["key"] for t in kb_store.list_friday_tags()] == ["tax_2027"]
    assert kb_store.get_tag_maps(tag_key="work-bills") == []
    assert kb_store.sender_tags(["bills@example.com"]) == {}


# ---------------------------------------------------------------------------
# 3. mail_tags: ftag:<key> support without touching label:<Gmail id>
# ---------------------------------------------------------------------------
def test_mail_tags_supports_ftag_and_leaves_label_untouched():
    labels = {"Label_1": "Clients"}
    assert mt.is_valid("ftag:work_bills-1", labels) is True
    assert mt.is_valid("ftag:work-bills", labels, friday_tags={"work-bills"}) is True
    assert mt.is_valid("ftag:missing", labels, friday_tags={"work-bills"}) is False
    assert mt.is_valid("ftag:bad key", labels) is False
    assert mt.is_valid("ftag:", labels) is False
    assert mt.is_valid("label:Label_1", labels) is True
    assert mt.is_valid("label:Label_999", labels) is False

    assert mt.parse_tag("ftag:Work_1") == ("ftag", "work_1")
    assert mt.parse_tag("label:Label_1") == ("label", "Label_1")
    assert mt.parse_tag("trash") == ("action", "trash")
    assert mt.parse_tag("note:  hello  ") == ("note", "hello")
    assert mt.parse_tag("ftag:bad key!") is None

    cleaned = mt.clean([
        ("do", "ftag:Work_1", "on"),
        ("do", "ftag:bad key!", "on"),
        ("do", "ftag:", "on"),
        ("do", "label:Label_1", "on"),
        ("do", "label:Unknown", "on"),
        ("not", "ftag:shared", "on"),
        ("do", "ftag:shared", "on"),
    ], labels)
    assert cleaned == [
        ("do", "ftag:work_1", "on"),
        ("do", "label:Label_1", "on"),
        ("not", "ftag:shared", "on"),
    ]
    assert mt.clean([("do", "ftag:work_1", "on"), ("do", "ftag:other", "on")],
                    labels, friday_tags={"work_1"}) == [("do", "ftag:work_1", "on")]


# ---------------------------------------------------------------------------
# 4. mail_first_look: n >= 3 pre-filter & per-sender content kind breakdown
# ---------------------------------------------------------------------------
def test_first_look_excludes_one_and_two_mail_senders_including_never_trashed():
    one = [mk("one-0", address="one@example.com", state="inbox", starred=True)]
    two = many("two@example.com", 2, span=1.0, state="trash", starred=True)
    three = many("three@example.com", 3, span=1.0, state="inbox", starred=True)
    screen = fl.analyse(one + two + three, set(), {}, {})
    g = groups(screen)
    assert screen["senders"] == 1
    assert screen["total"] == 6
    assert [r["address"] for r in g["never_trashed"]] == ["three@example.com"]


def test_first_look_content_kind_breakdown_and_one_row_per_sender_action():
    mails = (
        [mk(f"o-{i}", address="shop@example.com", state="trash", days=i * 0.25,
            category="promotions", subject="Weekend sale 20% off", tags=("Label_1",))
         for i in range(41)]
        + [mk(f"p-{i}", address="shop@example.com", state="trash", days=10.5 + i * 0.1,
              category="main", subject="Your payment receipt", tags=("Label_1",))
           for i in range(3)]
        + [mk(f"r-{i}", address="shop@example.com", state="trash", days=11.0 + i * 0.1,
              category="main", subject="Renewal due tomorrow", tags=("Label_1",))
           for i in range(2)]
        + many("plain@example.org", 12, span=8.0, state="archived", category="main", subject="Hello from team")
    )
    screen = fl.analyse(mails, set(), {"Label_1": "Receipts"}, {})
    g = groups(screen)
    assert len(g["tag"]) == 1
    assert len(g["never_trashed"]) == 1  # shop@example.com has payment/reminder reason so protected from trash
    shop_tag = g["tag"][0]
    shop_nt = g["never_trashed"][0]
    assert shop_tag["action"] == "tag:Label_1"
    assert shop_nt["action"] is None
    for row in (shop_tag, shop_nt):
        assert row["kinds"] == {"offer": 41, "payment": 3, "reminder": 2}
        assert row["moves_count"] == 41
        assert row["kept_count"] == 5
        assert row["content_summary"] == "41 offers (moves) | 3 payments, 2 reminders (kept)"

    plain_row = g["archive"][0]
    assert plain_row["kinds"] == {"other": 12}
    assert plain_row["moves_count"] == 0
    assert plain_row["kept_count"] == 12
    assert plain_row["content_summary"] == "12 kept"


# ---------------------------------------------------------------------------
# 5. mail_tag_suggest.suggest_protections
# ---------------------------------------------------------------------------
def test_suggest_protections_filters_protected_and_secret_and_sends_sender_subject_only():
    seen = []
    rows = [
        mk("m-keep", address="a@example.com", subject="Invoice 991"),          # keeping_reason != "" -> skip
        mk("m-star", address="b@example.com", subject="Hello", starred=True),  # protected -> skip
        mk("m-replied", address="c@example.com", subject="Hello", thread="t-rep"),  # replied -> skip
        mk("m-secret", address="d@example.com", subject="Your pin 482910"),    # is_secret -> skip
        mk("m-ambig", address="e@example.com", subject="Reminder about upcoming annual checkup"),
        mk("m-ambig2", address="f@example.com", subject="Notice from city municipal office"),
    ]

    def fake_call(body):
        seen.append(body)
        return json.dumps({"s": [{"kind": "reminder"}, {"kind": "account"}]})

    out = mts.suggest_protections(rows, call=fake_call, replied={"t-rep"})
    assert out == {"m-ambig": "reminder", "m-ambig2": "account"}
    assert len(seen) == 1
    user_text = seen[0]["messages"][1]["content"]
    assert "482910" not in user_text
    assert "Invoice 991" not in user_text
    assert "m-ambig" not in user_text
    assert "E | Reminder about upcoming annual checkup" in user_text
    assert "F | Notice from city municipal office" in user_text


def test_suggest_protections_enforces_protective_only_invariant():
    rows = [
        mk("m1", address="a@example.com", subject="Ambiguous notice 1"),
        mk("m2", address="b@example.com", subject="Ambiguous notice 2"),
        mk("m3", address="c@example.com", subject="Ambiguous notice 3"),
        mk("m4", address="d@example.com", subject="Ambiguous notice 4"),
    ]

    def rogue_call(body):
        return json.dumps({"s": [
            {"kind": "offer"},
            {"kind": "trash"},
            {"kind": "kept"},
            {"kind": "payment"},
        ]})

    out = mts.suggest_protections(rows, call=rogue_call)
    assert out == {"m3": "kept", "m4": "payment"}
    assert "offer" not in out.values()
    assert "trash" not in out.values()


@pytest.mark.parametrize("bad_return", [
    None,
    "",
    "not json",
    json.dumps({"s": "bad"}),
    json.dumps({"s": [{"kind": "payment"}, {"kind": "payment"}]}),  # wrong count for 1 row
])
def test_suggest_protections_invalid_or_timeout_returns_empty(bad_return):
    rows = [mk("m1", address="a@example.com", subject="Ambiguous notice")]
    assert mts.suggest_protections(rows, call=lambda body: bad_return) == {}


def test_suggest_protections_handles_exceptions_and_missing_model(monkeypatch):
    rows = [mk("m1", address="a@example.com", subject="Ambiguous notice")]
    assert mts.suggest_protections(rows, call=lambda body: (_ for _ in ()).throw(TimeoutError("timeout"))) == {}
    monkeypatch.setattr(intent, "model_ready", lambda: False)
    monkeypatch.setattr(llama, "call", lambda *a, **k: pytest.fail("model reached"))
    assert mts.suggest_protections(rows) == {}


def test_suggest_protections_chunks_by_ten_and_honours_should_stop():
    calls = []

    def call(body):
        calls.append(len(body["messages"][1]["content"].splitlines()))
        return json.dumps({"s": [{"kind": "kept"}] * calls[-1]})

    rows = [mk(f"m-{i}", address=f"u{i}@example.com", subject=f"General update {i}") for i in range(23)]
    out = mts.suggest_protections(rows, call=call)
    assert calls == [10, 10, 3]
    assert len(out) == 23

    calls.clear()
    stopped = mts.suggest_protections(rows, call=call, should_stop=lambda: len(calls) >= 1)
    assert calls == [10]
    assert len(stopped) == 10


# ---------------------------------------------------------------------------
# 6. server.py: first_look_message breakdown, async first_look_protections,
#    bulk confirm scope/count across filtered UI, and untouched label:<id>
# ---------------------------------------------------------------------------
def test_server_first_look_message_passes_breakdown_without_gmail_ids(env, monkeypatch):
    rows = url_safe(
        [mk(f"o-{i}", address="shop@example.com", state="trash", days=i * 0.5,
            category="promotions", subject="Weekend sale 20% off") for i in range(10)]
        + [mk("p-1", address="shop@example.com", state="trash", days=6.0,
              category="main", subject="Your payment receipt"),
           mk("r-1", address="shop@example.com", state="trash", days=7.0,
              category="main", subject="Renewal due tomorrow")]
    )
    canned(monkeypatch, rows)
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))
    msg = env.j.first_look_message()
    out_rows = [r for g in msg["screen"]["groups"] for r in g["rows"]]
    assert len(out_rows) == 1
    row = out_rows[0]
    assert "ids" not in row
    assert row["kinds"] == {"offer": 10, "payment": 1, "reminder": 1}
    assert row["moves_count"] == 10
    assert row["kept_count"] == 2
    assert row["content_summary"] == "10 offers (moves) | 1 payment, 1 reminder (kept)"


def test_server_async_first_look_protections_updates_kept_and_protects_without_changing_ticks(env, gmail, monkeypatch):
    promos = url_safe(many("deals@example.com", 10, span=10.0, state="trash", category="promotions",
                           subject="Weekend sale 20% off"))
    ambig = url_safe([
        mk("amb-1", address="deals@example.com", state="trash", days=11.0, category="main",
           subject="Notice from city municipal office"),
        mk("sec-1", address="deals@example.com", state="trash", days=12.0, category="main",
           subject="Your login code is 482910"),
    ])
    all_rows = promos + ambig
    in_inbox(gmail, all_rows)
    seen_candidates = []

    def fake_suggest_protections(candidates, call=None, replied=None, should_stop=None):
        seen_candidates.extend(candidates)
        return {
            "amb-1": "account",      # protective keeping kind -> promoted
            promos[0]["id"]: "offer",  # non-protective -> must be ignored
            promos[1]["id"]: "trash",  # non-protective -> must be ignored
            promos[2]["id"]: "kept",   # unsure/general -> must not clobber offer
        }

    # Keep ids readable for amb-1 / sec-1 while keeping url-safe ids for Gmail posts
    ambig[0]["id"] = "amb-1"
    ambig[1]["id"] = "sec-1"
    for m in ambig:
        gmail.add(m["id"], labels=["INBOX"], sender="Deals <deals@example.com>")

    monkeypatch.setattr(mts, "suggest_protections", fake_suggest_protections)
    canned(monkeypatch, all_rows)
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))

    # Secret subject and already-protected rows must never reach suggest_protections
    assert all("482910" not in (c.get("subject") or "") for c in seen_candidates)
    assert any(c["id"] == "amb-1" for c in seen_candidates)

    types = [m.get("type") for m in env.sent]
    assert types.index("first_look") < types.index("first_look_suggestions") < types.index("first_look_protections")

    prot_msg = last(env, "first_look_protections")
    assert prot_msg["look"] == env.j.first_look["id"]
    upd = prot_msg["protections"]["deals@example.com"]
    assert upd["reason"] == "account"
    assert upd["protected"] is True
    assert upd["kinds"]["account"] == 1
    assert upd["moves_count"] == 10
    assert upd["kept_count"] == 2
    assert "1 account" in upd["content_summary"]

    # Ticks on the held look must NOT be changed by async protection fallback
    row = env.j.first_look["screen"]["groups"][0]["rows"][0]
    assert row["ticked"] is True
    assert {"col": "not", "tag": "trash", "why": "account"} in row["defaults"]
    assert "offer" not in upd["kinds"] or upd["kinds"]["offer"] == 10


def test_server_protection_fallback_error_or_timeout_shows_no_error_and_stays_safe(env, monkeypatch):
    rows = url_safe(many("plain@example.com", 4, span=5.0, state="archived", category="main",
                         subject="Weekly check-in"))

    def boom(*a, **k):
        raise TimeoutError("local model timed out")

    monkeypatch.setattr(mts, "suggest_protections", boom)
    canned(monkeypatch, rows)
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))

    assert [m for m in env.sent if m.get("type") == "first_look" and m.get("state") == "failed"] == []
    assert sent(env, "google_result") == []
    prot_msg = last(env, "first_look_protections")
    assert prot_msg["protections"] == {}
    row = env.j.first_look["screen"]["groups"][0]["rows"][0]
    assert row["kept_count"] == 4 and row["moves_count"] == 0


def test_server_protection_fallback_ignores_stale_look(env, monkeypatch):
    rows = url_safe(many("plain@example.com", 4, span=5.0, state="archived", category="main",
                         subject="Weekly check-in"))

    def swap_look(candidates, **k):
        env.j.first_look = dict(env.j.first_look, id="newer-look-id")
        return {candidates[0]["id"]: "reminder"}

    monkeypatch.setattr(mts, "suggest_protections", swap_look)
    canned(monkeypatch, rows)
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))
    assert sent(env, "first_look_protections") == []


def test_server_bulk_act_and_confirm_act_on_all_ticked_rows_and_preserve_label_tags(env, gmail, monkeypatch):
    posted = []

    def responder(method, url, headers, body=None, timeout=20):
        if method == "POST":
            posted.append((url, body))
            return json_reply({})
        return gmail._route(method, url, headers, body)

    gmail.google.routes.insert(0, (API + "/messages/", responder))
    deals = url_safe(many("deals@example.com", 10, span=10.0, state="trash", category="promotions",
                          subject="Weekend sale 20% off"))
    news = url_safe(many("news@example.com", 4, span=5.0, state="trash", category="main",
                         subject="General update"))
    tagged = url_safe(many("clients@example.com", 10, span=10.0, state="inbox", category="main",
                           subject="Project check-in", tags=("Label_1",)))
    for m in deals + news:
        gmail.add(m["id"], labels=["INBOX"], sender=m["sender"])
    for m in tagged:
        gmail.add(m["id"], labels=["INBOX", "Label_1"], sender="Clients <clients@example.com>")

    canned(monkeypatch, deals + news + tagged, tags={"Label_1": "Clients"})
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))
    look = env.j.first_look["id"]

    # Tick both trash rows (even if UI had a filter active) and act with an extraneous filter field
    all_trash_keys = [r["key"] for g in env.j.first_look["screen"]["groups"] for r in g["rows"]
                      if r["action"] == "trash"]
    assert len(all_trash_keys) == 2
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_act", "look": look, "kind": "trash",
        "ticked": all_trash_keys, "filter": "offers",
    }))
    confirm = last(env, "first_look_confirm")
    assert confirm["kind"] == "trash"
    assert confirm["total"] == 14
    assert confirm["ticked_rows"] == 2
    assert confirm["scope"] == "all ticked rows"

    run(env, lambda: env.j.first_look_hud({"type": "first_look_confirm_yes", "token": confirm["token"]}))
    assert last(env, "google_result")["message"] == "Moved 14 mails to Trash."
    assert len(posted) == 14

    # label:<Gmail id> tag action still works untouched
    tag_keys = [r["key"] for g in env.j.first_look["screen"]["groups"] for r in g["rows"]
                if (r["action"] or "").startswith("tag:")]
    assert tag_keys == ["tag:clients@example.com"]
    # Add an untagged mail in fake Gmail for tag action to apply Label_1
    extra_id = "0123456789abcdef"
    env.j.first_look["screen"]["groups"][0]["rows"][0]["ids"].append(extra_id)
    gmail.add(extra_id, labels=["INBOX"], sender="Clients <clients@example.com>")
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_act", "look": look, "kind": "tag", "ticked": tag_keys,
    }))
    tag_confirm = last(env, "first_look_confirm")
    assert tag_confirm["kind"] == "tag" and tag_confirm["total"] == 1 and tag_confirm["scope"] == "all ticked rows"
    run(env, lambda: env.j.first_look_hud({"type": "first_look_confirm_yes", "token": tag_confirm["token"]}))
    assert last(env, "google_result")["message"] == "Tagged 1 mail."
    assert any(url.endswith(f"/messages/{extra_id}/modify") for url, _ in posted)


# ---------------------------------------------------------------------------
# 7. HUD static checks (index.html & next.html)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("page", ["index.html", "next.html"])
def test_hud_has_content_filter_column_chips_and_no_dropdown(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert 'id="first-look-kind-filter"' not in text
    assert "first-look-filter-bar" not in text
    assert '<th id="first-look-content-th">Content / Filter</th>' in text
    assert "<th>What you did</th><th>To do</th><th>Not to do</th>" in text
    assert "td.colSpan = 7;" in text
    assert "function firstLookContentCell(" in text
    assert "function drawFirstLookContentHeader(" in text
    assert "td.className = 'col-content';" in text
    assert "kind-filter-chip" in text
    assert "tag-chip kind-filter-chip" in text
    assert "btn.setAttribute('aria-pressed'" in text
    assert "kind-filter-clear" in text
    assert "firstLookFilter = active ? 'all' : kind;" in text


@pytest.mark.parametrize("page", ["index.html", "next.html"])
def test_hud_draw_first_look_renders_loading_row_when_empty(page):
    text = (HUD / page).read_text(encoding="utf-8")
    start = text.index("function drawFirstLook()")
    body = text[start:text.index("function drawFirstLookButtons()", start)]
    assert "if (!firstLook)" in body
    assert "first-look-loading" in body
    assert "loadingTd.colSpan = 7;" in body
    assert "Reading your last 30 days of mail..." in body
    render_start = text.index("function renderFirstLook(m)")
    render_body = text[render_start:text.index("if (m.state === 'ready')", render_start)]
    assert "if (!firstLook) {" in render_body


@pytest.mark.parametrize("page", ["index.html", "next.html"])
def test_hud_filtering_hides_rows_without_clearing_ticks_and_handles_protections(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert "function firstLookContentSummary(" in text
    assert "function firstLookMatchesFilter(" in text
    assert "function firstLookProtectionsReply(" in text
    assert "case 'first_look_protections':" in text
    assert "rowTr.hidden = !matches;" in text
    # Bulk action counts and act always scan all firstLookRows(), never filtering out hidden DOM rows
    assert "firstLookRows().filter(r => firstLookTicked.has(r.key) && firstLookKind(r) === kind)" in text
    # Confirm line states scope (all ticked rows)
    assert "all ticked rows" in text
    assert "firstLookConfirmAsk" in text
    # Wrap-safe / scroll styling for Content / Filter cell
    assert re.search(r"#first-look-table td\.col-content\s*\{[^}]*white-space:\s*normal", text)
