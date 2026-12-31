"""Saving recent information, the tool and the server wiring (Task 4): the local model may call save_to_memory with item
numbers only; code reads the items back and saves on yes. A bare "remember that" never saves the word "that", never
reaches the router or the intent picker, and never sends to Claude. Private and confidential turns stay private on both
sides and are never logged. Fake model only: no llama-server, no Claude, no sound.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_save_server.py
"""

import asyncio
import json
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import conversations    # noqa: E402
import intent           # noqa: E402
import kb_commands      # noqa: E402
import kb_store         # noqa: E402
import local_chat       # noqa: E402
import private_items    # noqa: E402
import router           # noqa: E402
import server           # noqa: E402
from save_items import Item   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_kb_commands import FakeAsk   # noqa: E402

GQ7 = {"subject": {"name": "GQ-7", "type": "Project", "other_names": []}, "link": "note",
       "object": {"name": "Example Labs", "type": "Organisation", "other_names": []}}
WEB_REPLY = "The GQ-7 is made by Example Labs."
SOURCE = "https://example.com/gq7"


def ask(state, text):
    run(state, lambda: asyncio.wait_for(state.j.handle(text, source="typed"), TIMEOUT))


def friday_lines(state):
    return [m["text"] for m in state.sent if m.get("type") == "transcript" and m.get("who") == "friday"]


def tool_reply(numbers=None, raw=None):
    """A chat reply with one save_to_memory call; items are the given raw value or the numbers."""
    items = raw if raw is not None else numbers
    return {"content": "", "tool_calls": [{"id": "s1", "function": {
        "name": "save_to_memory", "arguments": {"items": items}}}]}


def text_reply(text):
    return {"content": text}


@pytest.fixture
def chat(monkeypatch):
    """The local model: replies are queued; every chat request is recorded (body)."""
    sent, replies = [], []

    def request(path, body=None, timeout=10):
        if path != "/v1/chat/completions":
            return {}
        sent.append(body)
        message = replies.pop(0) if replies else {"content": ""}
        return {"choices": [{"message": message}], "usage": {}}

    monkeypatch.setattr(local_chat, "request", request)
    monkeypatch.setattr(local_chat, "supports_tools", lambda name: True)
    monkeypatch.setattr(local_chat.LocalChat, "switch_to", lambda self, name: None)
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: False)
    conversations.create()
    return sent, replies


def names(body):
    return {tool["function"]["name"] for tool in body.get("tools", [])}


def turns():
    return conversations.current().get("turns") or []


def seed_web_exchange():
    """A search question and its answer, as a finished exchange in the current conversation."""
    conversations.append({"role": "user", "text": "search who makes the GQ-7 sensor", "engine": "local", "model": "m"})
    conversations.append({"role": "assistant", "text": WEB_REPLY, "engine": "local", "model": "m",
                          "searched": True, "sources": [SOURCE], "private": False})


@pytest.fixture
def facts(env, monkeypatch):
    """The memory's own fake model (the filing call). Returns it so tests can read its calls."""
    fake = FakeAsk(GQ7)
    env.j.memory_book = kb_commands.Memory(fake, lambda: "test-model")
    return fake


@pytest.fixture
def no_cloud(env, monkeypatch):
    """Any Claude send, or any router or intent-picker call, fails the test."""
    def refuse(*args, **kwargs):
        raise AssertionError("the save path reached Claude, the router or the intent picker")
    monkeypatch.setattr(server.Friday, "_ask_claude", refuse)
    monkeypatch.setattr(server.Friday, "_prepare_claude_send", refuse)
    monkeypatch.setattr(router, "route", refuse)
    monkeypatch.setattr(intent, "pick", refuse)
    return refuse


# ---------------------------------------------------------------------------
# local_chat: the tool, the numbered list, the returned Turn
# ---------------------------------------------------------------------------
def test_the_save_tool_is_offered_with_the_numbered_list_only(chat):
    sent, replies = chat
    replies.append(tool_reply([1]))
    items = [Item("web", "The GQ-7 is made by Example Labs.", (SOURCE,)), Item("said", "my order arrives Monday", ())]
    turn = local_chat.LocalChat().turn("save what we found", "sys", "m", save_items=items)
    assert names(sent[0]) == {"save_to_memory"}
    system = sent[0]["messages"][0]["content"]
    assert "1. The GQ-7 is made by Example Labs." in system and "2. my order arrives Monday" in system
    assert turn.save == (1,)


def test_the_save_tool_is_not_offered_without_items(chat):
    sent, replies = chat
    replies.append(text_reply("ok"))
    local_chat.LocalChat().turn("save what we found", "sys", "m", save_items=[])
    assert "save_to_memory" not in names(sent[0])


def test_the_save_tool_is_not_offered_with_web_search_or_claude(chat):
    sent, replies = chat
    replies.append(tool_reply([1]))
    web = local_chat.Web(mode="auto", search=lambda query: ("found", []))
    local_chat.LocalChat().turn("save what we found", "sys", "m", web=web, can_unlock=True, can_ask_claude=True,
                                save_items=[Item("said", "my order arrives Monday", ())])
    assert names(sent[0]) == {"save_to_memory"}


@pytest.mark.parametrize("raw, expected", [
    ([2], (2,)),
    ([1, 1, 2], (1, 2)),                    # repeats dropped
    ([0, 9, 1], (1,)),                      # 0 and out of range dropped
    (["1", "two", None, True, 2.0], ()),    # text, booleans and floats are not numbers
    ([1, 2, 3, 1], (1, 2, 3)),
])
def test_only_valid_unique_numbers_are_kept(chat, raw, expected):
    _, replies = chat
    replies.append(tool_reply(raw=raw))
    items = [Item("said", f"fact {n}", ()) for n in range(1, 5)]
    turn = local_chat.LocalChat().turn("save these", "sys", "m", save_items=items)
    assert turn.save == expected
    assert turn.reply is None and turn.pending is None


def test_at_most_three_numbers_are_kept(chat):
    _, replies = chat
    replies.append(tool_reply([1, 2, 3, 4]))
    items = [Item("said", f"fact {n}", ()) for n in range(1, 6)]
    assert local_chat.LocalChat().turn("save these", "sys", "m", save_items=items).save == (1, 2, 3)


def test_a_text_answer_is_no_call_and_its_words_are_not_a_reply(chat):
    _, replies = chat
    replies.append(text_reply("Saved. It is in your memory now."))
    turn = local_chat.LocalChat().turn("save what we found", "sys", "m",
                                       save_items=[Item("said", "fact", ())])
    assert turn.save == () and turn.reply is None


def test_the_save_turn_stores_nothing_in_the_conversation(chat):
    _, replies = chat
    replies.append(tool_reply([1]))
    before = len(turns())
    local_chat.LocalChat().turn("save what we found", "sys", "m", save_items=[Item("said", "fact", ())])
    assert len(turns()) == before


def test_limits_point_at_the_tool_and_never_say_saved():
    assert "save_to_memory" in local_chat.LIMITS
    assert "Never say or imply that you saved" in local_chat.LIMITS


# ---------------------------------------------------------------------------
# server: the save path (handle)
# ---------------------------------------------------------------------------
def test_a_searched_reply_is_read_back_then_yes_saves_one_web_fact(env, chat, facts, no_cloud):
    _, replies = chat
    seed_web_exchange()
    replies.append(tool_reply([1]))
    ask(env, "save what we found about the sensor")
    assert friday_lines(env)[-1].startswith("Save this? The GQ-7 is made by Example Labs. Source: example.com.")
    assert kb_store.search("GQ-7") == []
    ask(env, "yes")
    assert friday_lines(env)[-1] == "Saved under GQ-7."
    fact = kb_store.search("GQ-7")[0]
    assert fact.source_kind == "web" and fact.private is False
    assert kb_store.source_ref(fact.id) == SOURCE


def test_the_save_request_offers_only_the_save_tool_and_no_search(env, chat, facts, no_cloud, monkeypatch):
    sent, replies = chat
    seed_web_exchange()
    replies.append(tool_reply([1]))
    monkeypatch.setattr(server.settings, "web_search", lambda: "auto")
    ask(env, "save what we found about the sensor")
    assert names(sent[0]) == {"save_to_memory"}


def test_the_save_reply_is_not_streamed_sentence_by_sentence(env, chat, facts, no_cloud, monkeypatch):
    seen = []
    real = local_chat.LocalChat.turn

    def spy(self, *args, **kwargs):
        seen.append(kwargs.get("on_sentence"))
        return real(self, *args, **kwargs)
    monkeypatch.setattr(local_chat.LocalChat, "turn", spy)
    monkeypatch.setattr(server.settings, "stream_replies", lambda: True)
    seed_web_exchange()
    chat[1].append(tool_reply([1]))
    ask(env, "save what we found about the sensor")
    assert seen == [None]


def test_a_bare_remember_that_with_a_text_answer_reads_back_the_newest(env, chat, facts, no_cloud):
    _, replies = chat
    seed_web_exchange()
    replies.append(text_reply("I saved it for you."))       # text, not a call: the fallback proposes the newest item
    ask(env, "remember that")
    line = friday_lines(env)[-1]
    assert line.startswith("Save this? The GQ-7 is made by Example Labs.")
    assert kb_store.search("that") == []
    ask(env, "yes")
    assert friday_lines(env)[-1] == "Saved under GQ-7."


def test_a_bare_remember_that_with_no_usable_call_still_reads_back_the_newest(env, chat, facts, no_cloud):
    _, replies = chat
    seed_web_exchange()
    replies.append(tool_reply([7]))                          # out of range: no usable call
    ask(env, "remember that")
    assert friday_lines(env)[-1].startswith("Save this? The GQ-7 is made by Example Labs.")


def test_a_bare_remember_that_never_sends_to_claude_when_the_model_fails(env, chat, facts, no_cloud, monkeypatch):
    seed_web_exchange()

    def down(self, *args, **kwargs):
        raise local_chat.LocalError("llama-server isn't running. Start llama-server and try again.")
    monkeypatch.setattr(local_chat.LocalChat, "turn", down)
    monkeypatch.setattr(server.settings, "engine", lambda: "claude")
    ask(env, "remember that")
    assert friday_lines(env)[-1].startswith("Save this? The GQ-7 is made by Example Labs.")


def test_a_bare_remember_that_is_not_taken_by_the_router_or_intent(env, chat, facts, no_cloud):
    seed_web_exchange()
    chat[1].append(tool_reply([1]))
    ask(env, "remember that")                                # no_cloud makes router.route and intent.pick fail
    assert friday_lines(env)[-1].startswith("Save this?")


def test_a_save_word_with_nothing_recent_is_an_ordinary_question(env, chat, facts, monkeypatch):
    sent, replies = chat
    replies.append(text_reply("Sure, here is how."))
    monkeypatch.setattr(router, "route", lambda text: None)
    monkeypatch.setattr(intent, "pick", lambda *args: ("skipped", {}))
    ask(env, "remember to buy milk")
    assert len(sent) == 1 and "save_to_memory" not in names(sent[0])
    assert friday_lines(env)[-1] == "Sure, here is how."
    assert facts.calls == []


def test_a_bare_remember_that_with_nothing_recent_gets_the_fixed_line(env, chat, facts, no_cloud):
    sent, _ = chat
    ask(env, "remember that")
    assert friday_lines(env)[-1] == "I have nothing recent to save. Say what I should remember."
    assert kb_store.search("that") == [] and sent == []


def ordinary(monkeypatch):
    """The normal chain is reached: no router answer, no intent pick."""
    monkeypatch.setattr(router, "route", lambda text: None)
    monkeypatch.setattr(intent, "pick", lambda *args: ("skipped", {}))


def test_a_save_with_no_valid_number_is_no_call_and_the_normal_answer_is_given(env, chat, facts, monkeypatch):
    seed_web_exchange()
    sent, replies = chat
    replies += [tool_reply(["two"]), text_reply("Here is the normal answer.")]
    ordinary(monkeypatch)
    ask(env, "save what we found about the sensor")
    assert friday_lines(env)[-1] == "Here is the normal answer."
    assert facts.calls == [] and kb_store.search("GQ-7") == []


def test_a_python_file_question_with_items_present_gets_its_normal_answer(env, chat, facts, monkeypatch):
    seed_web_exchange()
    sent, replies = chat
    replies += [tool_reply([7]), text_reply("Use open('file.txt', 'w') and write to it.")]
    ordinary(monkeypatch)
    ask(env, "how do I save a file in Python?")
    assert friday_lines(env)[-1] == "Use open('file.txt', 'w') and write to it."
    assert "I have nothing recent to save" not in " ".join(friday_lines(env))
    assert kb_store.search("GQ-7") == []


def test_the_money_question_after_a_private_turn_gets_a_normal_answer(env, chat, facts, monkeypatch):
    conversations.append({"role": "user", "text": "check my mail", "engine": "instant", "model": "", "private": True})
    conversations.append({"role": "assistant", "text": "You have two mails.", "engine": "instant", "model": "",
                          "private": True})
    sent, replies = chat
    replies.append(text_reply("Put some money aside each month."))
    ordinary(monkeypatch)
    ask(env, "how do I save money?")
    assert friday_lines(env)[-1] == "Put some money aside each month."
    assert "from mail, calendar or portfolio" not in " ".join(friday_lines(env))


def test_save_that_mail_after_a_private_turn_gets_the_fixed_line(env, chat, facts, no_cloud):
    conversations.append({"role": "user", "text": "check my mail", "engine": "instant", "model": "", "private": True})
    conversations.append({"role": "assistant", "text": "You have two mails.", "engine": "instant", "model": "",
                          "private": True})
    sent, _ = chat
    ask(env, "save that mail")
    assert friday_lines(env)[-1] == "I can't save that from mail, calendar or portfolio."
    assert sent == []


def test_a_save_request_right_after_a_private_turn_with_nothing_else_says_so(env, chat, facts, no_cloud):
    conversations.append({"role": "user", "text": "what is my salary", "engine": "local", "model": "m", "private": True})
    conversations.append({"role": "assistant", "text": "private", "engine": "local", "model": "m", "private": True})
    sent, _ = chat
    ask(env, "save what we found about the sensor")
    assert friday_lines(env)[-1] == "I can't save that from mail, calendar or portfolio."
    assert sent == []


def test_a_bare_phrase_after_a_private_turn_with_nothing_else_says_so(env, chat, facts, no_cloud):
    conversations.append({"role": "user", "text": "what is my salary", "engine": "local", "model": "m", "private": True})
    conversations.append({"role": "assistant", "text": "private", "engine": "local", "model": "m", "private": True})
    ask(env, "remember that")
    assert friday_lines(env)[-1] == "I can't save that from mail, calendar or portfolio."


def test_a_portfolio_change_with_a_note_word_after_a_private_turn_is_not_a_save(env, chat, facts, no_cloud, monkeypatch):
    conversations.append({"role": "user", "text": "what is my salary", "engine": "local", "model": "m", "private": True})
    conversations.append({"role": "assistant", "text": "private", "engine": "local", "model": "m", "private": True})

    def refuse(*args, **kwargs):
        raise AssertionError("a portfolio change went to the save path")
    monkeypatch.setattr(env.j, "_save_reply", refuse)
    ask(env, "note that I have 50 BEL shares")
    assert friday_lines(env)[-1] != "I can't save that from mail, calendar or portfolio."


def test_a_private_turn_is_never_offered_in_the_list(env, chat, facts, no_cloud):
    conversations.append({"role": "user", "text": "my home address is 12 Lake Road", "engine": "local",
                          "model": "m", "private": True})
    conversations.append({"role": "assistant", "text": "Noted.", "engine": "local", "model": "m", "private": True})
    sent, _ = chat
    ask(env, "save what we found about the sensor")
    assert sent == [] and "Lake Road" not in json.dumps(sent)


def test_a_refused_pin_saves_nothing_and_makes_no_model_call_and_is_private_on_both_sides(env, chat, facts,
                                                                                         no_cloud, monkeypatch):
    sent, _ = chat
    logged = []
    monkeypatch.setattr(server.Friday, "log", lambda self, *args, **kwargs: logged.append(args))
    ask(env, "remember my PIN is 4321")
    assert sent == [] and facts.calls == []
    assert kb_store.search("PIN") == []
    last_two = turns()[-2:]
    assert [turn["role"] for turn in last_two] == ["user", "assistant"]
    assert "4321" in last_two[0]["text"] and all(turn.get("private") for turn in last_two)
    assert not any("4321" in str(args) for args in logged)
    assert "4321" not in json.dumps([m for m in env.sent if m.get("type") == "transcript"
                                     and m.get("who") != "you"])


def test_no_log_line_has_the_secret(env, chat, facts, no_cloud, tmp_path):
    ask(env, "remember my PIN is 4321")
    log_file = server.LOG_FILE
    assert not log_file.exists() or "4321" not in log_file.read_text(encoding="utf-8")


def test_a_confidential_said_item_read_back_is_private_on_both_sides(env, chat, facts, no_cloud):
    conversations.append({"role": "user", "text": "my salary is 90000 a month", "engine": "local", "model": "m"})
    conversations.append({"role": "assistant", "text": "Noted.", "engine": "local", "model": "m"})
    chat[1].append(tool_reply([1]))
    ask(env, "save what I said")
    last_two = turns()[-2:]
    assert [turn["role"] for turn in last_two] == ["user", "assistant"]
    assert all(turn.get("private") for turn in last_two)
    assert "90000" in last_two[1]["text"]


def test_friday_private_answers_the_open_save_question(env, chat, facts, no_cloud):
    seed_web_exchange()
    chat[1].append(tool_reply([1]))
    ask(env, "save what we found about the sensor")
    assert env.j._answers_yes("private") is True
    assert env.j._yes_text("Friday private") == "private"
    ask(env, "Friday private")
    assert friday_lines(env)[-1] == "Saved under GQ-7."
    fact = kb_store.search("GQ-7")[0]
    assert fact.private is True


def test_answers_yes_passes_save_true_so_private_counts_only_with_a_save_question(env):
    assert env.j._answers_yes("private") is False
    assert env.j._answers_yes("yes") is False


def test_a_refused_item_inside_a_save_request_is_named_and_private_flag_is_set(env, chat, facts, no_cloud):
    conversations.append({"role": "user", "text": "my PIN is 4321", "engine": "local", "model": "m"})
    conversations.append({"role": "assistant", "text": "Noted.", "engine": "local", "model": "m"})
    chat[1].append(tool_reply([1]))
    ask(env, "save what I said")
    assert "4321" not in friday_lines(env)[-1]
    assert kb_store.search("4321") == []


def test_a_save_request_is_never_written_to_the_request_log(env, chat, facts, no_cloud, monkeypatch):
    logged = []
    monkeypatch.setattr(server.Friday, "log", lambda self, *args, **kwargs: logged.append(args))
    seed_web_exchange()
    chat[1].append(tool_reply([1]))
    ask(env, "save what we found about the sensor")
    ask(env, "remember that")
    assert logged == []
