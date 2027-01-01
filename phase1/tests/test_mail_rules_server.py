"""Mail cleanup rules, asking and the screen (M5, Task 3): the questions in the store (order, answers, refuse_rule),
the spoken questions (private, gated like the same-person question), "show my mail rules", the settings flag, the
mail loop's rule run, and the panel's WebSocket messages. Made-up mail only; Google is replaced by fakes or canned
results; the database is in a temporary folder (conftest)."""

import asyncio
import json
import time

import pytest

import google_auth
import kb_store
import mail_rules
import private_items
import server
import settings
import winhello
from test_listening import env, run, TIMEOUT   # noqa: F401
from test_google_server import friday_lines, no_model   # noqa: F401
from test_mail_rules_store import _load, _batch, _sender_id, _habit, NOW, DAY, ACME
from test_mail_rules_lock import FakeGate

ALT = "news@acme.example"


@pytest.fixture(autouse=True)
def owner_at_the_panel(monkeypatch):
    """This file tests the rules, not the owner check (test_mail_rules_lock.py): private items are open here."""
    monkeypatch.setattr(private_items, "GATE", FakeGate(unlocked=True))
    monkeypatch.setattr(winhello, "locked_screen", lambda probe=None: False)
    yield


def _habit_row(sender_id, category="promotions", action="trash"):
    return {"sender_id": sender_id, "category": category, "action": action}


def _ask_habit(address=ACME, category="promotions", action="trash"):
    """A habit that is ready to be asked about: 10 of 10 mails handled, over 7 days."""
    _load(*_batch(address=address, category=category, count=10, span_days=7, handled=10, action=action))
    return _sender_id(address)


def _pause(sender_id, action="trash"):
    kb_store.set_habit(sender_id, "promotions", action, "confirmed")
    with kb_store._db() as conn:
        conn.execute("INSERT INTO mail_rule_cat (sender_id, category, action, since, shown) VALUES (?, ?, ?, ?, ?)",
                     (sender_id, "promotions", action, NOW, NOW))
    kb_store.add_moved([("moved-1", sender_id, action, "promotions")], NOW)
    kb_store.mark_restored("moved-1", NOW)


# ---------------------------------------------------------------------------
# kb_store: next_suggestion order and answers
# ---------------------------------------------------------------------------
def test_next_suggestion_takes_a_type_before_a_paused_rule_and_a_habit():
    sid = _ask_habit()
    _pause(sid)
    kb_store.suggest({"kind": "type", "name": "Hobby", "description": "A regular activity done for fun."})
    assert kb_store.next_suggestion()["kind"] == "type"


def test_next_suggestion_takes_a_paused_rule_before_a_habit():
    sid = _ask_habit(ACME)
    other = _ask_habit(ALT)
    _pause(sid)
    item = kb_store.next_suggestion()
    assert item == {"kind": "paused", "sender_id": sid, "name": "Acme Deals", "category": "promotions",
                    "action": "trash"}
    assert other != sid


def test_next_suggestion_habit_shape_and_name_falls_back_to_address():
    sid = _ask_habit(ACME)
    item = kb_store.next_suggestion()
    assert item["kind"] == "habit"
    assert item["sender_id"] == sid and item["category"] == "promotions" and item["action"] == "trash"
    assert item["seen"] == 10 and item["matched"] == 10
    assert item["name"]


def test_next_suggestion_habit_name_is_the_address_when_the_sender_has_no_name():
    _load(*_batch(address=ALT, count=10, span_days=7, handled=10))
    with kb_store._db() as conn:
        conn.execute("UPDATE mail_sender SET name = NULL WHERE address = ?", (ALT,))
    assert kb_store.next_suggestion()["name"] == ALT


def test_next_suggestion_takes_a_habit_before_a_same_person_question():
    _ask_habit(ACME)
    assert kb_store.next_suggestion()["kind"] == "habit"


def test_habit_yes_confirms_it_and_no_refuses_it():
    sid = _ask_habit(ACME)
    item = kb_store.next_suggestion()
    kb_store.answer_suggestion(item, True)
    assert _habit(sid, "promotions", "trash") == "confirmed"
    assert kb_store.next_suggestion() is None
    _ask_habit(ALT)
    alt = kb_store.next_suggestion()
    kb_store.answer_suggestion(alt, False)
    assert _habit(alt["sender_id"], "promotions", "trash") == "refused"
    assert kb_store.next_suggestion() is None


def test_paused_yes_resumes_and_no_refuses():
    sid = _ask_habit(ACME)
    _pause(sid)
    item = kb_store.next_suggestion()
    kb_store.answer_suggestion(item, True)
    assert _habit(sid, "promotions", "trash") == "confirmed"
    assert kb_store.paused_rules() == []
    _pause(sid)
    kb_store.answer_suggestion(kb_store.next_suggestion(), False)
    assert _habit(sid, "promotions", "trash") == "refused"


def test_a_refused_habit_is_not_asked_again():
    sid = _ask_habit(ACME)
    kb_store.answer_suggestion(kb_store.next_suggestion(), False)
    assert _habit(sid, "promotions", "trash") == "refused"
    assert kb_store.next_suggestion() is None


# ---------------------------------------------------------------------------
# kb_store: refuse_rule (Stop on the screen)
# ---------------------------------------------------------------------------
def test_refuse_rule_refuses_every_habit_of_that_sender_and_action_and_drops_the_rule():
    sid = _ask_habit(ACME)
    kb_store.set_habit(sid, "social", "trash", "confirmed")
    kb_store.set_habit(sid, "promotions", "archive", "confirmed")
    kb_store.rules(NOW)
    kb_store.refuse_rule(sid, "trash")
    assert _habit(sid, "promotions", "trash") == "refused"
    assert _habit(sid, "social", "trash") == "refused"
    assert _habit(sid, "promotions", "archive") == "confirmed"
    with kb_store._db() as conn:
        assert conn.execute("SELECT COUNT(*) FROM mail_rule_cat WHERE sender_id = ? AND action = 'trash'",
                            (sid,)).fetchone()[0] == 0
    assert [r["action"] for r in kb_store.rules(NOW + DAY)] == ["archive"]


# ---------------------------------------------------------------------------
# mail_rules: the run (stamp, moved_by), the keys and the questions the panel shows
# ---------------------------------------------------------------------------
def _active_rule(address=ACME, action="trash", since=NOW - 8 * DAY, shown=NOW - DAY):
    sid = _ask_habit(address, action=action)
    kb_store.set_habit(sid, "promotions", action, "confirmed")
    kb_store.rules(since)
    with kb_store._db() as conn:
        conn.execute("UPDATE mail_rule_cat SET since = ?, shown = ? WHERE sender_id = ? AND action = ?",
                     (since, shown, sid, action))
    return sid


def test_run_without_stamp_does_not_save_the_run_time(monkeypatch):
    monkeypatch.setattr(mail_rules, "candidates", lambda rule, replied: [])
    mail_rules.run(NOW, move=False, stamp=False)
    assert kb_store.meta_get(mail_rules.RUN_KEY) is None
    mail_rules.run(NOW, move=False)
    assert float(kb_store.meta_get(mail_rules.RUN_KEY)) == NOW


def test_run_reports_what_it_moved_by_action(monkeypatch):
    sid = _active_rule(ACME, "trash")
    rows = [{"id": "m1", "sender": "Acme Deals", "subject": "a", "address": ACME},
            {"id": "m2", "sender": "Acme Deals", "subject": "b", "address": ACME}]
    monkeypatch.setattr(mail_rules, "candidates", lambda rule, replied: rows if rule["sender_id"] == sid else [])
    monkeypatch.setattr(mail_rules.mail, "replied_threads", lambda: set())
    monkeypatch.setattr(mail_rules.mail_actions, "new_batch", lambda: None)
    monkeypatch.setattr(mail_rules.mail_actions, "apply",
                        lambda action, mails, batch: ([m["id"] for m in mails], []))
    result = mail_rules.run(NOW, move=True, stamp=False)
    assert result["moved"] == 2 and result["moved_by"] == {"trash": 2}
    assert kb_store.meta_get(mail_rules.RUN_KEY) is None


def test_run_with_move_false_moves_nothing_and_reports_no_moves(monkeypatch):
    _active_rule(ACME, "trash")
    rows = [{"id": "m1", "sender": "Acme Deals", "subject": "a", "address": ACME}]
    monkeypatch.setattr(mail_rules, "candidates", lambda rule, replied: rows)
    monkeypatch.setattr(mail_rules.mail, "replied_threads", lambda: set())
    applied = []
    monkeypatch.setattr(mail_rules.mail_actions, "apply", lambda *a: applied.append(a) or ([], []))
    result = mail_rules.run(NOW, move=False, stamp=False)
    assert applied == [] and result["moved_by"] == {}
    assert [m["id"] for m in result["preview"][0]["mails"]] == ["m1"]


@pytest.mark.parametrize("key, expected", [
    ("12:trash", (12, "trash", None)),
    ("12:archive", (12, "archive", None)),
    ("12:archive:social", (12, "archive", "social")),
    ("12:trash:promotions", (12, "trash", "promotions")),
    ("12:delete", None), ("12", None), ("x:trash", None), ("", None), ("12:trash:other", None),
    ("12:trash:promotions:extra", None), (None, None), (12, None),
])
def test_parse_key_accepts_only_the_keys_the_panel_makes(key, expected):
    assert mail_rules.parse_key(key) == expected


def test_asks_lists_habits_with_category_then_paused_rules_with_their_keys():
    sid = _ask_habit(ACME, action="trash")
    paused_sid = _ask_habit(ALT, action="archive")
    kb_store.set_habit(paused_sid, "promotions", "archive", "paused")
    asks = mail_rules.asks()
    keys = [a["key"] for a in asks]
    assert keys == [f"{sid}:trash:promotions", f"{paused_sid}:archive:promotions"]
    assert asks[0]["item"]["kind"] == "habit" and asks[0]["item"]["name"] == "Acme Deals"
    assert asks[1]["item"]["kind"] == "paused"


# ---------------------------------------------------------------------------
# settings: the master switch (off by default)
# ---------------------------------------------------------------------------
def test_mail_rules_setting_is_off_by_default_and_saved_as_a_flag():
    assert settings.mail_rules() is False
    assert settings.save_mail_rules(True) is True
    assert settings.mail_rules() is True
    assert settings.save_mail_rules(False) is False
    assert settings.mail_rules() is False


def test_settings_message_carries_the_mail_rules_flag(env):
    assert env.j.settings_message()["mail_rules"] is False
    settings.save_mail_rules(True)
    assert env.j.settings_message()["mail_rules"] is True
    settings.save_mail_rules(False)


# ---------------------------------------------------------------------------
# "show my mail rules": recognised by its whole sentence, personal computer only, no model
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "show my mail rules", "Show my mail rules.", "show my email rules", "Friday, show my mail rules please",
    "open my mail rules", "show me my mail rules", "what are my mail rules", "show the mail rules",
    "मेरे मेल के नियम दिखाओ", "मेल के नियम दिखाओ", "mere mail ke niyam dikhao", "mail rules dikhao",
])
def test_show_my_mail_rules_is_recognised(text):
    assert server.mail_rules_request(text) is True


@pytest.mark.parametrize("text", [
    "show my rules", "show my study rules", "show my mail", "look at my mail again", "remember my mail rules",
    "show my study plan", "show my portfolio rules", "what are my study rules", "delete my mail rules",
])
def test_other_requests_are_not_the_mail_rules_panel(text):
    assert server.mail_rules_request(text) is False


def test_show_my_mail_rules_opens_the_panel_and_answers_without_a_model(env, monkeypatch, no_model):
    opened = []

    async def record(kind="mail_rules_open", msg=None, **kwargs):
        opened.append(kind)
    monkeypatch.setattr(env.j, "mail_rules_send", record)

    async def go():
        await asyncio.wait_for(env.j.handle("show my mail rules", source="typed"), TIMEOUT)
        await asyncio.sleep(0.05)
    run(env, go)
    assert server.MAIL_RULES_LINE[0] in friday_lines(env)
    assert opened == ["mail_rules_open"]


def test_show_my_mail_rules_on_a_shared_computer_says_google_is_off(env, monkeypatch, no_model):
    monkeypatch.setattr(server.settings, "is_personal", lambda: False)
    opened = []

    async def record(kind="mail_rules_open", msg=None, **kwargs):
        opened.append(kind)
    monkeypatch.setattr(env.j, "mail_rules_send", record)
    run(env, lambda: asyncio.wait_for(env.j.handle("show my mail rules", source="typed"), TIMEOUT))
    assert server.settings.off_text("Google") in friday_lines(env)
    assert opened == []


# ---------------------------------------------------------------------------
# The panel: open, asks, stop, the plain messages
# ---------------------------------------------------------------------------
@pytest.fixture
def panel(env, monkeypatch):
    """A personal computer, Google connected, no mail read: the rule candidates are set per test."""
    monkeypatch.setattr(server.settings, "is_personal", lambda: True)
    monkeypatch.setattr(google_auth, "status", lambda: "connected")
    monkeypatch.setattr(mail_rules.mail, "replied_threads", lambda: set())
    monkeypatch.setattr(mail_rules, "candidates", lambda rule, replied: [])
    return env


def panel_message(env, kind="mail_rules_open", msg=None):
    run(env, lambda: env.j.mail_rules_send(kind, dict(msg or {})))
    sent = [m for m in env.sent if m.get("type") == "mail_rules"]
    return sent[-1]


def shown_of(sid, action="trash"):
    with kb_store._db() as conn:
        row = conn.execute("SELECT shown FROM mail_rule_cat WHERE sender_id = ? AND action = ?", (sid, action)).fetchone()
    return None if row is None else row[0]


def test_open_sends_the_rules_and_marks_exactly_those_shown(panel):
    sid = _active_rule(ACME, "trash", since=time.time(), shown=None)
    message = panel_message(panel)
    assert message["type"] == "mail_rules" and message["enabled"] is False
    assert [r["key"] for r in message["rules"]] == [f"{sid}:trash:promotions"]
    rule = message["rules"][0]
    assert rule["state"] == "preview" and rule["days_left"] == 7 and rule["sender"] == "Acme Deals"
    assert shown_of(sid) is not None
    assert [m for m in panel.sent if m.get("type") == "transcript"] == []     # not in the conversation


def test_a_rule_in_its_last_day_says_ready_and_an_unshown_one_is_marked(panel):
    sid = _active_rule(ACME, "trash", since=time.time() - 7 * DAY + 60, shown=None)
    rule = panel_message(panel)["rules"][0]
    assert rule["state"] == "preview" and rule["days_left"] == 1
    old = _active_rule(ALT, "archive", since=time.time() - 8 * DAY, shown=None)
    rule = [r for r in panel_message(panel)["rules"] if r["key"] == f"{old}:archive:promotions"][0]
    assert rule["state"] == "ready" and rule["days_left"] == 0
    assert shown_of(old, "archive") is not None and sid


def test_the_panel_lists_waiting_mails_by_sender_and_subject_only(panel, monkeypatch):
    _active_rule(ACME, "trash", since=time.time(), shown=None)
    rows = [{"id": "abc123", "sender": "Acme Deals", "subject": "Summer sale", "address": ACME}]
    monkeypatch.setattr(mail_rules, "candidates", lambda rule, replied: rows)
    mails = panel_message(panel)["rules"][0]["mails"]
    assert mails == [{"sender": "Acme Deals", "subject": "Summer sale"}]
    text = json.dumps(panel_message(panel))
    assert "abc123" not in text and ACME not in text


def test_open_lists_the_habit_questions_with_their_keys_and_wording(panel):
    sid = _ask_habit(ACME, "promotions", "trash")
    asks = panel_message(panel)["asks"]
    assert asks == [{"key": f"{sid}:trash:promotions",
                     "text": "You have deleted 10 of 10 mails from Acme Deals. Clean them up automatically? "
                             "Say yes or no."}]


def test_a_yes_to_a_habit_ask_confirms_it_and_resends_the_panel(panel):
    sid = _ask_habit(ACME, "promotions", "trash")
    message = panel_message(panel, "mail_rules_answer", {"key": f"{sid}:trash:promotions", "yes": True})
    assert _habit(sid, "promotions", "trash") == "confirmed"
    assert message["asks"] == [] and [r["key"] for r in message["rules"]] == [f"{sid}:trash:promotions"]


def test_a_no_to_a_habit_ask_refuses_it(panel):
    sid = _ask_habit(ACME, "promotions", "trash")
    panel_message(panel, "mail_rules_answer", {"key": f"{sid}:trash:promotions", "yes": False})
    assert _habit(sid, "promotions", "trash") == "refused"


def test_a_yes_to_a_paused_ask_resumes_the_rule(panel):
    sid = _ask_habit(ACME, "promotions", "trash")
    kb_store.set_habit(sid, "promotions", "trash", "paused")
    message = panel_message(panel, "mail_rules_answer", {"key": f"{sid}:trash:promotions", "yes": True})
    assert _habit(sid, "promotions", "trash") == "confirmed"
    assert [r["key"] for r in message["rules"]] == [f"{sid}:trash:promotions"]


def test_malformed_or_unknown_keys_change_nothing(panel):
    sid = _ask_habit(ACME, "promotions", "trash")
    for key in ("x", "9:trash:promotions", "", None, 7, f"{sid}:delete:promotions", f"{sid}:trash:other"):
        panel_message(panel, "mail_rules_answer", {"key": key, "yes": True})
        panel_message(panel, "mail_rules_stop", {"key": key})
    assert _habit(sid, "promotions", "trash") == "counting"


def test_stop_refuses_the_rule_of_its_category_and_resends_without_it(panel):
    sid = _active_rule(ACME, "trash", since=time.time(), shown=time.time())
    kb_store.set_habit(sid, "social", "trash", "confirmed")
    message = panel_message(panel, "mail_rules_stop", {"key": f"{sid}:trash:promotions"})
    assert [r["key"] for r in message["rules"]] == [f"{sid}:trash:social"]
    assert _habit(sid, "promotions", "trash") == "refused" and _habit(sid, "social", "trash") == "confirmed"


def test_stop_with_a_key_that_has_no_category_is_ignored(panel):
    sid = _active_rule(ACME, "trash", since=time.time(), shown=time.time())
    panel_message(panel, "mail_rules_stop", {"key": f"{sid}:trash"})
    assert _habit(sid, "promotions", "trash") == "confirmed"


def test_a_shared_computer_gets_the_google_sentence_and_nothing_runs(env, monkeypatch):
    monkeypatch.setattr(server.settings, "is_personal", lambda: False)

    def refuse(*args):
        raise AssertionError("the rules ran on a shared computer")
    monkeypatch.setattr(mail_rules, "run", refuse)
    message = panel_message(env)
    assert message["message"] == server.settings.off_text("Google") and message["rules"] == []


def test_not_connected_is_a_plain_message_and_marks_nothing(panel, monkeypatch):
    sid = _active_rule(ACME, "trash", since=time.time(), shown=None)
    monkeypatch.setattr(google_auth, "status", lambda: "signed_out")

    def refuse(*args):
        raise AssertionError("the rules read Google while it is not connected")
    monkeypatch.setattr(mail_rules, "run", refuse)
    message = panel_message(panel)
    assert message["message"] == server.MAIL_RULES_NOT_CONNECTED and message["rules"] == []
    assert shown_of(sid) is None


def test_a_google_error_is_a_plain_message_and_marks_nothing(panel, monkeypatch, caplog):
    sid = _active_rule(ACME, "trash", since=time.time(), shown=None)

    def fail(rule, replied):
        raise google_auth.GoogleError("Subject: a private mail text", status=500)
    monkeypatch.setattr(mail_rules, "candidates", fail)
    with caplog.at_level("WARNING"):
        message = panel_message(panel)
    assert message["message"] == server.MAIL_RULES_FAILED and message["rules"] == []
    assert shown_of(sid) is None
    assert "GoogleError" in caplog.text and "private mail" not in caplog.text


def test_a_busy_mail_job_sends_the_busy_words_and_marks_nothing(panel):
    sid = _active_rule(ACME, "trash", since=time.time(), shown=None)
    assert panel.j.mail_job_lock.acquire(blocking=False)
    try:
        message = panel_message(panel)
    finally:
        panel.j.mail_job_lock.release()
    assert message["message"] == server.BUSY_MAIL_TEXT and shown_of(sid) is None


# ---------------------------------------------------------------------------
# The loop's rule run: due, the setting, the busy guard, the record, errors
# ---------------------------------------------------------------------------
@pytest.fixture
def tick(env, monkeypatch):
    """A personal computer that may change mail, and a rule run that is due; the run's arguments are recorded."""
    monkeypatch.setattr(server.settings, "is_personal", lambda: True)
    monkeypatch.setattr(google_auth, "can_change_mail", lambda: True)
    monkeypatch.setattr(mail_rules, "due", lambda now: True)
    calls = []

    def fake_run(now, move, stamp=True):
        calls.append((move, stamp))
        return {"preview": [], "moved": 0, "moved_by": {}, "failed": 0, "paused": 0}
    monkeypatch.setattr(mail_rules, "run", fake_run)
    recorded = []
    monkeypatch.setattr(env.j, "_record_mail_change", lambda what, mails, count: recorded.append((what, count)))
    return env, calls, recorded


def test_the_loop_run_with_the_setting_off_moves_nothing(tick):
    env, calls, _ = tick
    settings.save_mail_rules(False)
    run(env, lambda: env.j.mail_rules_tick())
    assert calls == [(False, True)]


def test_the_loop_run_with_the_setting_on_moves_and_records_each_action(tick, monkeypatch):
    env, calls, recorded = tick
    settings.save_mail_rules(True)
    try:
        def moved(now, move, stamp=True):
            calls.append((move, stamp))
            return {"preview": [], "moved": 3, "moved_by": {"trash": 2, "archive": 1}, "failed": 0, "paused": 0}
        monkeypatch.setattr(mail_rules, "run", moved)
        run(env, lambda: env.j.mail_rules_tick())
    finally:
        settings.save_mail_rules(False)
    assert calls == [(True, True)]
    assert sorted(recorded) == sorted([(private_items.what_for("trash"), 2), (private_items.what_for("archive"), 1)])


def test_a_shared_computer_or_a_sign_in_that_cannot_change_mail_runs_nothing(tick, monkeypatch):
    env, calls, _ = tick
    monkeypatch.setattr(server.settings, "is_personal", lambda: False)
    run(env, lambda: env.j.mail_rules_tick())
    monkeypatch.setattr(server.settings, "is_personal", lambda: True)
    monkeypatch.setattr(google_auth, "can_change_mail", lambda: False)
    run(env, lambda: env.j.mail_rules_tick())
    assert calls == []


def test_a_rule_run_that_is_not_due_does_nothing(tick, monkeypatch):
    env, calls, _ = tick
    monkeypatch.setattr(mail_rules, "due", lambda now: False)
    run(env, lambda: env.j.mail_rules_tick())
    assert calls == []


def test_a_busy_mail_job_skips_this_tick(tick):
    env, calls, _ = tick
    assert env.j.mail_job_lock.acquire(blocking=False)
    try:
        run(env, lambda: env.j.mail_rules_tick())
    finally:
        env.j.mail_job_lock.release()
    assert calls == []


def test_a_google_error_in_the_loop_run_is_logged_by_type_only(tick, monkeypatch, caplog):
    env, _, _ = tick

    def fail(now, move, stamp=True):
        raise google_auth.GoogleError("a sender's private name", status=503)
    monkeypatch.setattr(mail_rules, "run", fail)
    with caplog.at_level("WARNING"):
        run(env, lambda: env.j.mail_rules_tick())
    assert "GoogleError" in caplog.text and "private name" not in caplog.text
    assert not env.j.mail_job_lock.locked()


class _StopLoop(Exception):
    pass


def test_a_failing_rule_run_does_not_stop_the_mail_loop(tick, monkeypatch):
    env, _, _ = tick
    habits, calendar = [], []
    monkeypatch.setattr(server.mail_habits, "due", lambda: True)
    monkeypatch.setattr(server.mail_habits, "sync", lambda: habits.append(1))
    monkeypatch.setattr(server.kb_calendar, "due", lambda: True)
    monkeypatch.setattr(server.kb_calendar, "sync", lambda: calendar.append(1))
    monkeypatch.setattr(server.mail_first_look, "pending", lambda: False)

    def fail(now, move, stamp=True):
        raise google_auth.GoogleError("boom", status=500)
    monkeypatch.setattr(mail_rules, "run", fail)
    sleeps = []

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) > 1:              # the first tick is done: stop the endless loop
            raise _StopLoop()
    monkeypatch.setattr(server.asyncio, "sleep", fake_sleep)
    with pytest.raises(_StopLoop):
        run(env, lambda: env.j.mail_loop())
    assert habits == [1] and calendar == [1]


# ---------------------------------------------------------------------------
# The HUD: the same ids and wiring in both pages; mail text is written with textContent only
# ---------------------------------------------------------------------------
import pathlib  # noqa: E402

HUD_PAGES = [pathlib.Path(__file__).resolve().parents[1] / "hud" / name for name in ("index.html", "next.html")]


@pytest.mark.parametrize("page", HUD_PAGES, ids=["index", "next"])
def test_hud_has_the_panel_the_setting_and_the_button(page):
    text = page.read_text(encoding="utf-8")
    assert text.count('id="mail-rules-popup"') == 1 and 'id="mail-rules-close"' in text
    assert 'id="mail-rules-on" type="checkbox"> Clean up mail by my rules' in text
    assert "Friday may then move mail to Trash or the archive by itself, after a 7 day preview." in text
    assert 'id="mail-rules-show" type="button">Show my mail rules' in text
    assert "case 'mail_rules': renderMailRules(m); break;" in text
    assert "if (typeof m.mail_rules === 'boolean') $('mail-rules-on').checked = m.mail_rules;" in text
    assert "$('mail-rules-on').onchange = e => send({ type: 'voice_save', mail_rules: e.target.checked });" in text
    assert "$('mail-rules-show').onclick = () => { mailRulesReading(); send({ type: 'mail_rules_open' }); };" in text


@pytest.mark.parametrize("page", HUD_PAGES, ids=["index", "next"])
def test_the_panel_renders_mail_text_with_textcontent_only(page):
    text = page.read_text(encoding="utf-8")
    start = text.index("function renderMailRules(m) {")
    end = text.index("\nfunction ", start + 10)
    body = text[start:end]
    assert "innerHTML" not in body and "insertAdjacentHTML" not in body
    assert "textContent = `${mail.sender}: ${mail.subject}`" in body
    assert "send({ type: 'mail_rules_stop', key: rule.key })" in body
    assert "send({ type: 'mail_rules_answer', key: ask.key, yes: true })" in body
    assert "send({ type: 'mail_rules_answer', key: ask.key, yes: false })" in body


def test_hud_script_parses_when_node_is_present():
    import shutil
    import subprocess
    import tempfile
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    for page in HUD_PAGES:
        text = page.read_text(encoding="utf-8")
        scripts = [part.split("</script>")[0] for part in text.split("<script>")[1:]]
        code = "\n".join(scripts)
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as handle:
            handle.write(code)
        result = subprocess.run([node, "--check", handle.name], capture_output=True, text=True)
        assert result.returncode == 0, result.stderr[:500]


# ---------------------------------------------------------------------------
# Stop and yes/no are local changes: they apply even without Google or while a mail job is busy, and move no mail.
# A rule stopped during a run never moves mail after the Stop.
# ---------------------------------------------------------------------------
def test_stop_applies_when_google_is_not_connected(panel, monkeypatch):
    sid = _active_rule(ACME, "trash", since=time.time(), shown=time.time())
    monkeypatch.setattr(google_auth, "status", lambda: "signed_out")
    message = panel_message(panel, "mail_rules_stop", {"key": f"{sid}:trash:promotions"})
    assert _habit(sid, "promotions", "trash") == "refused"
    assert message["message"] == server.MAIL_RULES_NOT_CONNECTED


def test_stop_applies_while_a_mail_job_is_busy(panel):
    sid = _active_rule(ACME, "trash", since=time.time(), shown=time.time())
    assert panel.j.mail_job_lock.acquire(blocking=False)
    try:
        message = panel_message(panel, "mail_rules_stop", {"key": f"{sid}:trash:promotions"})
    finally:
        panel.j.mail_job_lock.release()
    assert _habit(sid, "promotions", "trash") == "refused"
    assert message["message"] == server.BUSY_MAIL_TEXT


def test_a_yes_answer_applies_without_google_and_moves_nothing(panel, monkeypatch):
    sid = _ask_habit(ACME, "promotions", "trash")
    monkeypatch.setattr(google_auth, "status", lambda: "signed_out")
    applied = []
    monkeypatch.setattr(mail_rules.mail_actions, "apply", lambda *a: applied.append(a) or ([], []))
    panel_message(panel, "mail_rules_answer", {"key": f"{sid}:trash:promotions", "yes": True})
    assert _habit(sid, "promotions", "trash") == "confirmed"
    assert applied == []


def test_a_stop_on_a_shared_computer_changes_nothing(env, monkeypatch):
    monkeypatch.setattr(server.settings, "is_personal", lambda: False)
    sid = _active_rule(ACME, "trash", since=time.time(), shown=time.time())
    panel_message(env, "mail_rules_stop", {"key": f"{sid}:trash:promotions"})
    assert _habit(sid, "promotions", "trash") == "confirmed"


def test_a_rule_stopped_during_a_run_moves_no_mail(monkeypatch):
    sid = _active_rule(ACME, "trash", since=NOW - 8 * DAY, shown=NOW - DAY)
    rows = [{"id": "m1", "sender": "Acme Deals", "subject": "a", "address": ACME}]

    def stop_then_find(rule, replied):
        kb_store.refuse_rule(sid, "trash")          # the Stop press lands while the run is reading Gmail
        return rows
    monkeypatch.setattr(mail_rules, "candidates", stop_then_find)
    monkeypatch.setattr(mail_rules.mail, "replied_threads", lambda: set())
    applied = []
    monkeypatch.setattr(mail_rules.mail_actions, "apply", lambda *a: applied.append(a) or ([], []))
    result = mail_rules.run(NOW, move=True, stamp=False)
    assert applied == [] and result["moved"] == 0
