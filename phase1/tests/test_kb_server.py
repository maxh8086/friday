"""server.py and the memory: the branch order in handle(), the Known facts in the prompts (Local and Claude), and a
broken database still giving an answer. A fake model answers the extraction; no llama-server, no Claude, no sound.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_kb_server.py
"""

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import kb_commands     # noqa: E402
import kb_store        # noqa: E402
import local_chat      # noqa: E402
import router          # noqa: E402
import server          # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_kb_commands import FakeAsk, parsed, RAVI   # noqa: E402

SAVED = datetime(2026, 12, 29, 10, 0).timestamp()


def friday_lines(state):
    return [m["text"] for m in state.sent if m.get("type") == "transcript" and m.get("who") == "friday"]


def ask(state, text):
    run(state, lambda: asyncio.wait_for(state.j.handle(text, source="typed"), TIMEOUT))


def local_turn_reply(text="Local reply."):
    return SimpleNamespace(reply=text, pending=None, sources=[], searches=0, tokens_in=0, tokens_out=0,
                           search_text="", streamed_chars=0)


@pytest.fixture
def local_engine(env, monkeypatch):
    """The Local engine answers. The model's context is recorded in seen['context']; no search is offered."""
    seen = {"context": None, "calls": 0}

    def fake_turn(self, text, system_prompt, model, context="", **kwargs):
        seen["context"] = context
        seen["calls"] += 1
        return local_turn_reply()

    monkeypatch.setattr(server.settings, "engine", lambda: "local")
    monkeypatch.setattr(server.settings, "web_search", lambda: "off")
    monkeypatch.setattr(server.local_chat.LocalChat, "turn", fake_turn)
    return seen


@pytest.fixture
def claude_engine(env, monkeypatch):
    seen = {"context": None, "calls": 0}

    def fake_claude(self, text, context, *args, **kwargs):
        seen["context"] = context
        seen["calls"] += 1
        return "Claude reply.", None, 0

    monkeypatch.setattr(server.settings, "engine", lambda: "claude")
    monkeypatch.setattr(server.settings, "stream_replies", lambda: False)
    monkeypatch.setattr(server.Friday, "_ask_claude", fake_claude)
    return seen


@pytest.fixture
def facts(env):
    """The memory uses a fake model for extraction. Returns the fake, so tests can change its answer."""
    fake = FakeAsk(RAVI)
    env.j.memory_book = kb_commands.Memory(fake, lambda: "test-model")
    return fake


@pytest.fixture
def memory_calls(env, monkeypatch, facts):
    calls = []
    real = env.j.memory_book.handle

    def spy(text):
        calls.append(text)
        return real(text)

    monkeypatch.setattr(env.j.memory_book, "handle", spy)
    return calls


# ---------------------------------------------------------------------------
# The branch order
# ---------------------------------------------------------------------------
def test_a_reminder_stays_a_reminder(env, local_engine, memory_calls):
    ask(env, "remind me to call the bank in 20 minutes")
    ask(env, "yes")
    assert memory_calls == []
    assert any("I'll remind you" in line for line in friday_lines(env))
    assert local_engine["calls"] == 0


def test_remember_to_is_not_memory(env, local_engine, memory_calls, monkeypatch):
    monkeypatch.setattr(router, "route", lambda text: None)
    ask(env, "remember to buy milk")
    assert memory_calls == []
    assert local_engine["calls"] == 1
    assert kb_store.search("milk") == []


def test_a_memory_command_never_reaches_a_model_or_the_router(env, local_engine, facts, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a memory command reached a model or the router")
    monkeypatch.setattr(router, "route", refuse)
    monkeypatch.setattr(server.Friday, "_ask_claude", refuse)
    ask(env, "remember that Ravi helps with the SVM project")
    assert friday_lines(env)[-1] == "Saved: Ravi helps with the SVM project."
    assert local_engine["calls"] == 0
    assert kb_store.search("SVM")[0].note == "Ravi helps with the SVM project"


def test_yes_answers_a_forget_question(env, local_engine, facts):
    ask(env, "remember that Ravi helps with the SVM project")
    ask(env, "forget that about Ravi")
    assert friday_lines(env)[-1].startswith("Forget this?")
    ask(env, "yes")
    assert friday_lines(env)[-1] == "Forgotten."
    assert kb_store.search("SVM") == []
    assert local_engine["calls"] == 0


def test_a_yes_to_a_web_search_question_still_works(env, local_engine, facts, monkeypatch):
    async def answered(asked, answer):
        return "Searched reply.", None, None
    monkeypatch.setattr(server.Friday, "_answer_ask", lambda self, asked, answer: answered(asked, answer))
    env.j._open_ask("latest SVM news", "local", "SVM news")
    ask(env, "yes")
    assert friday_lines(env)[-1] == "Searched reply."
    assert facts.calls == []


def test_closing_the_conversation_drops_a_forget_question(env, local_engine, facts):
    ask(env, "remember that Ravi helps with the SVM project")
    ask(env, "forget that about Ravi")
    ask(env, "close the conversation")
    ask(env, "yes")
    assert kb_store.search("SVM")
    assert "Forgotten." not in friday_lines(env)


# ---------------------------------------------------------------------------
# Known facts in the prompts
# ---------------------------------------------------------------------------
def test_known_facts_reach_the_local_prompt(env, local_engine):
    kb_store.remember(RAVI, "Ravi helps with the SVM project.", now=SAVED)
    ask(env, "what is the status of the SVM project?")
    context = local_engine["context"]
    assert "Known facts the user told you" in context
    assert "- Ravi helps with the SVM project. (saved 29 Dec)" in context


def test_nothing_is_added_when_no_fact_is_relevant(env, local_engine):
    ask(env, "what is the status of the SVM project?")
    assert "Known facts" not in (local_engine["context"] or "")


def save_open_and_mail_facts():
    kb_store.remember(RAVI, "Priya helps with the SVM project.", now=SAVED)
    kb_store.remember(parsed("Sam", "note", "SVM project", o_type="Topic"),
                      "Sam sent the mail about the SVM project.", source_kind="mail", now=SAVED)


def open_private_items(monkeypatch):
    """The private items gate is open for this test (no Windows Hello prompt, no lock check)."""
    import time
    import private_items
    monkeypatch.setattr(private_items.GATE, "_until", time.time() + 300)
    monkeypatch.setattr(private_items.GATE, "_last", False)
    monkeypatch.setattr(private_items.GATE, "_screen_locked", lambda: False)
    monkeypatch.setattr(private_items.GATE, "on_change", None)


def test_private_facts_reach_the_local_prompt_while_unlocked(env, local_engine, monkeypatch):
    open_private_items(monkeypatch)
    save_open_and_mail_facts()
    ask(env, "what is the status of the SVM project?")
    assert "Sam sent the mail about the SVM project." in local_engine["context"]
    assert "Priya helps with the SVM project." in local_engine["context"]


def test_private_facts_stay_out_of_the_local_prompt_while_locked(env, local_engine, monkeypatch):
    import private_items
    monkeypatch.setattr(private_items.GATE, "_until", 0.0)          # closed
    monkeypatch.setattr(private_items.GATE, "_last", False)
    monkeypatch.setattr(private_items.GATE, "on_change", None)
    save_open_and_mail_facts()
    ask(env, "what is the status of the SVM project?")
    assert "Sam sent the mail about the SVM project." not in local_engine["context"]
    assert "Priya helps with the SVM project." in local_engine["context"]


def test_private_facts_never_reach_claude(env, local_engine, monkeypatch):
    # local first (the user's decision): with Claude selected the local model is the first hop, and its context
    # holds open facts only; Claude gets a question only after a yes
    monkeypatch.setattr(server.settings, "engine", lambda: "claude")
    save_open_and_mail_facts()
    ask(env, "what is the status of the SVM project?")
    context = local_engine["context"]
    assert "Priya helps with the SVM project." in context
    assert "Sam sent the mail" not in context


def test_a_broken_database_still_answers(env, local_engine, tmp_path, monkeypatch):
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    monkeypatch.setattr(kb_store, "PATH", blocker / "memory.db")
    ask(env, "what is the status of the SVM project?")
    assert friday_lines(env)[-1] == "Local reply."
    assert "Known facts" not in local_engine["context"]


def test_a_broken_database_still_answers_local_first(env, local_engine, tmp_path, monkeypatch):
    # local first (the user's decision): the local model still answers when the fact store is broken
    monkeypatch.setattr(server.settings, "engine", lambda: "claude")
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    monkeypatch.setattr(kb_store, "PATH", blocker / "memory.db")
    ask(env, "what is the status of the SVM project?")
    assert friday_lines(env)[-1] == "Local reply."


# ----- found in review -----------------------------------------------------------
@pytest.mark.parametrize("heard", ["yes", "Yes.", "haan", "हाँ"])
def test_a_spoken_yes_is_not_taken_for_an_echo_of_the_question(env, local_engine, facts, monkeypatch, heard):
    """The question ends "Say yes or no": a short follow-up made of the reply's own words was dropped as an echo."""
    ask(env, "remember that Ravi is helping me with SVM")
    ask(env, "forget about Ravi")
    question = friday_lines(env)[-1]
    monkeypatch.setattr(env.j, "recent_spoken", lambda: question + " हाँ या नहीं कहो।")

    run(env, lambda: asyncio.wait_for(env.j._followup_heard(heard), TIMEOUT))

    assert kb_store.search("Ravi") == []


@pytest.mark.parametrize("said", ["that's wrong, it's Priya", "no, actually Priya", "गलत है, वो प्रिया है"])
def test_a_correction_that_is_only_a_fragment_asks_for_the_whole_sentence(env, local_engine, facts, said):
    """A fact is the user's own words: "it's Priya" on its own would mean nothing later."""
    ask(env, "remember that Ravi is helping me with SVM")

    ask(env, said)

    assert [f.note for f in kb_store.search("Ravi")] == ["Ravi is helping me with SVM"]
    reply = friday_lines(env)[-1]
    assert "whole" in reply or "पूरा" in reply


def test_a_correction_said_in_full_replaces_the_fact(env, local_engine, facts):
    ask(env, "remember that Ravi is helping me with SVM")
    facts.fact = parsed("Priya", "helps_with", "SVM project")

    ask(env, "that's wrong, Priya is helping me with SVM")

    assert [f.note for f in kb_store.search("SVM")] == ["Priya is helping me with SVM"]




# ---------------------------------------------------------------------------
# Calendar facts (M6): never in the Claude context, stored private when a local reply uses one
# ---------------------------------------------------------------------------
import json as _json  # noqa: E402
import time as _time  # noqa: E402

CAL_TITLE = "Confidential Lantern review"
CAL_GUEST = "Quill Harbour"


def save_calendar_event():
    from test_kb_calendar import ev, g
    start = _time.mktime((2027, 3, 4, 10, 0, 0, 0, 0, -1))
    kb_store.apply_calendar([ev("lantern-1", CAL_TITLE, start, start + 3600,
                                [g("quill@example.com", CAL_GUEST)])],
                            start - 86400, start + 86400, start - 3600)


def test_claude_context_has_no_calendar_text(env):
    save_calendar_event()
    text = f"What is on {CAL_GUEST}'s calendar with {CAL_TITLE}?"
    assert CAL_TITLE not in env.j._context_for(text, open_only=True)
    assert CAL_GUEST not in env.j._context_for(text, open_only=True)
    assert CAL_GUEST in env.j._context_for(text, open_only=False)


def test_local_reply_using_a_calendar_fact_is_stored_private(env, monkeypatch):
    import brain
    import conversations
    open_private_items(monkeypatch)
    save_calendar_event()
    seen = {"calendar": False}

    def model(path, body=None, timeout=10):
        # the real Local turn runs; only the model call is faked. Its reply names the event when the prompt has it.
        seen["calendar"] = "From the user's calendar" in _json.dumps(body)
        content = f"{CAL_GUEST} is in {CAL_TITLE}." if seen["calendar"] else "No calendar facts."
        return {"choices": [{"message": {"role": "assistant", "content": content}}], "usage": {}}
    monkeypatch.setattr(server.settings, "engine", lambda: "local")
    monkeypatch.setattr(server.settings, "web_search", lambda: "off")
    monkeypatch.setattr(server.settings, "stream_replies", lambda: False)
    monkeypatch.setattr(local_chat, "request", model)
    ask(env, f"what is {CAL_GUEST} doing?")
    assert seen["calendar"] is True
    turns = conversations.current()["turns"]
    friday_turns = [t for t in turns if t.get("role") != "user"]
    assert friday_turns and CAL_TITLE in friday_turns[-1]["text"]
    assert friday_turns[-1]["private"] is True
    assert CAL_TITLE not in brain.catch_up(turns, 0)


def test_what_did_you_want_to_ask_me_is_answered_by_the_memory(env, local_engine, facts):
    ask(env, "what did you want to ask me")
    assert friday_lines(env)[-1] == "I have nothing to ask you."
    assert local_engine["calls"] == 0


def test_a_yes_to_a_new_type_question_is_answered_by_the_memory(env, local_engine, facts):
    kb_store.suggest({"kind": "type", "name": "Hobby", "description": "A regular activity done for fun."})
    ask(env, "what did you want to ask me")
    assert friday_lines(env)[-1] == 'Should I add a new kind of thing, "Hobby": A regular activity done for fun? ' \
                                    'Say yes or no.'
    ask(env, "yes")
    assert friday_lines(env)[-1] == "Added."
    assert local_engine["calls"] == 0
