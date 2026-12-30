"""Portfolio questions in the server (v0.2.64): a strong match never reaches Claude, ChatGPT or a web search; a local
model failure is said, not handed to another engine; a portfolio turn is private and not logged; "ask Claude" cannot
send one; the confirm question saves only on yes. The securities list, the sheet, the store and the model are faked:
nothing here reaches the network, Google or llama-server."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server          # noqa: E402
import chatgpt         # noqa: E402
import conversations   # noqa: E402
import google_auth     # noqa: E402
import instruments     # noqa: E402
import local_chat      # noqa: E402
import portfolio_chat  # noqa: E402
import portfolio_store  # noqa: E402
import private_items   # noqa: E402
import quotes          # noqa: E402
import settings        # noqa: E402
from quotes import Quote  # noqa: E402
from instruments import Instrument  # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, friday_lines   # noqa: F401,E402

BEL = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")
BEL_QUOTE = Quote("NSE:BEL", 2850.4, 1.2, "Bharat Electronics Ltd", None, "fresh")


@pytest.fixture
def portfolio(env, monkeypatch):
    """Personal computer, unlocked, Local engine with a model that calls stock_status then answers. Companies and the
    securities list are kept in state; no engine other than the Local one is wanted unless a test says so."""
    from datetime import datetime, timedelta, timezone
    state = {"known": [], "listed": [], "saved": [], "calls": {"claude": [], "local": [], "chatgpt": []}}
    state["quote_time"] = datetime(2026, 12, 30, 11, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(settings, "engine", lambda: "local")
    monkeypatch.setattr(settings, "local_model", lambda: "m")
    monkeypatch.setattr(settings, "stream_replies", lambda: False)
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: True)
    monkeypatch.setattr(portfolio_store, "known", lambda: list(state["known"]))
    monkeypatch.setattr(portfolio_store, "sheet_id", lambda: "sheet-test")

    def confirm(item):
        state["saved"].append(item)
        state["known"].append(item)

    monkeypatch.setattr(portfolio_store, "confirm", confirm)
    monkeypatch.setattr(instruments, "cached", lambda: list(state["listed"]))
    monkeypatch.setattr(instruments, "listed", lambda now=None: list(state["listed"]))   # no download in tests

    def get(symbols, sheet_id, now=None):
        quote = Quote(BEL_QUOTE.symbol, BEL_QUOTE.price, BEL_QUOTE.change_pct, BEL_QUOTE.name,
                      state["quote_time"], "fresh")
        return {symbol: quote for symbol in symbols if symbol == "NSE:BEL"}

    monkeypatch.setattr(quotes, "get", get)
    monkeypatch.setattr(local_chat, "supports_tools", lambda model: True)

    def model(path, body=None, timeout=10):
        if body and body["messages"][-1]["role"] == "tool":
            message = {"content": "BEL is at 2,850.40."}
        else:
            message = {"content": "", "tool_calls": [{"id": "c1", "function": {
                "name": "stock_status", "arguments": {"name": "BEL"}}}]}
        return {"choices": [{"message": message}], "usage": {}}

    monkeypatch.setattr(local_chat, "request", model)

    def recorder(name, result):
        def fake(*args, **kwargs):
            state["calls"][name].append(args)
            return result
        return fake

    monkeypatch.setattr(server.Friday, "_ask_claude", recorder("claude", ("Claude's answer.", None, 0)))
    monkeypatch.setattr(server.Friday, "_ask_local", recorder("local", (None, "Local failed.")))
    monkeypatch.setattr(chatgpt.ChatGPT, "ask", recorder("chatgpt", "ChatGPT's answer."))
    return state


def test_strong_match_never_reaches_claude(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    ask(env, "BEL ka haal")
    assert "2,850.40" in friday_lines(env)[-1]
    assert portfolio["calls"] == {"claude": [], "local": [], "chatgpt": []}


def test_local_failure_does_not_fall_back(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    monkeypatch.setattr(settings, "engine", lambda: "claude")

    def broken(*args, **kwargs):
        raise local_chat.LocalError("Local model stopped.")

    monkeypatch.setattr(portfolio_chat, "run", broken)
    ask(env, "BEL ka haal")
    assert friday_lines(env)[-1] == "Local model stopped."
    assert portfolio["calls"] == {"claude": [], "local": [], "chatgpt": []}


def test_turn_is_private_and_not_logged(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    stored, logged = [], []
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: stored.append(turn))
    monkeypatch.setattr(server.Friday, "log", lambda self, *a, **k: logged.append(a))
    ask(env, "BEL ka haal")
    assert [turn["role"] for turn in stored] == ["user", "assistant"]
    assert all(turn.get("private") is True for turn in stored)
    assert logged == []


def test_ask_claude_about_portfolio_is_refused(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    ask(env, "ask Claude about my portfolio")
    assert env.j.asks.current() is None
    assert not any(m.get("type") == "web_question" for m in env.sent)
    assert "Send this to Claude" not in friday_lines(env)[-1]
    assert portfolio["calls"]["claude"] == []


def test_yes_saves_and_answers_the_stored_text(env, portfolio):
    portfolio["listed"] = [BEL]
    ask(env, "BEL")
    assert "Do you mean Bharat Electronics Limited" in friday_lines(env)[-1]
    assert portfolio["saved"] == []
    ask(env, "yes")
    assert [item.symbol for item in portfolio["saved"]] == ["NSE:BEL"]
    assert "2,850.40" in friday_lines(env)[-1]


def test_no_drops_the_question_and_saves_nothing(env, portfolio):
    portfolio["listed"] = [BEL]
    ask(env, "BEL")
    ask(env, "no")
    assert portfolio["saved"] == [] and env.j.asks.current() is None


def test_another_request_drops_the_question_and_saves_nothing(env, portfolio):
    portfolio["listed"] = [BEL]
    ask(env, "BEL")
    ask(env, "what time is it")
    assert portfolio["saved"] == [] and env.j.asks.current() is None


def test_weak_without_tool_goes_to_engine(env, portfolio, monkeypatch):
    portfolio["listed"] = [BEL]
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    monkeypatch.setattr(portfolio_chat, "run", lambda *args, **kwargs: None)
    ask(env, "BEL ka haal")
    assert len(portfolio["calls"]["claude"]) == 1
    assert friday_lines(env)[-1] == "Claude's answer."


def test_a_store_error_while_routing_is_treated_as_no_companies(env, portfolio, monkeypatch):
    portfolio["listed"] = [BEL]

    def broken():
        raise portfolio_store.StoreError("Friday couldn't read its portfolio file, so it was left as it is.")

    monkeypatch.setattr(portfolio_store, "known", broken)
    ask(env, "BEL")                                   # routing reads no companies; the turn is said plainly
    assert friday_lines(env)[-1].startswith("Quotes are unavailable right now: Friday couldn't read its portfolio file")
    assert portfolio["saved"] == []


def test_a_mail_request_never_reaches_portfolio(env, portfolio, monkeypatch):
    portfolio["known"] = [BEL]
    calls = []
    monkeypatch.setattr(portfolio_chat, "run", lambda *args, **kwargs: calls.append(args))
    ask(env, "BEL mail")
    assert calls == []
