"""Browsing facts stay on this PC: never in a prompt for a search, a cloud model or a closed gate. Made-up data only."""

import time
from datetime import datetime

import pytest

import brain
import browsing_learn
import conversations
import kb_commands
import kb_search
import kb_store
import llama
import local_chat
import private_items
import websearch
from kb_commands import Memory

SAVED = datetime(2027, 1, 3, 10, 0).timestamp()     # shows as "3 Jan"; the Hindi answer says 3/1
MODEL = local_chat.GEMMA if hasattr(local_chat, "GEMMA") else "gemma-test:latest"
LOCAL = "http://127.0.0.1:8080"
TOPIC = "Ravi likes the SVM paper"
CONTEXT = "Where things stand: nothing open"


def parsed(subject, link, obj, s_type="Person", o_type="Project"):
    return {
        "subject": {"name": subject, "type": s_type, "other_names": []},
        "link": link,
        "object": {"name": obj, "type": o_type, "other_names": []},
    }


def browsing_fact(note=TOPIC):
    return kb_store.remember(parsed("Ravi", "likes", "SVM paper"), note, source_kind="browsing", now=SAVED)


class Gate:
    def __init__(self, open_):
        self.open = open_

    def unlocked(self):
        return self.open

    def unlock(self, message):
        return "verified" if self.open else "no"


class Web:
    mode = "auto"


class FakeChat:
    def __init__(self, content="hello back"):
        self.content = content
        self.bodies = []
        self.unloads = []

    def __call__(self, path, body=None, timeout=10):
        if path == "/models/unload":
            self.unloads.append(body["model"])
            return {}
        self.bodies.append((body, timeout))
        return {"choices": [{"message": {"role": "assistant", "content": self.content}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4}}


@pytest.fixture
def fake(monkeypatch, tmp_path):
    fake = FakeChat()
    monkeypatch.setattr(local_chat, "request", fake)
    monkeypatch.setattr(local_chat, "HISTORY_FILE", tmp_path / "local_history.json")
    monkeypatch.setattr(llama, "BASE", LOCAL)
    monkeypatch.setattr(private_items, "GATE", Gate(True))
    return fake


@pytest.fixture
def learned(isolated_conversations):
    """One fact learned from Chrome searches is saved."""
    return browsing_fact()


def system_text(fake):
    body, _ = fake.bodies[-1]
    return body["messages"][0]["content"]


def sent_tools(fake):
    body, _ = fake.bodies[-1]
    return body.get("tools") or []


def ask(text, context=CONTEXT, web=True, **kwargs):
    system = websearch.TOOL_RULES + " You are Friday."
    return local_chat.LocalChat().turn(text, system, MODEL, context=context, web=Web() if web else None, **kwargs)


# --- the sections -------------------------------------------------------------------------------
def test_browsing_facts_have_their_own_heading(isolated_conversations):
    browsing_fact()
    out = kb_search.known_facts("Ravi")
    assert kb_search.BROWSING_HEADER in out
    said_part = out.split(kb_search.BROWSING_HEADER)[0]
    assert "Known facts the user told you" not in out.split(kb_search.BROWSING_HEADER)[1].split("\n\n")[0]
    assert TOPIC not in said_part
    assert kb_search.known_facts("Ravi", browsing=False) == ""


def test_source_wording(isolated_conversations, monkeypatch):
    fact = browsing_fact()
    book = Memory(lambda *a, **k: None, lambda: MODEL, now=lambda: SAVED)
    monkeypatch.setattr(Memory, "_recent_now", lambda self: [fact.id], raising=False)
    monkeypatch.setattr(Memory, "_private_open", lambda self: True, raising=False)
    assert book.handle("how do you know that") == "I picked it up from your Chrome searches on 3 Jan."


def test_claude_and_chatgpt_get_no_browsed_turn():
    turns = [{"role": "user", "text": "what is new", "private": True, "browsed": True},
             {"role": "assistant", "text": TOPIC, "private": True, "browsed": True}]
    assert brain.catch_up(turns, 0) == ""


# --- the prompt ---------------------------------------------------------------------------------
def test_browsing_topic_in_prompt_means_no_web_tool_and_no_ask_claude(fake, learned, isolated_conversations):
    context = kb_search.known_facts("Ravi", browsing=True)
    assert kb_search.BROWSING_HEADER in context
    turn = ask("what should I read about Ravi", context=context, can_ask_claude=True)
    assert sent_tools(fake) == []
    assert websearch.TOOL_RULES not in system_text(fake)
    assert websearch.NO_TOOLS_NOTE in system_text(fake)
    assert turn.private is True
    stored = conversations.current()["turns"][-2:]
    assert all(t.get("private") and t.get("browsed") for t in stored)


def test_without_browsing_material_the_search_tool_is_offered(fake, isolated_conversations):
    ask("what should I read about Ravi", context="")
    assert any(t["function"]["name"] == "web_search" for t in sent_tools(fake))


def test_explicit_search_request_has_no_browsing_material(fake, learned, isolated_conversations):
    context = kb_search.known_facts("Ravi", browsing=True)
    ask("search the web for Ravi's SVM paper", context=context)
    assert kb_search.has_browsing(system_text(fake)) is False
    assert TOPIC not in system_text(fake)
    assert any(t["function"]["name"] == "web_search" for t in sent_tools(fake))


def test_explicit_search_request_drops_browsed_history(fake, learned, isolated_conversations, monkeypatch):
    conversations.append({"role": "user", "text": TOPIC, "private": True, "browsed": True})
    conversations.append({"role": "assistant", "text": "noted", "private": True, "browsed": True})
    ask("latest news on Ravi", context="")
    assert all(TOPIC not in m["content"] for m in fake.bodies[-1][0]["messages"])


def test_later_turn_with_browsed_history_cannot_search(fake, learned, isolated_conversations):
    ask("what should I read about Ravi", context=kb_search.known_facts("Ravi", browsing=True))
    ask("and what else")
    assert sent_tools(fake) == []
    assert websearch.TOOL_RULES not in system_text(fake)
    assert all(t.get("browsed") for t in conversations.current()["turns"][-2:])


def test_locked_gate_leaves_topic_out_silently(fake, isolated_conversations, monkeypatch):
    browsing_fact()
    monkeypatch.setattr(private_items, "GATE", Gate(False))
    assert local_chat._private_facts_present("Ravi") is False
    context = kb_search.known_facts("Ravi", open_only=True)
    assert kb_search.BROWSING_HEADER not in context
    turn = ask("what should I read about Ravi", context=context)
    assert turn.reply == "hello back"
    assert not any(t.get("browsed") for t in conversations.current()["turns"])


def test_remote_model_server_gets_no_browsing_material(fake, learned, isolated_conversations, monkeypatch):
    monkeypatch.setattr(llama, "BASE", "http://10.0.0.5:8080")
    ask("what should I read about Ravi", context=kb_search.known_facts("Ravi", browsing=True))
    assert kb_search.BROWSING_HEADER not in system_text(fake)
    assert TOPIC not in system_text(fake)


def test_model_text_search_call_does_not_run_with_browsing_material(fake, learned, isolated_conversations, monkeypatch):
    fake.content = 'web_search{query: "ravi svm paper"}'

    def no_search(self, *args, **kwargs):
        raise AssertionError("a search ran")

    monkeypatch.setattr(local_chat.LocalChat, "_search", no_search)
    ask("what should I read about Ravi", context=kb_search.known_facts("Ravi", browsing=True))
    assert sent_tools(fake) == []


# --- helpers ------------------------------------------------------------------------------------
def test_has_and_without_browsing_helpers():
    browsing_fact()
    context = kb_search.known_facts("Ravi", browsing=True)
    assert kb_search.has_browsing(context) is True
    assert kb_search.BROWSING_HEADER not in kb_search.without_browsing(context)
    assert kb_search.has_browsing("plain text") is False


def test_turns_after_a_browsing_command_have_no_search_tool(fake, isolated_conversations):
    now = time.time()
    conversations.append({"role": "user", "text": "what have you learned from browsing", "private": True,
                          "browsed": True}, now=now)
    conversations.append({"role": "assistant", "text": "You know Kubernetes.", "private": True, "browsed": True})
    ask("and what else", context="")
    assert sent_tools(fake) == []
    assert websearch.TOOL_RULES not in system_text(fake)


def test_why_and_correct_mark_a_browsing_fact_browsed(isolated_conversations, monkeypatch):
    fact = browsing_fact()
    book = Memory(lambda *a, **k: None, lambda: MODEL, now=lambda: SAVED)
    monkeypatch.setattr(Memory, "_recent_now", lambda self: [fact.id], raising=False)
    monkeypatch.setattr(Memory, "_private_open", lambda self: True, raising=False)
    book.handle("how do you know that")
    assert book.last_browsed is True
    book.last_browsed = False
    book._correct("Ravi now likes the BERT paper a lot", False)
    assert book.last_browsed is True
