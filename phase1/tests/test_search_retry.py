"""
Search retries (research._ddgs_text) and the leading wake name in local replies (local_chat).
Fake ddgs module and fake Ollama only: no network, nothing written outside tmp_path.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_search_retry.py
"""

import json
import logging
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import conversations   # noqa: E402
import local_chat   # noqa: E402
import research     # noqa: E402

HIT = {"title": "t", "href": "https://a.example/x", "body": "b"}


def install_ddgs(monkeypatch, fails):
    """A fake ddgs whose text() raises a timeout the first 'fails' times, then returns one hit."""
    calls = []

    class DDGS:
        def text(self, query, max_results):
            calls.append(query)
            if len(calls) <= fails:
                raise TimeoutError("engine timed out")
            return [HIT]

    module = types.ModuleType("ddgs")
    module.DDGS = DDGS
    monkeypatch.setitem(sys.modules, "ddgs", module)
    monkeypatch.setattr(research, "SEARCH_PAUSE", 0)
    return calls


def test_one_failure_then_success_returns_the_hits(monkeypatch):
    calls = install_ddgs(monkeypatch, fails=2)
    assert research._ddgs_text("batteries") == [HIT]
    assert len(calls) == 3                          # two failures, then the third try works


def test_every_try_waits_one_second(monkeypatch):
    install_ddgs(monkeypatch, fails=2)
    pauses = []
    monkeypatch.setattr(research, "SEARCH_PAUSE", 1.0)
    monkeypatch.setattr(research.time, "sleep", lambda seconds: pauses.append(seconds))
    research._ddgs_text("batteries")
    assert pauses == [1.0, 1.0]


def test_three_failures_raise_the_same_message_as_before(monkeypatch):
    calls = install_ddgs(monkeypatch, fails=99)
    with pytest.raises(research.ResearchError, match="blocked or failed"):
        research._ddgs_text("batteries")
    assert len(calls) == 3


def test_the_last_failure_is_logged_by_type_name_only(monkeypatch, caplog):
    install_ddgs(monkeypatch, fails=99)
    caplog.set_level(logging.WARNING, logger="friday")
    with pytest.raises(research.ResearchError):
        research._ddgs_text("secret family words")
    messages = " ".join(record.getMessage() for record in caplog.records if record.name == "friday")
    assert "TimeoutError" in messages
    assert "secret family words" not in messages


def test_a_missing_ddgs_is_not_retried(monkeypatch):
    monkeypatch.setitem(sys.modules, "ddgs", None)   # import raises ImportError
    with pytest.raises(research.ResearchError, match="isn't installed"):
        research._ddgs_text("batteries")


# ---------------------------------------------------------------------------
# The leading wake name ("Friday: ...") is not part of the reply
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("Friday: It is sunny.", "It is sunny."),
    ("friday:  It is sunny.", "It is sunny."),
    ("Friday:It is sunny.", "It is sunny."),
    ("Fridays: not a name", "Fridays: not a name"),
    ("Hello Friday: keep this", "Hello Friday: keep this"),
    ("Friday, keep this comma", "Friday, keep this comma"),
    ("It is sunny.", "It is sunny."),
])
def test_strip_wake_name(text, expected):
    assert local_chat.strip_wake_name(text, "Friday") == expected


def test_no_name_means_nothing_is_stripped():
    assert local_chat.strip_wake_name("Friday: keep", "") == "Friday: keep"


@pytest.fixture
def fake_ollama(monkeypatch, tmp_path):
    monkeypatch.setattr(local_chat, "HISTORY_FILE", tmp_path / "local_history.json")

    def install(content):
        def request(path, body=None, timeout=10):
            if path == "/api/show":
                return {"capabilities": ["completion"]}
            if path == "/api/generate":
                return {"done": True}
            return {"message": {"role": "assistant", "content": content}, "prompt_eval_count": 1, "eval_count": 1}
        monkeypatch.setattr(local_chat, "request", request)
    return install


def test_reply_shown_and_saved_without_the_leading_name(fake_ollama):
    fake_ollama("Friday: It is sunny.")
    turn = local_chat.LocalChat().turn("weather", "sys", "m", name="Friday")
    assert turn.reply == "It is sunny."
    saved = conversations.current()["turns"]
    assert saved[1]["role"] == "assistant" and saved[1]["text"] == "It is sunny."


def test_a_reply_that_is_only_the_name_says_it_cannot_answer(fake_ollama):
    fake_ollama("Friday:   ")
    turn = local_chat.LocalChat().turn("weather", "sys", "m", name="Friday")
    assert turn.reply == "I can't answer that without searching."
