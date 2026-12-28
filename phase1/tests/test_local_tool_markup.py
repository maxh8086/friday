"""
Local replies when no search is offered: the search rules are swapped for a 'not available' note, and
leftover tool-call markup is removed from the reply (local_chat.py, websearch.py). Fake Ollama only.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_local_tool_markup.py
"""

import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import conversations   # noqa: E402
import hindi        # noqa: E402
import local_chat   # noqa: E402
import websearch    # noqa: E402

GEMMA = "m"
MARKUP = '<|tool_call>call:web_search{query:<|"|>weather in Springfield today<|"|>}<tool_call|>'


class Ollama:
    def __init__(self, replies):
        self.replies = list(replies)
        self.bodies = []

    def __call__(self, path, body=None, timeout=10):
        if path == "/api/show":
            return {"capabilities": ["completion", "tools"]}
        if path == "/api/generate":
            return {"done": True}
        self.bodies.append(json.loads(json.dumps(body)))
        return {"message": self.replies.pop(0), "prompt_eval_count": 1, "eval_count": 1}


def say(text):
    return {"role": "assistant", "content": text}


def call(query):
    return {"role": "assistant", "content": "",
            "tool_calls": [{"function": {"name": "web_search", "arguments": {"query": query}}}]}


class Search:
    def __init__(self):
        self.count = 0

    def __call__(self, query):
        self.count += 1
        return "[1] result", ["https://a.example/x"]


@pytest.fixture
def ollama(monkeypatch, tmp_path):
    monkeypatch.setattr(local_chat, "HISTORY_FILE", tmp_path / "h.json")

    def install(replies):
        fake = Ollama(replies)
        monkeypatch.setattr(local_chat, "request", fake)
        return fake
    return install


def system_text(body):
    return body["messages"][0]["content"]


def web(search):
    return local_chat.Web(mode="auto", search=search)


def test_the_search_rules_are_the_note_the_model_sees_while_tools_are_offered():
    note = websearch.local_note(date(2026, 12, 27))
    assert websearch.TOOL_RULES in note
    assert websearch.TOOL_RULES in system_text_of(note)


def system_text_of(note):
    return "sys" + note


def test_rounds_used_up_swap_the_search_rules_for_the_no_tools_note(ollama):
    system = "sys" + websearch.local_note(date(2026, 12, 27))
    fake = ollama([call("a"), call("b"), say("final")])
    local_chat.LocalChat().turn("q", system, GEMMA, web=web(Search()))
    assert websearch.TOOL_RULES in system_text(fake.bodies[0])
    last = system_text(fake.bodies[2])
    assert websearch.TOOL_RULES not in last
    assert websearch.NO_TOOLS_NOTE in last


def test_a_no_answer_swaps_the_search_rules(ollama):
    system = "sys" + websearch.local_note(date(2026, 12, 27))
    fake = ollama([call("weather"), say("From my own knowledge.")])
    chat = local_chat.LocalChat()
    search = Search()
    turn = chat.turn("q", system, GEMMA, web=local_chat.Web(mode="ask", search=search))
    chat.resume(turn.pending, approved=False, web=local_chat.Web(mode="ask", search=search))
    assert search.count == 0
    assert websearch.TOOL_RULES not in system_text(fake.bodies[-1])
    assert websearch.NO_TOOLS_NOTE in system_text(fake.bodies[-1])


def test_a_failed_search_swaps_the_search_rules(ollama):
    system = "sys" + websearch.local_note(date(2026, 12, 27))

    def broken(query):
        raise RuntimeError("offline")
    fake = ollama([call("x"), say("answer")])
    local_chat.LocalChat().turn("q", system, GEMMA, web=local_chat.Web(mode="auto", search=broken))
    assert websearch.NO_TOOLS_NOTE in system_text(fake.bodies[1])


def test_a_hinglish_question_keeps_the_search_rules_while_tools_are_offered(ollama, monkeypatch, tmp_path):
    monkeypatch.setattr(local_chat, "HERE", tmp_path)          # no about_me.txt in this test
    fake = ollama([say("मौसम साफ़ है।")])
    local_chat.LocalChat().turn("आज मौसम कैसा है?", "sys", GEMMA, web=web(Search()))

    system = system_text(fake.bodies[0])
    assert websearch.TOOL_RULES in system
    assert system.endswith(hindi.HINGLISH_RULES)


def test_tool_call_markup_is_removed_from_the_reply_and_history(ollama, tmp_path):
    fake = ollama([say(MARKUP + "Sunny in Springfield.")])
    turn = local_chat.LocalChat().turn("q", "sys", GEMMA)
    assert turn.reply == "Sunny in Springfield."
    saved = conversations.current()["turns"]
    assert saved[1]["text"] == "Sunny in Springfield."


def test_markup_only_reply_says_it_cannot_answer_without_searching(ollama):
    ollama([say(MARKUP)])
    turn = local_chat.LocalChat().turn("q", "sys", GEMMA)
    assert turn.reply == "I can't answer that without searching."


def test_an_empty_reply_is_still_an_error(ollama):
    ollama([say("   ")])
    with pytest.raises(local_chat.LocalError, match="no answer"):
        local_chat.LocalChat().turn("q", "sys", GEMMA)


@pytest.mark.parametrize("text, expected", [
    (MARKUP + "Hello.", "Hello."),
    ("Hi <|im_end|>", "Hi"),
    ("<tool_call|>Done", "Done"),
    ("Plain reply.", "Plain reply."),
])
def test_strip_tool_markup(text, expected):
    assert local_chat.strip_tool_markup(text) == expected
