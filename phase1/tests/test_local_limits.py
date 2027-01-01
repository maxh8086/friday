"""
The Local engine is told what it cannot do (v0.2.28). On 2026-12-28 it said it had reset the open tasks; it has no
tool that edits anything. The note goes into the Local prompt only: the Claude engine shares talk.system_prompt and
can edit files.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_local_limits.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import hindi        # noqa: E402
import local_chat   # noqa: E402
import talk         # noqa: E402

FILE_NAMES = ("directives.md", "directives", "vault")   # the model is never given the file, its name or its folder


@pytest.fixture
def systems(monkeypatch):
    """The system prompt of every chat request, in order."""
    seen = []

    def request(path, body=None, timeout=10):
        seen.append(body["messages"][0]["content"])
        return {"choices": [{"message": {"role": "assistant", "content": "Okay."}}], "usage": {}}

    monkeypatch.setattr(local_chat, "request", request)
    return seen


def ask(text, web=None):
    local_chat.LocalChat().turn(text, talk.system_prompt("Friday"), "some-model", "Today is Monday.", web=web,
                                name="Friday")


def test_an_english_question_gets_the_english_limits(systems):
    ask("Reset my open tasks.")

    assert local_chat.LIMITS in systems[0]
    for word in ("delete", "reset", "edit", "send", "create", "cannot"):
        assert word in local_chat.LIMITS
    for name in FILE_NAMES:
        assert name not in local_chat.LIMITS.lower()


def test_a_hindi_question_gets_the_hindi_limits_and_the_rules_stay_last(systems):
    ask("इसे reset कर दो")

    assert hindi.LIMITS in systems[0]
    assert systems[0].endswith(hindi.HINGLISH_RULES)
    for word in ("delete", "reset", "edit", "send", "create", "नहीं कर सकती", "tick off"):
        assert word in hindi.LIMITS
    for name in FILE_NAMES:
        assert name not in hindi.LIMITS.lower()


def test_the_limits_are_there_with_web_search_too(systems):
    ask("Delete the duplicate task.", web=local_chat.Web(mode="ask", search=lambda query: ("", [])))

    assert local_chat.LIMITS in systems[0]


def test_the_claude_engine_prompt_is_not_limited():
    prompt = talk.system_prompt("Friday")

    assert local_chat.LIMITS not in prompt and hindi.LIMITS not in prompt


def test_the_limits_say_the_app_handles_mail_and_calendar_and_nothing_is_made_up():
    english = "You cannot see the user's mail or calendar."
    assert english in local_chat.LIMITS
    for command in ("'check my mail'", "'show my LinkedIn mail'", "'what's on my calendar today'"):
        assert command in local_chat.LIMITS and command in hindi.LIMITS
    assert "never make up a mail or a meeting" in local_chat.LIMITS
    assert "कभी भी कोई मेल या मीटिंग न बनाओ" in hindi.LIMITS
    assert "आप उपयोगकर्ता का मेल या कैलेंडर नहीं देख सकते" in hindi.LIMITS
