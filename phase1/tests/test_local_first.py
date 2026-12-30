"""Local first, whatever cloud engine is selected: the local model answers every request. Claude (or ChatGPT) gets a
question only after the user says yes to the question Friday shows. The local model may ask for Claude through the
ask_claude tool; "ask Claude" works with any engine; a failed local model is said and offered as a question. Private
items and the portfolio are never sent, approved or not.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_local_first.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import local_chat      # noqa: E402
import server          # noqa: E402
import settings        # noqa: E402
from test_google_server import ask, friday_lines   # noqa: F401,E402
from test_listening import env, run, TIMEOUT       # noqa: F401,E402


def _cloud_never_called(monkeypatch, j):
    called = []

    def refuse(*args, **kwargs):
        called.append(args)
        raise AssertionError("the cloud was called without a yes")
    monkeypatch.setattr(j, "_ask_claude", refuse)
    monkeypatch.setattr(j.brain, "ask_once", refuse, raising=False)
    monkeypatch.setattr(j, "_ask_continuation", refuse)
    return called


def test_the_local_model_answers_first_with_claude_selected(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    monkeypatch.setattr(settings, "stream_replies", lambda: False)
    _cloud_never_called(monkeypatch, j)
    monkeypatch.setattr(j, "_ask_local", lambda text, **kw: (local_chat.Turn(reply="Local answer."), None))

    ask(env, "tell me about the meeting")

    assert friday_lines(env)[-1] == "Local answer."


def test_the_local_model_asks_for_claude_and_nothing_is_sent_before_a_yes(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    monkeypatch.setattr(settings, "stream_replies", lambda: False)
    _cloud_never_called(monkeypatch, j)
    monkeypatch.setattr(j, "_ask_local", lambda text, **kw: (
        local_chat.Turn(reply=None, claude_question="what is a Kalman filter"), None))

    ask(env, "explain a Kalman filter")

    assert friday_lines(env)[-1].startswith("Send this to Claude?")    # the exact text follows, for the user to read
    assert j.asks.current() is not None and j.asks.current()["kind"] == "send_claude"


def test_a_failed_local_model_is_said_and_offered_as_a_question(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    monkeypatch.setattr(settings, "stream_replies", lambda: False)
    _cloud_never_called(monkeypatch, j)
    monkeypatch.setattr(j, "_ask_local", lambda text, **kw: (None, "The local model is not running."))

    ask(env, "explain a Kalman filter")

    assert friday_lines(env)[-1].startswith("The local model is not running.")
    assert "Send this to Claude?" in friday_lines(env)[-1]
    assert j.asks.current()["kind"] == "send_claude"


def test_ask_claude_works_with_any_engine_and_only_asks(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "engine", lambda: "chatgpt")
    _cloud_never_called(monkeypatch, j)

    ask(env, "ask Claude what a Kalman filter is")

    assert friday_lines(env)[-1].startswith("Send this to Claude?")
    assert j.asks.current()["kind"] == "send_claude"


def test_private_and_portfolio_questions_are_never_offered_to_claude(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    _cloud_never_called(monkeypatch, j)
    monkeypatch.setattr(server.Friday, "_stays_here", lambda self, question: True)

    spoken, ask_id, shown = j._prepare_claude_send("what is in my private bank account")

    assert spoken.startswith("That stays on this computer")
    assert ask_id is None and shown is None


def test_the_ask_claude_tool_is_offered_only_when_local_first(monkeypatch):
    offered = []

    def fake_round(body, streamer, cancel):
        offered.append([tool["function"]["name"] for tool in body.get("tools", [])])
        return {"content": "ok", "tool_calls": [], "tokens_in": 0, "tokens_out": 0}
    chat = local_chat.LocalChat()
    monkeypatch.setattr(chat, "switch_to", lambda model: None)
    monkeypatch.setattr(local_chat.LocalChat, "_round", staticmethod(fake_round))
    monkeypatch.setattr(local_chat.private_items.GATE, "unlocked", lambda: True)
    monkeypatch.setattr(local_chat.conversations, "current", lambda *a, **k: {"id": "c", "turns": []})
    monkeypatch.setattr(local_chat.conversations, "timed_turns", lambda *a, **k: [])
    monkeypatch.setattr(local_chat.conversations, "visible", lambda turns, unlocked: turns)

    chat.turn("hello there", "system", "model", can_ask_claude=True)
    chat.turn("hello there", "system", "model", can_ask_claude=False)

    assert local_chat.ASK_CLAUDE_TOOL["function"]["name"] in offered[0]
    assert local_chat.ASK_CLAUDE_TOOL["function"]["name"] not in offered[1]


def test_the_ask_claude_call_becomes_a_question_not_a_send():
    calls = [{"id": "x", "function": {"name": "ask_claude", "arguments": {"question": "  what is  a kalman filter "}}}]
    assert local_chat._claude_question(calls) == "what is a kalman filter"
    assert local_chat._claude_question([]) is None
