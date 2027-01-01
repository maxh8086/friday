"""
Reinforcement Learning / Adaptive Feedback Loop tests (Section E + Ontology / KG / sqlite-vec integration):
1. kb_store kind_score CRUD, validation, write_sync reward deltas (including n < 3 senders and actor='you'/'user')
2. mail_rules.kept() 'learned keep' policy gate and overridden=True bypass
3. mail_tag_suggest.suggest_protections() feedback_examples prompt formatting, is_secret filter, protective-only invariant
4. server.py wiring (_first_look_protect recent+semantic examples, first_look_save & first_look_tags rewards)
5. Ontology (type_def), Knowledge Graph (thing, link polarity flip), and sqlite-vec (search_vec / semantic_kind_examples)

Made-up example.com / example.org data only; no network, no real data folder, no real model.
"""

import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

import kb_embed
import kb_store
import mail
import mail_rules as mr
import mail_tag_suggest as mts
from test_first_look_server import canned, held_look, last, sent, ticked_keys, url_safe
from test_listening import env, run  # noqa: F401
from test_mail_first_look import gmail, mk, many  # noqa: F401
from test_mail_rules import Mailbox, row as rule_row, rule as mk_rule, NOW, DAY

HUD = Path(__file__).resolve().parents[1] / "hud"


def _sync_mail(mid, address="deals@example.com", name="Deals", subject="Summer sale",
               category="promotions", **extra):
    item = {
        "msg_id": mid,
        "thread_id": "t-" + mid,
        "address": address,
        "name": name,
        "category": category,
        "subject": subject,
        "received_at": 1_750_000_000.0,
        "unread": 0,
        "inbox": 1,
        "trash": 0,
    }
    item.update(extra)
    return item


def _seed_sender(address, name="Sender", mid="seed-1", subject="Summer sale", category="promotions"):
    kb_store.write_sync(mails=[_sync_mail(mid, address=address, name=name, subject=subject, category=category)])
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        return conn.execute("SELECT id FROM mail_sender WHERE lower(address) = lower(?)", (address,)).fetchone()[0]


# ---------------------------------------------------------------------------
# 1. kb_store: kind_score CRUD, validation, write_sync rewards
# ---------------------------------------------------------------------------
def test_kind_score_crud_and_validation():
    sid1 = _seed_sender("deals@example.com", mid="m1")
    sid2 = _seed_sender("news@example.com", mid="m2")

    # Invalid / falsy inputs are ignored cleanly
    assert kb_store.record_kind_feedback(None, "offer", 1.0) is False
    assert kb_store.record_kind_feedback(0, "offer", 1.0) is False
    assert kb_store.record_kind_feedback(False, "offer", 1.0) is False
    assert kb_store.record_kind_feedback(sid1, "", 1.0) is False
    assert kb_store.record_kind_feedback(sid1, "bogus-kind", 1.0) is False
    assert kb_store.record_kind_feedback_by_address("missing@example.com", "offer", 1.0) is False
    assert kb_store.kind_scores() == {}

    assert kb_store.record_kind_feedback(sid1, "offer", 1.0, now=100.0) is True
    assert kb_store.record_kind_feedback(sid1, "offer", 2.0, now=200.0) is True
    assert kb_store.record_kind_feedback_by_address("NEWS@example.com", "other", -2.0, now=300.0) is True

    scores = kb_store.kind_scores()
    assert scores == {(sid1, "offer"): 3.0, (sid2, "other"): -2.0}
    assert kb_store.kind_scores([sid2]) == {(sid2, "other"): -2.0}
    assert kb_store.kind_scores([]) == {}

    assert kb_store.is_kind_protected(sid1, "offer") is False
    assert kb_store.is_kind_protected(sid2, "other") is True
    assert kb_store.is_kind_protected(sid2, "offer") is False
    assert kb_store.is_kind_protected(None, "other") is False

    recent = kb_store.recent_kind_examples(limit=6)
    assert recent == [
        {"address": "news@example.com", "kind": "other", "score": -2.0},
        {"address": "deals@example.com", "kind": "offer", "score": 3.0},
    ]
    assert kb_store.recent_kind_examples(limit=1) == [
        {"address": "news@example.com", "kind": "other", "score": -2.0},
    ]

    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        updates = conn.execute(
            "SELECT updates, last_at FROM kind_score WHERE sender_id = ? AND kind = 'offer'",
            (sid1,),
        ).fetchone()
    assert updates == (2, 200.0)


@pytest.mark.parametrize("actor", ["you", "user"])
def test_write_sync_records_rewards_including_small_senders_and_null_kind_fallback(actor):
    # Sender with n=1 (< 3) mail still gets RL feedback in write_sync
    kb_store.write_sync(
        mails=[
            _sync_mail("m-offer", address="shop@example.com", subject="Weekend sale 20% off", category="promotions"),
            _sync_mail("m-other", address="friend@example.com", subject="Lunch tomorrow", category="primary"),
        ],
        actions=[
            {"msg_id": "m-offer", "action": "trash", "actor": actor, "at": 100.0},
            {"msg_id": "m-other", "action": "archive", "actor": actor, "at": 110.0},
            {"msg_id": "m-offer", "action": "trash", "actor": "friday", "at": 120.0},  # friday ignored
        ],
    )
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        shop_id = conn.execute("SELECT id FROM mail_sender WHERE address = 'shop@example.com'").fetchone()[0]
        friend_id = conn.execute("SELECT id FROM mail_sender WHERE address = 'friend@example.com'").fetchone()[0]
        # Force NULL kind on m-other and unknown kind on a new message to test fallback to 'other'
        conn.execute("UPDATE mail_item SET kind = NULL WHERE msg_id = 'm-other'")
        conn.commit()

    assert kb_store.kind_scores([shop_id, friend_id]) == {
        (shop_id, "offer"): 1.0,
        (friend_id, "other"): 1.0,
    }

    # Restoring a mail gives -3.0; NULL kind falls back to 'other'
    kb_store.write_sync(
        actions=[
            {"msg_id": "m-offer", "action": "restore", "actor": actor, "at": 200.0},
            {"msg_id": "m-other", "action": "restore", "actor": actor, "at": 210.0},
        ],
    )
    assert kb_store.kind_scores([shop_id, friend_id]) == {
        (shop_id, "offer"): -2.0,
        (friend_id, "other"): -2.0,
    }
    assert kb_store.is_kind_protected(shop_id, "offer") is True
    assert kb_store.is_kind_protected(friend_id, "other") is True


# ---------------------------------------------------------------------------
# 2. mail_rules.kept(): learned keep gate & overridden=True bypass
# ---------------------------------------------------------------------------
def test_mail_rules_kept_respects_negative_kind_score_and_override():
    sid = _seed_sender("deals@acme.example", mid="seed-acme")
    promo = rule_row(address="deals@acme.example", subject="Summer sale", category="promotions")
    promo["sender_id"] = sid

    assert mr.kept(promo, {"promotions"}, set()) == ""

    kb_store.record_kind_feedback(sid, "offer", -3.0, now=100.0)
    assert mr.kept(promo, {"promotions"}, set()) == "learned keep"
    assert mr.kept(promo, {"promotions"}, set(), overridden=True) == ""

    # Passing learned_protected explicitly also works (dict or set)
    no_sid_promo = rule_row(address="other@acme.example", subject="Summer sale", category="promotions")
    assert mr.kept(no_sid_promo, {"promotions"}, set(), learned_protected={(None, "offer"): -1.0}) == "learned keep"
    assert mr.kept(no_sid_promo, {"promotions"}, set(), learned_protected={"offer"}) == "learned keep"
    assert mr.kept(no_sid_promo, {"promotions"}, set(), learned_protected={"offer": 2.0}) == ""


def test_mail_rules_candidates_skips_learned_protected_mails(monkeypatch):
    box = Mailbox(monkeypatch)
    sid = _seed_sender("deals@acme.example", mid="seed-cand")
    box.add("m1", "deals@acme.example", received=NOW + DAY, category="promotions", subject="Summer sale")
    r = mk_rule(address="deals@acme.example", sender_id=sid)

    assert [m["id"] for m in mr.candidates(r, set())] == ["m1"]
    kb_store.record_kind_feedback(sid, "offer", -2.0, now=NOW)
    assert mr.candidates(r, set()) == []


# ---------------------------------------------------------------------------
# 3. mail_tag_suggest.suggest_protections(): feedback examples + is_secret + invariant
# ---------------------------------------------------------------------------
def test_suggest_protections_includes_non_secret_feedback_examples_and_preserves_invariant():
    seen = []
    rows = [
        mk("m1", address="news@example.com", subject="Monthly update"),
        mk("m2", address="deals@example.com", subject="Special newsletter"),
    ]
    examples = [
        {"address": "news@example.com", "kind": "other", "score": -2.0},
        {"address": "deals@example.com", "kind": "offer", "score": 3.0},
        {"address": "otp@example.com", "kind": "account", "score": -3.0},
        {"address": "user@password-reset.example", "kind": "other", "score": -2.0},
    ]

    def call(body):
        seen.append(body)
        return json.dumps({"s": [{"kind": "offer"}, {"kind": "payment"}]})

    out = mts.suggest_protections(rows, call=call, feedback_examples=examples)
    assert out == {"m2": "payment"}  # 'offer' rejected by protective-only invariant
    assert len(seen) == 1
    user_prompt = seen[0]["messages"][1]["content"]
    assert "Learned user policy (recent):" in user_prompt
    assert "keep other from news@example.com" in user_prompt
    assert "usually trashes/archives offer from deals@example.com" in user_prompt
    assert "otp@example.com" not in user_prompt
    assert "password-reset.example" not in user_prompt


# ---------------------------------------------------------------------------
# 4. server.py wiring: _first_look_protect, first_look_save, first_look_tags
# ---------------------------------------------------------------------------
def test_server_first_look_protect_passes_recent_and_semantic_examples(env, monkeypatch, real_sqlite_vec):
    sid = _seed_sender("policy@example.com", mid="seed-srv")
    kb_store.record_kind_feedback(sid, "other", -2.0, now=500.0)
    kb_store.sync_kind_policy_fact("sem@example.com", "reminder", -3.0, vector=[1.0, 0.0, 0.0], now=600.0)

    monkeypatch.setattr(kb_embed, "embed", lambda texts, kind="query", timeout=0.4: [[1.0, 0.0, 0.0]])

    seen_examples = []

    def fake_suggest_protections(candidates, call=None, replied=None, should_stop=None, feedback_examples=None):
        seen_examples.append(list(feedback_examples or []))
        return {}

    monkeypatch.setattr(mts, "suggest_protections", fake_suggest_protections)
    rows = url_safe(many("plain@example.com", 4, span=5.0, state="archived", category="main",
                         subject="Weekly check-in"))
    canned(monkeypatch, rows)
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))

    assert len(seen_examples) == 1
    by_pair = {(ex["address"], ex["kind"]): ex["score"] for ex in seen_examples[0]}
    assert by_pair[("policy@example.com", "other")] == -2.0
    assert by_pair[("sem@example.com", "reminder")] == -3.0


def test_server_first_look_save_and_tags_record_feedback(env, monkeypatch):
    deals_id = _seed_sender("deals@example.com", mid="seed-d")
    news_id = _seed_sender("news@example.com", mid="seed-n")
    clients_id = _seed_sender("clients@example.com", mid="seed-c")

    deals = url_safe(many("deals@example.com", 12, span=10.0, state="trash", category="promotions"))
    news = url_safe(many("news@example.com", 4, span=2.0, state="trash"))
    clients = url_safe(many("clients@example.com", 10, span=10.0, state="inbox", tags=("Label_1",)))
    look = held_look(env, monkeypatch, rows=deals + news + clients, tags={"Label_1": "Clients"})

    # Accept 'do archive' on news (+2.0 offer) and block 'not trash' on deals (-2.0 other) via first_look_tags
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_tags", "look": look, "address": "news@example.com", "tags": [["do", "archive", "on"]],
    }))
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_tags", "look": look, "address": "deals@example.com", "tags": [["not", "trash", "on"]],
    }))

    assert kb_store.kind_scores([news_id, deals_id]) == {
        (news_id, "offer"): 2.0,
        (deals_id, "other"): -2.0,
    }

    # Add a note tag to news (existing 'do archive' must not double-score)
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_tags",
        "look": look,
        "address": "news@example.com",
        "tags": [["do", "archive", "on"], ["do", "note:Promo mail", "on"]],
    }))
    assert kb_store.kind_scores([news_id])[(news_id, "offer")] == 2.0

    # Save choices on a fresh look: deals confirmed (+2.0 offer), news refused (-2.0 other), clients tag ignored
    look2 = held_look(env, monkeypatch, rows=deals + news + clients, tags={"Label_1": "Clients"})
    ticked = [r["key"] for g in env.j.first_look["screen"]["groups"] for r in g["rows"]
              if r["address"] in ("deals@example.com", "clients@example.com")]
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_save", "look": look2, "ticked": ticked,
    }))
    # Simulate unticked-start vs confirmed: deals started ticked & stayed ticked (+2.0 offer);
    # ensure refusing a start-ticked row records -2.0 other
    assert kb_store.kind_scores([deals_id, clients_id]) == {
        (deals_id, "offer"): 2.0,
        (deals_id, "other"): -2.0,
    }

    # Explicitly refuse deals on a new look
    look3 = held_look(env, monkeypatch, rows=deals, tags={})
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_save", "look": look3, "ticked": [],
    }))
    assert kb_store.kind_scores([deals_id])[(deals_id, "other")] == -4.0


def test_server_first_look_tags_reject_do_trash_records_negative_feedback(env, monkeypatch):
    deals_id = _seed_sender("deals@example.com", mid="seed-rej")
    deals = url_safe(many("deals@example.com", 12, span=10.0, state="trash", category="promotions"))
    look = held_look(env, monkeypatch, rows=deals, tags={})
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_tags", "look": look, "address": "deals@example.com", "tags": [["do", "trash", "refused"]],
    }))
    assert kb_store.kind_scores([deals_id]) == {(deals_id, "other"): -2.0}


# ---------------------------------------------------------------------------
# 5. Ontology (type_def), Knowledge Graph (thing, link), and sqlite-vec (search_vec)
# ---------------------------------------------------------------------------
def test_ontology_type_def_entries_are_seeded_and_confirmed():
    kb_store.ensure_mail_feedback_ontology(now=100.0)
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        rows = conn.execute(
            "SELECT name, kind, from_types, to_types, status FROM type_def ORDER BY name"
        ).fetchall()
    assert rows == [
        ("keeps_mail_kind", "link", "mail_sender", "mail_kind", "confirmed"),
        ("mail_kind", "type", "", "", "confirmed"),
        ("mail_sender", "type", "", "", "confirmed"),
        ("moves_mail_kind", "link", "mail_sender", "mail_kind", "confirmed"),
    ]
    grown = kb_store.grown()
    assert set(grown["types"]) >= {"mail_sender", "mail_kind"}
    assert grown["links"]["keeps_mail_kind"] == (("mail_sender",), ("mail_kind",))
    assert grown["links"]["moves_mail_kind"] == (("mail_sender",), ("mail_kind",))


def test_sync_kind_policy_fact_kg_polarity_flip_and_sqlite_vec(real_sqlite_vec):
    # Unrelated normal fact to ensure semantic_kind_examples filters to source_kind == 'mail_feedback'
    unrelated = kb_store.remember(
        {"subject": {"name": "Alice", "type": "Person", "other_names": []},
         "link": "likes",
         "object": {"name": "Tea", "type": "Topic", "other_names": []}},
        "Alice likes tea.",
        now=50.0,
    )
    kb_store.save_vectors([(unrelated.id, [1.0, 0.0, 0.0], False)])

    # Negative score -> keeps_mail_kind
    lid1 = kb_store.sync_kind_policy_fact("deals@example.com", "offer", -3.0, vector=[1.0, 0.0, 0.0], now=100.0)
    assert lid1 is not None
    fact1 = kb_store.get(lid1)
    assert fact1.rel == "keeps_mail_kind"
    assert fact1.subject == "deals@example.com"
    assert fact1.object == "offer"
    assert fact1.source_kind == "mail_feedback"
    assert fact1.note == "deals@example.com offer policy (score=-3.0)"

    # Same polarity update -> updates note in place without duplicating current link
    lid1_again = kb_store.sync_kind_policy_fact("deals@example.com", "offer", -5.0, vector=[1.0, 0.0, 0.0], now=150.0)
    assert lid1_again == lid1
    assert kb_store.get(lid1).note == "deals@example.com offer policy (score=-5.0)"

    # Semantic search returns only mail_feedback facts
    sem = kb_store.semantic_kind_examples([1.0, 0.0, 0.0], limit=6, min_similarity=0.35)
    assert sem == [{"address": "deals@example.com", "kind": "offer", "score": -5.0}]

    # Polarity flip to positive -> supersedes keeps_mail_kind and creates moves_mail_kind
    lid2 = kb_store.sync_kind_policy_fact("deals@example.com", "offer", 2.0, vector=[0.0, 1.0, 0.0], now=200.0)
    assert lid2 is not None and lid2 != lid1
    assert kb_store.get(lid1) is None  # ended_at set
    fact2 = kb_store.get(lid2)
    assert fact2.rel == "moves_mail_kind"
    assert fact2.note == "deals@example.com offer policy (score=+2.0)"

    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        things = conn.execute(
            "SELECT type, name FROM thing WHERE type IN ('mail_sender', 'mail_kind') ORDER BY type, name"
        ).fetchall()
        ended_row = conn.execute("SELECT ended_at FROM link WHERE id = ?", (lid1,)).fetchone()
        vec_ids = {r[0] for r in conn.execute("SELECT link_id FROM search_vec").fetchall()}
    assert things == [("mail_kind", "offer"), ("mail_sender", "deals@example.com")]
    assert ended_row == (200.0,)
    assert lid1 not in vec_ids and lid2 in vec_ids

    assert kb_store.semantic_kind_examples([0.0, 1.0, 0.0], limit=6) == [
        {"address": "deals@example.com", "kind": "offer", "score": 2.0},
    ]
    assert kb_store.semantic_kind_examples(None) == []


def test_semantic_kind_examples_returns_empty_when_sqlite_vec_unavailable(monkeypatch):
    monkeypatch.setattr(kb_store, "search_meaning", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no vec")))
    assert kb_store.semantic_kind_examples([1.0, 0.0]) == []


# ---------------------------------------------------------------------------
# 6. Default Friday tags, ftag:<key> First Look + RL feedback, and human consent
# ---------------------------------------------------------------------------
def test_ensure_default_friday_tags_seeds_without_overwriting_renames_or_deletes():
    assert kb_store.list_friday_tags() == []  # untouched before ensure_default_friday_tags

    kb_store.upsert_friday_tag("insurance", "My Insurance", now=100.0)
    kb_store.ensure_default_friday_tags(now=200.0)

    by_key = {t["key"]: t["name"] for t in kb_store.list_friday_tags()}
    assert set(by_key) == set(kb_store.DEFAULT_FRIDAY_TAGS)
    assert by_key["insurance"] == "My Insurance"  # rename preserved
    assert by_key["finance"] == "Finance & Receipts"

    # Deleting a default tag is respected across subsequent ensure_default_friday_tags() calls
    assert kb_store.delete_friday_tag("shopping") is True
    kb_store.ensure_default_friday_tags(now=300.0)
    assert "shopping" not in {t["key"] for t in kb_store.list_friday_tags()}


def test_first_look_message_includes_friday_tags_and_hold_tags_records_ftag_feedback(
        env, monkeypatch, real_sqlite_vec):
    deals_id = _seed_sender("deals@example.com", mid="seed-ftag-d")
    deals = url_safe(many("deals@example.com", 12, span=10.0, state="trash", category="promotions"))
    look = held_look(env, monkeypatch, rows=deals, tags={"Label_1": "Clients"})

    msg = env.j.first_look_message()
    assert msg["labels"] == [{"id": "Label_1", "name": "Clients"}]
    ftag_keys = {t["key"] for t in msg["friday_tags"]}
    assert set(kb_store.DEFAULT_FRIDAY_TAGS) <= ftag_keys

    # Accept ftag:insurance (+2.0) and block ftag:shopping (-2.0); label:Label_1 stays untouched
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_tags",
        "look": look,
        "address": "deals@example.com",
        "tags": [["do", "ftag:insurance", "on"], ["not", "ftag:shopping", "on"], ["do", "label:Label_1", "on"]],
    }))
    reply = last(env, "first_look_tags")
    assert ["do", "ftag:insurance", "on"] in reply["tags"]
    assert ["not", "ftag:shopping", "on"] in reply["tags"]
    assert ["do", "label:Label_1", "on"] in reply["tags"]

    # Refuse ftag:travel (-2.0)
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_tags",
        "look": look,
        "address": "deals@example.com",
        "tags": [["do", "ftag:insurance", "on"], ["not", "ftag:shopping", "on"],
                 ["do", "label:Label_1", "on"], ["do", "ftag:travel", "refused"]],
    }))

    assert kb_store.kind_scores([deals_id]) == {
        (deals_id, "ftag:insurance"): 2.0,
        (deals_id, "ftag:shopping"): -2.0,
        (deals_id, "ftag:travel"): -2.0,
    }
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        rels = dict(conn.execute(
            "SELECT o.name, l.rel FROM link l JOIN thing o ON o.id = l.dst "
            "WHERE l.source_kind = 'mail_feedback' AND l.ended_at IS NULL"
        ).fetchall())
    assert rels["ftag:insurance"] == "moves_mail_kind"
    assert rels["ftag:shopping"] == "keeps_mail_kind"
    assert rels["ftag:travel"] == "keeps_mail_kind"


def test_positive_rl_score_never_auto_moves_or_creates_rules_without_consent(monkeypatch):
    box = Mailbox(monkeypatch)
    sid = _seed_sender("deals@acme.example", mid="seed-consent")
    box.add("m1", "deals@acme.example", received=NOW + DAY, category="promotions", subject="Summer sale")

    # Even with a high positive RL score, no habit/mail_rule_cat is created and mr.run moves nothing
    kb_store.record_kind_feedback(sid, "offer", 10.0, now=NOW)
    kb_store.sync_kind_policy_fact("deals@acme.example", "offer", 10.0, now=NOW)
    assert kb_store.rules(NOW) == []
    res = mr.run(NOW + 10 * DAY, True)
    assert res["moved"] == 0
    assert box.posts() == []


def test_rl_findings_surface_as_pending_consent_suggestions_until_accepted(env, monkeypatch):
    sid = _seed_sender("deals@example.com", mid="seed-rl-ui")
    kb_store.record_kind_feedback(sid, "ftag:insurance", 2.0, now=100.0)
    kb_store.record_kind_feedback(sid, "other", -2.0, now=110.0)

    deals = url_safe(many("deals@example.com", 4, span=2.0, state="inbox", category="main", subject="Weekly digest"))
    held_look(env, monkeypatch, rows=deals, tags={})

    # Nothing persisted to sender_tags before human Accept + Save
    assert kb_store.sender_tags() == {}
    prot_msg = last(env, "first_look_protections")
    assert prot_msg["consent_required"] is True
    upd = prot_msg["protections"]["deals@example.com"]
    assert upd["consent_required"] is True
    assert ["do", "ftag:insurance"] in upd["suggested_tags"]
    assert ["not", "trash"] in upd["suggested_tags"]
    assert ["do", "ftag:insurance"] in env.j.first_look["suggestions"]["deals@example.com"]
    assert ["not", "trash"] in env.j.first_look["suggestions"]["deals@example.com"]
    assert env.j.first_look["screen"]["groups"][0]["rows"][0]["ticked"] is False

    # User explicitly accepts ftag:insurance and rejects not:trash
    look = env.j.first_look["id"]
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_tags",
        "look": look,
        "address": "deals@example.com",
        "tags": [["do", "ftag:insurance", "on"], ["not", "trash", "refused"]],
    }))
    # Still draft until Save
    assert kb_store.sender_tags() == {}
    run(env, lambda: env.j.first_look_hud({
        "type": "first_look_save", "look": look, "ticked": ticked_keys(env),
    }))
    assert ("do", "ftag:insurance", "on") in kb_store.sender_tags()["deals@example.com"]
    assert ("not", "trash", "refused") in kb_store.sender_tags()["deals@example.com"]


@pytest.mark.parametrize("page", ["index.html", "next.html"])
def test_hud_renders_ftag_options_and_consent_suggestions(page):
    text = (HUD / page).read_text(encoding="utf-8")
    assert "if (tag.startsWith('ftag:')) {" in text
    assert "firstLook.friday_tags || []" in text
    assert "`Tag: ${found ? found.name : key}`" in text
    assert "options.push([`ftag:${t.key}`, `Tag: ${t.name}`])" in text
    assert "options.push([`label:${l.id}`, `Label: ${l.name}`])" in text
    assert "Array.isArray(p.suggested_tags)" in text
    assert "Array.isArray(p.applied_tags)" in text


# ---------------------------------------------------------------------------
# 7. Consent graduation (accepts >= 3), suppression (rejects >= 3), & reset
# ---------------------------------------------------------------------------
def test_kind_score_alter_table_migration_adds_accepts_and_rejects():
    kb_store.PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        with conn:
            for stmt in kb_store.SCHEMA:
                if "CREATE TABLE IF NOT EXISTS kind_score " in stmt:
                    conn.execute(
                        "CREATE TABLE kind_score (sender_id INTEGER NOT NULL, kind TEXT NOT NULL, "
                        "score REAL NOT NULL DEFAULT 0, updates INTEGER NOT NULL DEFAULT 0, "
                        "last_at REAL NOT NULL, PRIMARY KEY (sender_id, kind))"
                    )
                else:
                    conn.execute(stmt)
            conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', '1')")
            conn.execute("INSERT INTO mail_sender (id, address, name, thing_id) VALUES (1, 'a@example.com', 'A', NULL)")
            conn.execute("INSERT INTO kind_score (sender_id, kind, score, updates, last_at) "
                         "VALUES (1, 'other', -2.0, 1, 100.0)")
    assert kb_store.kind_consent_state(1, "other") == "ask"
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(kind_score)")}
    assert {"accepts", "rejects"} <= cols


def test_consent_keeps_human_prompt_for_tags_and_moves_but_graduates_safe_keep(env, monkeypatch):
    sid = _seed_sender("deals@example.com", mid="seed-grad")
    deals = url_safe(many("deals@example.com", 4, span=2.0, state="inbox", category="main", subject="Weekly digest"))

    # Positive ftag:insurance keeps requiring human consent even after 3+ accepts
    for step in range(4):
        assert kb_store.record_kind_feedback(sid, "ftag:insurance", 2.0, now=100.0 + step, accepted=True) is True
        assert kb_store.kind_consent_state(sid, "ftag:insurance") == "ask"

    # Safe protective keep ('other', score < 0) asks for < 3 accepts, then graduates at 3 accepts
    for step in (1, 2):
        assert kb_store.record_kind_feedback(sid, "other", -2.0, now=150.0 + step, accepted=True) is True
        assert kb_store.kind_consent_state(sid, "other") == "ask"
        held_look(env, monkeypatch, rows=deals, tags={})
        prot = last(env, "first_look_protections")
        assert prot["consent_required"] is True
        assert ["not", "trash"] in prot["protections"]["deals@example.com"]["suggested_tags"]
        assert ["do", "ftag:insurance"] in prot["protections"]["deals@example.com"]["suggested_tags"]
        assert kb_store.sender_tags() == {}

    # 3rd accept on safe protective keep ('other') graduates not:trash, while ftag:insurance still asks
    assert kb_store.CONSENT_THRESHOLD == 3
    assert kb_store.record_kind_feedback(sid, "other", -2.0, now=200.0, accepted=True) is True
    assert kb_store.kind_consent_state(sid, "other") == "graduated"

    held_look(env, monkeypatch, rows=deals, tags={})
    prot = last(env, "first_look_protections")
    upd = prot["protections"]["deals@example.com"]
    assert upd["applied_tags"] == [["not", "trash", "on"]]
    assert upd["suggested_tags"] == [["do", "ftag:insurance"]]
    assert upd["consent_required"] is True
    assert env.j.first_look["suggestions"]["deals@example.com"] == [["do", "ftag:insurance"]]
    assert ("not", "trash", "on") in kb_store.sender_tags()["deals@example.com"]
    assert ("do", "ftag:insurance", "on") not in kb_store.sender_tags()["deals@example.com"]


def test_consent_suppresses_after_three_rejects_and_never_repeats_finding(env, monkeypatch):
    sid = _seed_sender("deals@example.com", mid="seed-sup")
    deals = url_safe(many("deals@example.com", 4, span=2.0, state="inbox", category="main", subject="Weekly digest"))

    # Seed negative 'other' feedback and reject it 3 times via first_look_tags
    kb_store.record_kind_feedback(sid, "other", -2.0, now=50.0)
    for i in range(3):
        look = held_look(env, monkeypatch, rows=deals, tags={})
        assert ["not", "trash"] in env.j.first_look["suggestions"]["deals@example.com"]
        run(env, lambda look=look, i=i: env.j.first_look_hud({
            "type": "first_look_tags",
            "look": look,
            "address": "deals@example.com",
            "tags": [["not", "trash", "refused"]],
        }))
        assert kb_store.kind_consent_state(sid, "other") == ("suppressed" if i == 2 else "ask")
        # Clear sender_tags between looks to verify RL suppression itself prevents re-suggesting
        kb_store.set_sender_tags("deals@example.com", "Deals", [])

    # 4th look: 'other' is suppressed, so RL finding is never surfaced again
    held_look(env, monkeypatch, rows=deals, tags={})
    prot = last(env, "first_look_protections")
    assert prot["protections"] == {}
    assert "deals@example.com" not in env.j.first_look["suggestions"]


def test_restore_or_reject_resets_accepts_to_zero():
    sid = _seed_sender("shop@example.com", mid="m-res", subject="Weekend sale 20% off", category="promotions")
    for i in range(3):
        kb_store.record_kind_feedback(sid, "offer", 2.0, now=100.0 + i, accepted=True)
    # Positive 'offer' stays in 'ask' (never auto-graduates moves)
    assert kb_store.kind_consent_state(sid, "offer") == "ask"

    # A restore in write_sync immediately resets accepts = 0 and increments rejects
    kb_store.write_sync(actions=[{"msg_id": "m-res", "action": "restore", "actor": "you", "at": 200.0}])
    assert kb_store.kind_consent_state(sid, "offer") == "ask"
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        row = conn.execute(
            "SELECT accepts, rejects FROM kind_score WHERE sender_id = ? AND kind = 'offer'", (sid,)
        ).fetchone()
    assert row == (0, 1)

    # Explicit reject also resets accepts = 0 on safe keep ('other') and suppresses after 3 rejects
    for i in range(3):
        kb_store.record_kind_feedback(sid, "other", -2.0, now=300.0 + i, accepted=True)
    assert kb_store.kind_consent_state(sid, "other") == "graduated"
    kb_store.record_kind_feedback(sid, "other", 0.0, now=310.0, accepted=False)
    assert kb_store.kind_consent_state(sid, "other") == "ask"
    with closing(sqlite3.connect(kb_store.PATH)) as conn:
        row2 = conn.execute(
            "SELECT accepts, rejects FROM kind_score WHERE sender_id = ? AND kind = 'other'", (sid,)
        ).fetchone()
    assert row2 == (0, 1)

    # 2 more rejects -> suppressed
    kb_store.record_kind_feedback(sid, "other", 0.0, now=311.0, accepted=False)
    kb_store.record_kind_feedback(sid, "other", 0.0, now=312.0, accepted=False)
    assert kb_store.kind_consent_state(sid, "other") == "suppressed"


