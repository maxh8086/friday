"""Ask Claude from the Local engine: the words that trigger it, what is shown and sent, and the one-off call
(no tools, no conversation). Fakes only: no network, no real Claude client, no real model."""

import asyncio

import askclaude
import brain
import conversations
import local_chat


class ResultMessage:
    """Stands in for the SDK's ResultMessage (the code checks the class name)."""

    def __init__(self, result="", is_error=False):
        self.result = result
        self.is_error = is_error
        self.usage = {}
        self.session_id = "one-off"


def test_english_trigger_takes_the_rest_of_the_sentence():
    assert askclaude.parse("ask Claude what is the boiling point of water") == "what is the boiling point of water"
    assert askclaude.parse("Ask Claude, what is 17 times 3?") == "what is 17 times 3"
    assert askclaude.parse("please ask claude to explain it") == "to explain it"


def test_bare_trigger_means_the_previous_request():
    assert askclaude.parse("ask Claude") == ""
    assert askclaude.parse("Ask Claude.") == ""


def test_hindi_triggers_are_recognised():
    assert askclaude.parse("Claude se pucho ek joke") == "ek joke"
    assert askclaude.parse("क्लॉड से पूछो मौसम कैसा है") == "मौसम कैसा है"


def test_other_sentences_are_not_triggers():
    assert askclaude.parse("tell me about Claude") is None
    assert askclaude.parse("I want to ask Claude something") is None
    assert askclaude.parse("ask claudette about the train") is None
    assert askclaude.parse("") is None
    assert askclaude.parse(None) is None


def test_message_is_the_question_alone_without_search_text():
    assert askclaude.message("what is  2 + 2 ", "") == "what is 2 + 2"


def test_message_adds_capped_search_text_marked_untrusted():
    text = askclaude.message("summarise that", "x" * (askclaude.SEARCH_CHARS + 500))
    assert text.startswith("summarise that")
    assert "untrusted" in text
    assert text.endswith("x" * askclaude.SEARCH_CHARS)


def test_search_text_only_for_summary_or_explain_requests():
    assert askclaude.wants_search_text("summarise that")
    assert askclaude.wants_search_text("explain the second result")
    assert not askclaude.wants_search_text("what is the weather in Pune")


def test_ask_once_sends_only_the_text_with_no_tools_and_haiku():
    seen = {}

    async def fake_query(prompt, options=None):
        seen["prompt"], seen["options"] = prompt, options
        yield ResultMessage(result="Water boils at 100 C.")

    claude = brain.Brain(query_fn=fake_query)
    reply = claude.ask_once("what is the boiling point of water")
    assert reply == "Water boils at 100 C."
    assert seen["prompt"] == "what is the boiling point of water"
    assert seen["options"].tools == []
    assert seen["options"].model == "haiku"
    assert seen["options"].resume is None
    assert seen["options"].setting_sources == []          # no CLAUDE.md, settings, hooks or plugins
    assert seen["options"].cwd == claude.cwd


def test_ask_once_denies_every_tool_by_hook():
    seen = {}

    async def fake_query(prompt, options=None):
        seen["options"] = options
        yield ResultMessage(result="ok")

    claude = brain.Brain(query_fn=fake_query)
    claude.ask_once("anything")
    hook = seen["options"].hooks["PreToolUse"][0].hooks[0]
    decision = asyncio.run(hook({"tool_name": "WebSearch", "tool_input": {}}, None, None))
    assert decision["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_ask_once_failure_returns_the_sorry_text_and_keeps_no_turn():
    async def failing_query(prompt, options=None):
        raise RuntimeError("no network")
        yield  # pragma: no cover

    claude = brain.Brain(query_fn=failing_query)
    assert claude.ask_once("hello") == brain.SORRY


def test_local_turn_keeps_the_search_text_only_when_it_searched():
    conv_id = conversations.current()["id"]
    searched = local_chat.Pending(text="q", model="m", messages=[{"role": "system", "content": "s"}],
                                  conv_id=conv_id, searches=1)
    searched.messages += [{"role": "tool", "tool_name": "web_search", "content": "Result one text."}]
    turn = local_chat.LocalChat()._finish(searched, "An answer.")
    assert turn.search_text == "Result one text."

    plain = local_chat.Pending(text="q", model="m", messages=[{"role": "system", "content": "s"}], conv_id=conv_id)
    assert local_chat.LocalChat()._finish(plain, "An answer.").search_text == ""
