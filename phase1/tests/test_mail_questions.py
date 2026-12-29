"""
Mail and calendar questions (v0.2.42): the phrasings Friday recognises for its own mail and calendar commands, and the
rule in the assistant's instructions that Friday never guesses about anything it cannot see. No network.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_mail_questions.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import askclaude       # noqa: E402
import calendar_read   # noqa: E402
import mail            # noqa: E402
import talk            # noqa: E402


# ---------------------------------------------------------------------------
# Calendar: "am i free"
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["am i free today", "Am I free today?", "please, am i free today"])
def test_am_i_free_today_is_today(text):
    assert calendar_read.request_kind(text) == "today"


@pytest.mark.parametrize("text", ["am i free tomorrow", "am i free for tomorrow", "am i free yesterday"])
def test_am_i_free_another_day_is_other_day(text):
    assert calendar_read.request_kind(text) == "other_day"


@pytest.mark.parametrize("text", ["am i free to talk about python", "am i free", "am i free for lunch"])
def test_am_i_free_without_a_day_is_not_a_calendar_request(text):
    assert calendar_read.request_kind(text) is None


# ---------------------------------------------------------------------------
# Mail: the latest emails and "what emails did i get" give the same kind as "check my mail"
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", [
    "show my latest emails", "show my latest mails", "show me my latest emails", "what emails did i get",
    "what emails did i get today", "what mails did i get", "mail check karo",
    "Friday, show my latest emails please",
])
def test_these_mail_phrases_are_today(text):
    assert mail.request_kind(text) == "today"


@pytest.mark.parametrize("text", [
    "what emails did i get yesterday", "show my latest emails yesterday", "show my latest mails tomorrow",
])
def test_these_mail_phrases_for_another_day_are_other_day(text):
    assert mail.request_kind(text) == "other_day"


@pytest.mark.parametrize("text", [
    "show my latest emails draft in word", "what emails did i get from the bank last year",
    "mail check karo kaise hota hai",
])
def test_these_mail_phrases_are_not_mail_requests(text):
    assert mail.request_kind(text) is None


# ---------------------------------------------------------------------------
# Grounding: the assistant never guesses about what it cannot see (every connected service)
# ---------------------------------------------------------------------------
GROUNDING = (
    "About the user's mail, calendar, reminders, tasks, remembered facts, files or any connected service, say only "
    "what is given to you here or what a tool returns. If you do not have it, say you do not know, and never guess or "
    "make it up. You cannot see their mail or calendar unless it is given to you here: the app reads them for its own "
    "commands, such as 'check my mail' or 'what's on my calendar today', so name one of those. "
)


def test_grounding_constant_is_the_agreed_text():
    assert askclaude.GROUNDING == GROUNDING


def test_system_prompt_has_grounding_right_after_the_claim_rule():
    prompt = talk.system_prompt("Friday")
    assert "Never claim to have done something you did not. " + GROUNDING + "Do not read long code aloud" in prompt


def test_claude_engine_system_has_grounding():
    assert GROUNDING in askclaude.SYSTEM
