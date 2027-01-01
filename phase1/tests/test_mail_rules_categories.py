"""Mail cleanup rules per category (spec A): promotions and social mail are separate rules, with their own action,
their own restore, Stop, resume and question; an "any" first-look choice skips a category that has its own row; the
mail_moved table gains a category and is upgraded in place. The database is in a temporary folder (conftest). Made-up
mail only: Google and the mail actions are fakes."""

import google_auth
import kb_store
import mail
import mail_rules
from test_mail_rules_store import _load, _batch, _sender_id, NOW, DAY, ACME

ALT = "news@acme.example"


def _both(address=ACME):
    """Ten promotions and ten social mails from one sender, all trashed by you over seven days."""
    promo, promo_actions = _batch(address=address, category="promotions", count=10, span_days=7, handled=10)
    social, social_actions = _batch(address=address, category="social", count=10, span_days=7, handled=10,
                                    start=NOW - 30 * DAY)
    _load(promo + social, promo_actions + social_actions)
    return _sender_id(address)


def _row(mid, category, subject="Summer sale"):
    return {"id": mid, "thread": "t-" + mid, "sender": "Acme Deals", "address": ACME, "subject": subject,
            "unread": False, "inbox": True, "starred": False, "important": False, "category": category,
            "linkedin": False, "labels": ["INBOX"], "received": NOW}


def _habit(sid, category, action):
    with kb_store._db() as conn:
        row = conn.execute("SELECT status FROM habit WHERE sender_id = ? AND category = ? AND action = ?",
                           (sid, category, action)).fetchone()
    return row[0] if row else None


def _pairs(rules):
    return sorted((r["category"], r["action"]) for r in rules)


# ---------------------------------------------------------------------------
# One rule per category
# ---------------------------------------------------------------------------
def test_a_promotions_rule_leaves_social_mail_alone():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    rules = kb_store.rules(NOW)
    assert _pairs(rules) == [("promotions", "trash")]
    assert rules[0]["categories"] == {"promotions"}
    assert mail_rules.kept(_row("s1", "social"), {"promotions"}, set()) == "another category"
    assert mail_rules.kept(_row("p1", "promotions"), {"promotions"}, set()) == ""
    assert mail_rules.kept(_row("m1", "main"), {"promotions"}, set()) == "not promotions or social mail"


def test_each_category_keeps_its_own_action():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.set_habit(sid, "social", "archive", "confirmed")
    assert _pairs(kb_store.rules(NOW)) == [("promotions", "trash"), ("social", "archive")]


def test_archive_wins_over_trash_only_within_the_same_category():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.set_habit(sid, "promotions", "archive", "confirmed")
    kb_store.set_habit(sid, "social", "trash", "confirmed")
    assert _pairs(kb_store.rules(NOW)) == [("promotions", "archive"), ("social", "trash")]


def test_rules_are_kept_in_mail_rule_cat_and_not_in_the_old_table():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.rules(NOW)
    with kb_store._db() as conn:
        rows = conn.execute("SELECT sender_id, category, action FROM mail_rule_cat").fetchall()
        old = conn.execute("SELECT COUNT(*) FROM mail_rule").fetchone()[0]
    assert rows == [(sid, "promotions", "trash")] and old == 0


def test_a_rule_that_stops_is_dropped_from_mail_rule_cat():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.rules(NOW)
    kb_store.refuse_rule(sid, "trash", "promotions")
    assert kb_store.rules(NOW) == []
    with kb_store._db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM mail_rule_cat").fetchone()[0] == 0


# ---------------------------------------------------------------------------
# Restore, Stop, resume: each touches only its category
# ---------------------------------------------------------------------------
def test_a_restore_pauses_only_the_habit_of_its_category():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.set_habit(sid, "social", "trash", "confirmed")
    kb_store.rules(NOW)
    kb_store.add_moved([("m-promo", sid, "trash", "promotions")], NOW)
    kb_store.mark_restored("m-promo", NOW + DAY)
    assert _habit(sid, "promotions", "trash") == "paused"
    assert _habit(sid, "social", "trash") == "confirmed"
    assert [(p["category"], p["action"]) for p in kb_store.paused_rules()] == [("promotions", "trash")]
    assert _pairs(kb_store.rules(NOW + DAY)) == [("social", "trash")]


def test_a_legacy_moved_row_without_a_category_pauses_every_category():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.set_habit(sid, "social", "trash", "confirmed")
    kb_store.rules(NOW)
    with kb_store._db() as conn:
        conn.execute("INSERT INTO mail_moved (msg_id, sender_id, action, at, restored, category) "
                     "VALUES ('legacy', ?, 'trash', ?, NULL, NULL)", (sid, NOW))
    kb_store.mark_restored("legacy", NOW + DAY)
    assert _habit(sid, "promotions", "trash") == "paused" and _habit(sid, "social", "trash") == "paused"


def test_stop_with_a_category_refuses_only_that_category():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.set_habit(sid, "social", "trash", "confirmed")
    kb_store.refuse_rule(sid, "trash", "promotions")
    assert _habit(sid, "promotions", "trash") == "refused" and _habit(sid, "social", "trash") == "confirmed"


def test_stop_without_a_category_refuses_every_category():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.set_habit(sid, "social", "trash", "confirmed")
    kb_store.refuse_rule(sid, "trash")
    assert _habit(sid, "promotions", "trash") == "refused" and _habit(sid, "social", "trash") == "refused"


def test_resume_touches_only_its_category():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "paused")
    kb_store.set_habit(sid, "social", "trash", "paused")
    kb_store.resume_rule(sid, "trash", True, "social")
    assert _habit(sid, "social", "trash") == "confirmed" and _habit(sid, "promotions", "trash") == "paused"
    kb_store.resume_rule(sid, "trash", False, "promotions")
    assert _habit(sid, "promotions", "trash") == "refused"


def test_answer_suggestion_passes_the_category_of_a_paused_rule():
    sid = _both()
    kb_store.set_habit(sid, "social", "trash", "paused")
    kb_store.answer_suggestion({"kind": "paused", "sender_id": sid, "name": "Acme Deals", "action": "trash",
                                "category": "social"}, True)
    assert _habit(sid, "social", "trash") == "confirmed"


# ---------------------------------------------------------------------------
# The first look's "any" choice, and the categories it leaves out
# ---------------------------------------------------------------------------
def _any_trash(address=ACME, action="trash"):
    kb_store.save_choices([{"address": address, "name": "Acme Deals", "action": action, "status": "confirmed",
                            "seen": 10, "matched": 10}])
    return _sender_id(address)


def test_an_any_rule_skips_a_category_with_its_own_refused_row(monkeypatch):
    sid = _both()
    _any_trash()
    kb_store.set_habit(sid, "social", "trash", "refused")
    rules = kb_store.rules(NOW)
    assert [(r["category"], sorted(r["except"])) for r in rules] == [("any", ["social"])]
    rows = {"p1": _row("p1", "promotions"), "s1": _row("s1", "social")}
    monkeypatch.setattr(google_auth, "api", lambda url, params=None, timeout=None: {"messages": []})
    monkeypatch.setattr(mail_rules, "_search_ids", lambda query, limit: list(rows))
    monkeypatch.setattr(mail, "fetch", lambda mid: rows[mid])
    assert [r["id"] for r in mail_rules.candidates(rules[0], set())] == ["p1"]


def test_an_any_rule_loses_a_category_to_a_specific_archive():
    sid = _both()
    _any_trash()
    kb_store.set_habit(sid, "promotions", "archive", "confirmed")
    rules = kb_store.rules(NOW)
    assert sorted((r["category"], r["action"]) for r in rules) == [("any", "trash"), ("promotions", "archive")]
    any_rule = [r for r in rules if r["category"] == "any"][0]
    assert any_rule["except"] == {"promotions"}


def test_a_promotions_rule_does_not_stop_the_social_question():
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    asked = [(h["category"], h["action"]) for h in kb_store.habit_candidates()]
    assert ("social", "trash") in asked


def test_an_any_choice_stops_every_category_question():
    _both()
    _any_trash(action="trash")
    assert [h for h in kb_store.habit_candidates() if h["action"] == "trash"] == []


# ---------------------------------------------------------------------------
# Moves, questions and the key
# ---------------------------------------------------------------------------
def test_a_run_records_the_rule_category_of_each_move(monkeypatch):
    sid = _both()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.rules(NOW)
    kb_store.mark_rules_shown([(sid, "promotions", "trash")], NOW)
    monkeypatch.setattr(mail, "replied_threads", lambda: set())
    monkeypatch.setattr(mail_rules, "candidates", lambda rule, replied: [_row("p1", "promotions")])
    monkeypatch.setattr(mail_rules.mail_actions, "apply",
                        lambda action, batch, batch_id: ([m["id"] for m in batch], []))
    result = mail_rules.run(NOW + 8 * DAY, move=True, stamp=False)
    assert result["moved"] == 1
    assert [(m["msg_id"], m["category"]) for m in kb_store.moved_since(NOW)] == [("p1", "promotions")]
    assert result["preview"][0]["category"] == "promotions"


def test_the_preview_and_asks_carry_the_category():
    sid = _both()
    kb_store.set_habit(sid, "social", "trash", "paused")
    paused = [a for a in mail_rules.asks() if a["item"]["kind"] == "paused"]
    assert [a["key"] for a in paused] == [f"{sid}:trash:social"]
    assert paused[0]["item"]["category"] == "social"
    assert mail_rules.parse_key(f"{sid}:trash:social") == (sid, "trash", "social")
    assert mail_rules.parse_key(f"{sid}:trash:any") == (sid, "trash", "any")
    assert mail_rules.parse_key(f"{sid}:trash") == (sid, "trash", None)    # no category: Stop ignores it


def test_paused_wording_names_the_category_in_english_and_hindi():
    import kb_commands
    item = {"kind": "paused", "sender_id": 1, "name": "Acme Deals", "action": "trash", "category": "promotions"}
    assert kb_commands.question_for(item) == ("You restored promotions mail my rule moved, from Acme Deals. "
                                              "Keep the rule? Say yes or no.")
    item["category"] = "social"
    assert kb_commands.question_for(item) == ("You restored social mail my rule moved, from Acme Deals. "
                                              "Keep the rule? Say yes or no.")
    item["category"] = "any"
    assert kb_commands.question_for(item) == ("You restored a mail my rule moved, from Acme Deals. "
                                              "Keep the rule? Say yes or no.")
    hindi = kb_commands._paused_question(dict(item, category="social"), True)
    assert hindi == "आपने मेरे नियम से हटाया गया Acme Deals का सोशल मेल वापस लिया। नियम रखूँ? हाँ या नहीं कहो।"


# ---------------------------------------------------------------------------
# The table: mail_moved gets its category in place
# ---------------------------------------------------------------------------
def test_an_old_mail_moved_table_gets_the_category_column_in_place():
    with kb_store._db() as conn:
        conn.execute("DROP TABLE mail_moved")
        conn.execute("CREATE TABLE mail_moved (msg_id TEXT PRIMARY KEY, sender_id INTEGER, action TEXT, at REAL, "
                     "restored REAL)")
        conn.execute("INSERT INTO mail_moved VALUES ('old-1', 1, 'trash', ?, NULL)", (NOW,))
    with kb_store._db() as conn:
        columns = [row[1] for row in conn.execute("PRAGMA table_info(mail_moved)")]
    assert "category" in columns
    moved = kb_store.moved_since(NOW - DAY)
    assert [(m["msg_id"], m["category"]) for m in moved] == [("old-1", None)]
