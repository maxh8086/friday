"""Habit summaries and counting through server.Friday.handle (M5b review fixes): a summary is stored private and calls
no model; a portfolio or medicine turn counts nothing; a normal request naming a saved person counts once. Made-up
names only; the database is in a temporary folder (conftest); no Google, no model."""

import time
from types import SimpleNamespace

import pytest

import kb_store
import portfolio_chat
import private_items
import server
from test_listening import env, run, TIMEOUT   # noqa: F401
from test_google_server import friday_lines, no_model, ask   # noqa: F401
from test_kb_summaries import _thing, _asked, _count, _sender

DAY = 86400


def _since(days_ago):
    kb_store.meta_set("counting_since", kb_store._day(time.time() - days_ago * DAY))


def _day_ago(days):
    return kb_store._day(time.time() - days * DAY)


@pytest.fixture
def gate_open(monkeypatch):
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: True)


@pytest.fixture
def stored(monkeypatch):
    turns = []
    import conversations
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: turns.append(turn))
    return turns


def _seed_mail():
    _since(400)
    sender = _sender("deals@acme.example", "Acme Deals")
    _count(_day_ago(2), "received", 4, sender=sender, category="promotions")
    _count(_day_ago(2), "trash", 3, sender=sender, category="promotions")


def test_summary_request_is_stored_private_and_calls_no_model(env, no_model, gate_open, stored):
    _seed_mail()
    ask(env, "what did I do this week")
    assert "Last 7 days" in friday_lines(env)[-1]
    assert "Acme Deals" in friday_lines(env)[-1]
    assert stored and all(turn.get("private") is True for turn in stored)


def test_summary_reply_is_hindi_for_a_hindi_request(env, no_model, gate_open):
    _seed_mail()
    ask(env, "पिछले 7 दिन क्या किया")
    assert "पिछले 7 दिन" in friday_lines(env)[-1]


def test_summary_is_locked_when_the_hello_check_fails(env, no_model, monkeypatch):
    _seed_mail()
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: False)
    monkeypatch.setattr(private_items.GATE, "unlock", lambda prompt: "cancelled")
    ask(env, "what did I do this week")
    line = friday_lines(env)[-1]
    assert "Acme" not in line and "locked" in line


def test_portfolio_turn_counts_nothing(env, no_model, monkeypatch):
    ravi = _thing("Ravi Kumar")
    monkeypatch.setattr(server.Friday, "_portfolio_turn",
                        lambda self, text: portfolio_chat.Result(reply="Ravi Kumar is fine.", table="",
                                                                  confirm=None))
    ask(env, "how is Ravi Kumar doing")
    assert _asked(ravi) == 0


def test_medicine_turn_counts_nothing(env, no_model, monkeypatch):
    ravi = _thing("Ravi Kumar")

    async def medicine(self, text, in_hindi):
        return SimpleNamespace(text="Ravi Kumar's dose is recorded.", confirm=None)
    monkeypatch.setattr(server.Friday, "_medicine_turn", medicine)
    ask(env, "Ravi Kumar took the tablet")
    assert _asked(ravi) == 0


def test_normal_request_naming_a_saved_person_counts_once(env, no_model):
    ravi = _thing("Ravi Kumar")
    ask(env, "what do you know about Ravi Kumar")
    assert _asked(ravi) == 1


@pytest.mark.parametrize("request_text", ["backup portfolio", "restore portfolio", "import demat mails"])
def test_a_portfolio_command_is_not_counted(env, no_model, monkeypatch, request_text):
    counted = []
    monkeypatch.setattr(kb_store, "count_asked", lambda text, now: counted.append(text))
    monkeypatch.setattr(server.settings, "is_personal", lambda: True)

    async def cdsl_start(self, hindi):
        return "ok", None
    monkeypatch.setattr(server.Friday, "_cdsl_start", cdsl_start)
    monkeypatch.setattr(server.Friday, "_portfolio_command", lambda self, *a: ("ok", None))
    ask(env, request_text)
    assert counted == []
