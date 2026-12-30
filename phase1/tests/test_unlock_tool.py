"""The local model may call unlock_private_items (v0.2.74): offered only on a personal computer while the gate is
closed and before any web search; a call returns at once with the reason and nothing is stored or logged. The model
is replaced; nothing reaches llama-server, Google or Windows Hello."""

import pytest

import conversations
import local_chat
import private_items


@pytest.fixture
def model(monkeypatch):
    """Replaces local_chat.request. Returns (bodies sent, replies to give in order)."""
    sent, replies = [], []

    def request(path, body=None, timeout=10):
        if path != "/v1/chat/completions":
            return {}
        sent.append(body)
        message = replies.pop(0) if replies else {"content": "ok"}
        return {"choices": [{"message": message}], "usage": {}}

    monkeypatch.setattr(local_chat, "request", request)
    monkeypatch.setattr(local_chat, "supports_tools", lambda name: True)
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: False)
    monkeypatch.setattr(local_chat.LocalChat, "switch_to", lambda self, name: None)
    conversations.create()
    return sent, replies


def names(body):
    return {tool["function"]["name"] for tool in body.get("tools", [])}


def unlock_call(arguments):
    return {"content": "", "tool_calls": [{"id": "c1", "function": {
        "name": "unlock_private_items", "arguments": arguments}}]}


def test_the_tool_is_offered_when_locked_and_allowed(model):
    sent, _ = model
    local_chat.LocalChat().turn("tell me my bank details", "sys", "m", can_unlock=True)
    assert names(sent[0]) == {"unlock_private_items"}


def test_the_tool_is_not_offered_when_not_allowed(model):
    sent, _ = model
    local_chat.LocalChat().turn("tell me my bank details", "sys", "m")
    assert "tools" not in sent[0]


def test_the_tool_is_not_offered_when_the_gate_is_open(model, monkeypatch):
    sent, _ = model
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: True)
    local_chat.LocalChat().turn("tell me my bank details", "sys", "m", can_unlock=True)
    assert "tools" not in sent[0]


def test_the_tool_is_not_offered_after_a_web_search(model):
    sent, replies = model
    replies += [{"content": "", "tool_calls": [{"id": "w1", "function": {
                    "name": "web_search", "arguments": {"query": "rates"}}}]},
                {"content": "Here is the answer."}]
    web = local_chat.Web(mode="auto", search=lambda query: ("found it", []))
    turn = local_chat.LocalChat().turn("latest rates", "sys", "m", web=web, can_unlock=True)
    assert turn.reply == "Here is the answer."
    assert "unlock_private_items" in names(sent[0])
    assert "unlock_private_items" not in names(sent[1])


def test_a_call_returns_the_reason_at_once_with_nothing_stored(model, monkeypatch):
    sent, replies = model
    replies.append(unlock_call({"reason": "user_asked"}))
    before = len(conversations.current()["turns"]) if conversations.current().get("turns") else 0
    turn = local_chat.LocalChat().turn("open my private items", "sys", "m", can_unlock=True)
    assert turn.unlock == "user_asked" and turn.reply is None and turn.pending is None
    assert len(sent) == 1
    after = len(conversations.current()["turns"]) if conversations.current().get("turns") else 0
    assert after == before


def test_a_missing_or_unknown_reason_is_needed_to_answer(model):
    sent, replies = model
    replies.append(unlock_call({}))
    assert local_chat.LocalChat().turn("tell me my bank", "sys", "m", can_unlock=True).unlock == "needed_to_answer"
    replies.append(unlock_call({"reason": "whatever"}))
    assert local_chat.LocalChat().turn("tell me my bank", "sys", "m", can_unlock=True).unlock == "needed_to_answer"


def test_the_tool_definition_is_shared_and_names_both_reasons():
    tool = private_items.UNLOCK_TOOL
    assert tool["function"]["name"] == "unlock_private_items"
    reason = tool["function"]["parameters"]["properties"]["reason"]
    assert reason["enum"] == ["user_asked", "needed_to_answer"]
    assert "user_asked" in tool["function"]["description"]


def test_the_tool_is_not_offered_when_a_waiting_search_is_refused(model):
    """A resumed turn (yes or no to "Should I search?") cannot ask for the unlock: its callers expect a reply."""
    sent, replies = model
    replies += [{"content": "", "tool_calls": [{"id": "w1", "function": {
                    "name": "web_search", "arguments": {"query": "rates"}}}]},
                {"content": "From what I know."}]
    web = local_chat.Web(mode="ask", search=lambda query: ("found it", []))
    chat = local_chat.LocalChat()
    waiting = chat.turn("latest rates", "sys", "m", web=web, can_unlock=True)
    assert chat.resume(waiting.pending, False, web).reply == "From what I know."
    assert "unlock_private_items" not in names(sent[1])
