"""Mail cleanup rules in the store (M5, Task 1): habit candidates, confirmed rules, pauses after a restore, and what
was moved. The database is in a temporary folder (conftest). Made-up mail only: no Google, no model."""

import kb_store

NOW = 1_800_000_000.0
DAY = 86400
ACME = "deals@acme.example"


def _mail(msg_id, address=ACME, category="promotions", at=NOW - 40 * DAY, name="Acme Deals"):
    return {"msg_id": msg_id, "thread_id": "t-" + msg_id, "address": address, "name": name, "category": category,
            "subject": "Summer sale", "received_at": at, "unread": False, "inbox": True, "trash": False}


def _batch(address=ACME, category="promotions", count=10, span_days=7, handled=10, action="trash",
           start=NOW - 40 * DAY, replied=False):
    """count mails from one sender over span_days; the first handled of them get action (as you did)."""
    mails, actions = [], []
    for i in range(count):
        mid = f"{address}-{category}-{i}"
        at = start + span_days * DAY * i // (count - 1)
        mails.append(_mail(mid, address, category, at))
        if i < handled:
            actions.append({"msg_id": mid, "action": action, "actor": "you", "at": at})
    if replied:
        actions.append({"msg_id": f"{address}-{category}-0", "action": "replied", "actor": "you", "at": start})
    return mails, actions


def _load(mails, actions=()):
    kb_store.write_sync(mails=mails, actions=list(actions))
    kb_store.recount_habits()


def _sender_id(address=ACME):
    with kb_store._db() as conn:
        return conn.execute("SELECT id FROM mail_sender WHERE address = ?", (address,)).fetchone()[0]


def _habit(sender_id, category, action):
    with kb_store._db() as conn:
        row = conn.execute("SELECT status FROM habit WHERE sender_id = ? AND category = ? AND action = ?",
                           (sender_id, category, action)).fetchone()
    return row[0] if row else None


def _candidates():
    return kb_store.habit_candidates()


def test_candidate_needs_ten_mails_seven_days_ninety_percent():
    # 9 mails, 9 trashed: too few
    _load(*_batch(count=9, handled=9))
    assert _candidates() == []
    # 10 mails over 6 days: too short a span
    _load(*_batch(address="six@acme.example", count=10, span_days=6, handled=10))
    assert _candidates() == []
    # 10 mails, 8 trashed: 80%
    _load(*_batch(address="eighty@acme.example", count=10, handled=8))
    assert _candidates() == []
    # 19 mails, 17 trashed: 89.47%, just below 90%
    _load(*_batch(address="eightynine@acme.example", count=19, handled=17))
    assert _candidates() == []
    # 10 mails, 9 trashed, over 7 days: 90% exactly
    _load(*_batch(address="ninety@acme.example", count=10, handled=9))
    found = _candidates()
    assert [(c["address"], c["action"]) for c in found] == [("ninety@acme.example", "trash")]
    assert found[0]["seen"] == 10 and found[0]["matched"] == 9
    assert found[0]["category"] == "promotions" and found[0]["name"] == "Acme Deals"


def test_candidate_only_promotions_or_social():
    _load(*_batch(category="primary", count=10, handled=10))
    assert _candidates() == []
    _load(*_batch(address="social@acme.example", category="social", count=10, handled=10))
    assert [c["category"] for c in _candidates()] == ["social"]


def test_archive_habit_is_a_candidate_too():
    _load(*_batch(count=10, handled=10, action="archive"))
    assert [c["action"] for c in _candidates()] == ["archive"]


def test_no_candidate_for_a_sender_you_replied_to():
    _load(*_batch(count=10, handled=10, replied=True))
    assert _candidates() == []


def test_refused_and_confirmed_are_not_asked_again():
    for status in ("suggested", "confirmed", "refused", "paused"):
        address = f"{status}@acme.example"
        _load(*_batch(address=address, count=10, handled=10))
        sid = _sender_id(address)
        assert len(_candidates()) == 1
        kb_store.set_habit(sid, "promotions", "trash", status)
        assert _candidates() == [], status


def test_suggested_row_stays_suggested_after_recount():
    _load(*_batch(count=10, handled=10))
    sid = _sender_id()
    kb_store.set_habit(sid, "promotions", "trash", "suggested")
    kb_store.recount_habits()
    assert _habit(sid, "promotions", "trash") == "suggested"
    assert _candidates() == []


def test_first_look_choice_is_a_rule_with_category_any():
    kb_store.save_choices([{"address": ACME, "name": "Acme", "action": "trash", "status": "confirmed",
                            "seen": 12, "matched": 12}])
    rules = kb_store.rules(NOW)
    assert len(rules) == 1
    assert rules[0]["address"] == ACME and rules[0]["action"] == "trash"
    assert rules[0]["categories"] == {"any"}
    assert rules[0]["since"] == NOW and rules[0]["shown"] is None


def test_first_look_tag_choice_is_no_rule():
    kb_store.save_choices([{"address": ACME, "name": "Acme", "action": "tag:Bills", "status": "confirmed",
                            "seen": 12, "matched": 12}])
    assert kb_store.rules(NOW) == []
    assert kb_store.paused_rules() == []


def test_habit_confirmed_gives_rule_with_its_categories():
    _load(*_batch(count=10, handled=10))
    _load(*_batch(category="social", count=10, handled=10))
    sid = _sender_id()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.set_habit(sid, "social", "trash", "confirmed")
    rules = kb_store.rules(NOW)                  # one rule per category now: each keeps its own mail
    assert sorted(r["category"] for r in rules) == ["promotions", "social"]
    assert all(r["categories"] == {r["category"]} for r in rules)


def test_archive_wins_over_trash():
    _load(*_batch(count=10, handled=10))
    sid = _sender_id()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.set_habit(sid, "promotions", "archive", "confirmed")
    rules = kb_store.rules(NOW)
    assert [(r["sender_id"], r["action"]) for r in rules] == [(sid, "archive")]


def test_paused_action_has_no_rule_but_the_other_does():
    _load(*_batch(count=10, handled=10))
    sid = _sender_id()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.set_habit(sid, "promotions", "archive", "paused")
    assert [r["action"] for r in kb_store.rules(NOW)] == ["trash"]
    assert [(p["action"]) for p in kb_store.paused_rules()] == ["archive"]


def test_first_look_refusal_stops_the_habit_rule_too():
    _load(*_batch(count=10, handled=10))
    sid = _sender_id()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    assert len(kb_store.rules(NOW)) == 1
    kb_store.save_choices([{"address": ACME, "name": "Acme", "action": "trash", "status": "refused",
                            "seen": 12, "matched": 12}])
    assert kb_store.rules(NOW) == []
    assert _habit(sid, "promotions", "trash") == "refused"


def test_resaving_a_confirmed_choice_does_not_restart_the_preview():
    kb_store.save_choices([{"address": ACME, "name": "Acme", "action": "trash", "status": "confirmed",
                            "seen": 12, "matched": 12}])
    assert kb_store.rules(NOW)[0]["since"] == NOW
    kb_store.save_choices([{"address": ACME, "name": "Acme", "action": "trash", "status": "confirmed",
                            "seen": 13, "matched": 13}])
    assert kb_store.rules(NOW + DAY)[0]["since"] == NOW


def test_rules_are_only_trash_and_archive_and_confirmed():
    kb_store.save_choices([{"address": ACME, "name": "Acme", "action": "tag:Bills", "status": "confirmed",
                            "seen": 12, "matched": 12}])
    _load(*_batch(count=10, handled=10))
    sid = _sender_id()
    kb_store.set_habit(sid, "promotions", "trash", "suggested")
    assert kb_store.rules(NOW) == []


def test_restore_pauses_and_resume_restarts_preview():
    _load(*_batch(count=10, handled=10))
    sid = _sender_id()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.add_moved([("moved-1", sid, "trash", "promotions")], NOW - 8 * DAY)
    assert kb_store.rules(NOW)[0]["since"] == NOW
    kb_store.mark_rules_shown([(sid, "promotions", "trash")], NOW)
    kb_store.mark_restored("moved-1", NOW + DAY)

    assert _habit(sid, "promotions", "trash") == "paused"
    assert kb_store.rules(NOW + DAY) == []
    assert [(p["sender_id"], p["action"]) for p in kb_store.paused_rules()] == [(sid, "trash")]
    assert "moved-1" in kb_store.moved_ids()
    assert kb_store.moved_since(NOW - 9 * DAY)[0]["restored"] == NOW + DAY

    kb_store.resume_rule(sid, "trash", True)
    assert _habit(sid, "promotions", "trash") == "confirmed"
    assert kb_store.paused_rules() == []
    again = kb_store.rules(NOW + 2 * DAY)
    assert again[0]["since"] == NOW + 2 * DAY and again[0]["shown"] is None


def test_resume_no_refuses_the_habit():
    _load(*_batch(count=10, handled=10))
    sid = _sender_id()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.add_moved([("moved-2", sid, "trash", "promotions")], NOW)
    kb_store.mark_restored("moved-2", NOW)
    kb_store.resume_rule(sid, "trash", False)
    assert _habit(sid, "promotions", "trash") == "refused"
    assert kb_store.paused_rules() == []
    assert kb_store.rules(NOW) == []


def test_mark_restored_unknown_id_does_nothing():
    kb_store.mark_restored("no-such-mail", NOW)
    assert kb_store.moved_ids() == set()
    assert kb_store.moved_since(0) == []


def test_mail_moved_row_is_kept_after_restore_and_add_moved_never_overwrites():
    kb_store.add_moved([("m-3", 1, "trash", "promotions")], NOW)
    kb_store.add_moved([("m-3", 1, "archive", "promotions")], NOW + DAY)
    kb_store.mark_restored("m-3", NOW + 2 * DAY)
    rows = kb_store.moved_since(NOW)
    assert len(rows) == 1
    assert rows[0] == {"msg_id": "m-3", "sender_id": 1, "action": "trash", "at": NOW,
                       "restored": NOW + 2 * DAY, "category": "promotions"}


def test_moved_since_filters_by_time():
    kb_store.add_moved([("old", 1, "trash", "promotions")], NOW - 3 * DAY)
    kb_store.add_moved([("new", 1, "trash", "promotions")], NOW)
    assert [r["msg_id"] for r in kb_store.moved_since(NOW - DAY)] == ["new"]
    assert kb_store.moved_ids() == {"old", "new"}


def test_forget_senders_drops_rules_and_moved():
    _load(*_batch(count=10, handled=10))
    sid = _sender_id()
    kb_store.set_habit(sid, "promotions", "trash", "confirmed")
    kb_store.add_moved([("moved-4", sid, "trash", "promotions")], NOW)
    kb_store.rules(NOW)
    kb_store.forget_senders([sid])
    assert kb_store.rules(NOW) == []
    assert kb_store.moved_ids() == set()
    with kb_store._db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM mail_rule_cat").fetchone()[0] == 0


def test_prune_drops_moved_rows_older_than_mail_days():
    kb_store.add_moved([("ancient", 1, "trash", "promotions")], NOW - (kb_store.MAIL_DAYS + 1) * DAY)
    kb_store.add_moved([("recent", 1, "trash", "promotions")], NOW - DAY)
    kb_store.prune(NOW)
    assert kb_store.moved_ids() == {"recent"}


def test_choice_status_is_still_checked():
    try:
        kb_store.save_choices([{"address": ACME, "name": "Acme", "action": "trash", "status": "maybe",
                                "seen": 1, "matched": 1}])
    except ValueError:
        return
    raise AssertionError("an unknown choice status must raise")


def test_restore_keeps_a_refused_habit_refused():
    # A refused row stays refused when a rule's mail is restored: only confirmed rows become paused.
    _load(*_batch(count=10, handled=10))
    sid = _sender_id()
    kb_store.set_habit(sid, "promotions", "trash", "refused")
    kb_store.add_moved([("moved-r", sid, "trash", "promotions")], NOW)
    kb_store.mark_restored("moved-r", NOW + DAY)
    assert _habit(sid, "promotions", "trash") == "refused"
    assert kb_store.paused_rules() == []
