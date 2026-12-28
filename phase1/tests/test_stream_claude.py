"""
Friday speaks the Claude reply while it is written (v0.2.21). With stream_replies on, and the web search mode
"auto" or "off" (never "ask") and a reply that is not Hindi or Hinglish, the live turn asks the SDK for partial
messages. Text deltas of the top-level assistant message are cut into sentences (the same cutter as Local) and
handed to on_sentence as they are written. The fake client here streams like the SDK does; no real Claude runs.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_stream_claude.py
"""

import asyncio
import sys
import threading
from pathlib import Path

import pytest
from claude_agent_sdk import ClaudeAgentOptions

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain   # noqa: E402
import server  # noqa: E402
from brain import Brain   # noqa: E402
from test_listening import env, run, TIMEOUT, FakeBrain   # noqa: E402,F401  (the shared fixture)
from test_stream_speech import _local_speech, _handle, _wait   # noqa: E402


# ---------------------------------------------------------------------------
# A fake SDK stream: StreamEvent and AssistantMessage are matched by class name, as Brain does
# ---------------------------------------------------------------------------
class StreamEvent:
    def __init__(self, event, parent_tool_use_id=None):
        self.event = event
        self.parent_tool_use_id = parent_tool_use_id


class AssistantMessage:
    def __init__(self, content=(), parent_tool_use_id=None):
        self.content = list(content)
        self.parent_tool_use_id = parent_tool_use_id


class ResultMessage:
    def __init__(self, result, is_error=False, session_id="sid-1"):
        self.result = result
        self.is_error = is_error
        self.session_id = session_id


def text_message(chunks):
    """One top-level assistant message that is only text, streamed in the given deltas."""
    out = [StreamEvent({"type": "message_start", "message": {}}),
           StreamEvent({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}})]
    out += [StreamEvent({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": c}})
            for c in chunks]
    out += [StreamEvent({"type": "content_block_stop", "index": 0}),
            StreamEvent({"type": "message_stop"}),
            AssistantMessage(content=[])]
    return out


def tool_then_text(preamble):
    """A message with a preamble and then a WebSearch tool call (the tool input is streamed too, and is never spoken)."""
    out = [StreamEvent({"type": "message_start", "message": {}}),
           StreamEvent({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
           StreamEvent({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": preamble}}),
           StreamEvent({"type": "content_block_stop", "index": 0}),
           StreamEvent({"type": "content_block_start", "index": 1,
                        "content_block": {"type": "tool_use", "id": "t1", "name": "WebSearch", "input": {}}}),
           StreamEvent({"type": "content_block_delta", "index": 1,
                        "delta": {"type": "input_json_delta", "partial_json": "{\"query\": \"secret words\"}"}}),
           StreamEvent({"type": "content_block_stop", "index": 1}),
           StreamEvent({"type": "message_stop"}),
           AssistantMessage(content=[], parent_tool_use_id=None)]
    return out


def subagent_text(text):
    """Text of a sub-agent: it must never be spoken."""
    return [StreamEvent({"type": "message_start", "message": {}}),
            StreamEvent({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": text}}),
            StreamEvent({"type": "message_stop"}, parent_tool_use_id="task-1"),
            AssistantMessage(content=[], parent_tool_use_id="task-1")]


class StreamingClient:
    """script(query number) returns the messages of one query. A callable item runs in place (a hook)."""

    def __init__(self, options, log, script):
        self.options = options
        self.log = log
        self.script = script
        self.prompts = []

    async def connect(self):
        self.log.append(("connect", self.options))

    async def query(self, prompt):
        self.prompts.append(prompt)

    async def interrupt(self):
        self.log.append(("interrupt",))

    async def receive_response(self):
        for item in self.script(len(self.prompts)):
            if callable(item):
                item()
                continue
            if type(item).__name__ == "ResultMessage":
                self.log.append(("result",))
            yield item

    async def disconnect(self):
        self.log.append(("disconnect",))


def make_brain(tmp_path, log, script, web_mode="off"):
    return Brain(system_prompt="SYS", cwd=tmp_path, session_file=tmp_path / "s.json", web_mode=web_mode,
                 client_factory=lambda options: StreamingClient(options, log, script))


def connects(log):
    return [entry[1] for entry in log if entry[0] == "connect"]


def sentence_recorder(log=None):
    spoken = [] if log is None else log

    def on_sentence(text):
        spoken.append(text)
    return spoken, on_sentence


# ---------------------------------------------------------------------------
# Options: partial messages only when streaming and the web mode allows it
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("web_mode, text, with_callback, expected", [
    ("off", "what time is it", True, True),
    ("auto", "what time is it", True, True),
    ("ask", "what time is it", True, False),         # ask mode: Claude may need to ask first
    ("off", "what time is it", False, False),         # no callback: a one-off, background or research turn
    ("auto", "मुझे समय बताओ", True, False),           # Hindi: never streamed
])
def test_partial_messages_requested_only_when_streaming_and_web_allows(tmp_path, web_mode, text, with_callback,
                                                                        expected):
    log = []
    spoken, on_sentence = sentence_recorder()
    b = make_brain(tmp_path, log, lambda n: text_message(["Plain answer here."]) + [ResultMessage("Plain answer here.")],
                   web_mode=web_mode)
    b.ask(text, search="ask", on_sentence=on_sentence if with_callback else None)
    options = connects(log)[0]
    assert isinstance(options, ClaudeAgentOptions)
    assert options.include_partial_messages is expected
    assert (len(spoken) > 0) is (expected and with_callback)


def test_setting_off_options_are_as_today(tmp_path):
    log = []
    b = make_brain(tmp_path, log, lambda n: [ResultMessage("Fine.")], web_mode="off")
    assert b.ask("hello") == "Fine."
    options = connects(log)[0]
    assert options.include_partial_messages is False
    assert options.setting_sources == []
    assert options.permission_mode == "default"
    assert options.system_prompt == {"type": "custom", "prompt": "SYS", "snapshot": False}
    assert b.streamed_chars == 0


# ---------------------------------------------------------------------------
# Sentences: text deltas of the top-level message, before the result
# ---------------------------------------------------------------------------
def test_sentences_arrive_before_the_result_message(tmp_path):
    log = []
    spoken, on_sentence = sentence_recorder()
    script = lambda n: (text_message(["First sentence ", "here. Second ", "one is last."])
                        + [ResultMessage("First sentence here. Second one is last.")])
    b = make_brain(tmp_path, log, script, web_mode="auto")
    reply = b.ask("tell me", search="ask", on_sentence=lambda s: (on_sentence(s), log.append(("sentence", s))))
    assert reply == "First sentence here. Second one is last."
    assert spoken == ["First sentence here.", "Second one is last."]
    assert log.index(("sentence", "First sentence here.")) < log.index(("result",))
    assert b.streamed_chars == len("First sentence here. Second one is last.")


def test_sub_agent_text_is_never_spoken(tmp_path):
    spoken, on_sentence = sentence_recorder()
    script = lambda n: (subagent_text("Secret from a sub-agent. ")
                        + text_message(["Only the answer."]) + [ResultMessage("Only the answer.")])
    b = make_brain(tmp_path, [], script, web_mode="auto")
    assert b.ask("q", search="ask", on_sentence=on_sentence) == "Only the answer."
    assert spoken == ["Only the answer."]


def test_tool_use_between_two_messages_does_not_lose_the_answer(tmp_path):
    spoken, on_sentence = sentence_recorder()
    script = lambda n: (tool_then_text("Let me look that up. ")
                        + text_message(["The answer ", "is 42. "])
                        + [ResultMessage("The answer is 42.")])
    b = make_brain(tmp_path, [], script, web_mode="auto")
    reply = b.ask("what is the answer", search="allow", on_sentence=on_sentence)
    assert reply == "The answer is 42."
    assert spoken == ["Let me look that up.", "The answer is 42."]
    assert "secret words" not in " ".join(spoken)            # the tool input is never spoken
    assert b.streamed_chars == len("The answer is 42.")     # counted against the last message only


def test_result_that_does_not_start_with_the_spoken_text_reports_none(tmp_path):
    spoken, on_sentence = sentence_recorder()
    script = lambda n: text_message(["Spoken start here. ", "Last one."]) + [ResultMessage("Tidied. Last one.")]
    b = make_brain(tmp_path, [], script, web_mode="off")
    assert b.ask("q", search="deny", on_sentence=on_sentence) == "Tidied. Last one."
    assert b.streamed_chars is None                          # the server then speaks the sentences not yet said


# ---------------------------------------------------------------------------
# Stop and talk-over
# ---------------------------------------------------------------------------
def test_stop_interrupts_and_the_next_question_still_works(tmp_path):
    log = []
    spoken = []
    cancel = threading.Event()

    def on_sentence(text):
        spoken.append(text)
        cancel.set()                                         # the owner talks over after the first sentence

    script = lambda n: (text_message(["First one. ", "Second one. ", "Third one. "])
                        + [ResultMessage("First one. Second one. Third one.")]) if n == 1 else (
                        text_message(["Next answer here."]) + [ResultMessage("Next answer here.")])
    b = make_brain(tmp_path, log, script, web_mode="off")
    b.ask("first", search="deny", on_sentence=on_sentence, cancel=cancel)
    assert spoken == ["First one."]
    assert [entry for entry in log if entry == ("interrupt",)] == [("interrupt",)]

    spoken2, on_sentence2 = sentence_recorder()
    assert b.ask("next", search="deny", on_sentence=on_sentence2, cancel=threading.Event()) == "Next answer here."
    assert spoken2 == ["Next answer here."]
    assert len(connects(log)) == 1                           # the client stayed usable: no reconnect


def test_a_cancel_before_any_sentence_speaks_nothing(tmp_path):
    cancel = threading.Event()
    cancel.set()
    spoken, on_sentence = sentence_recorder()
    b = make_brain(tmp_path, [], lambda n: text_message(["Never spoken. Or this."]) + [ResultMessage("Never spoken. Or this.")],
                   web_mode="off")
    b.ask("q", search="deny", on_sentence=on_sentence, cancel=cancel)
    assert spoken == []


# ---------------------------------------------------------------------------
# Modes that never stream
# ---------------------------------------------------------------------------
def test_ask_mode_does_not_stream(tmp_path):
    spoken, on_sentence = sentence_recorder()
    log = []
    b = make_brain(tmp_path, log, lambda n: text_message(["No streaming. Here."]) + [ResultMessage("No streaming. Here.")],
                   web_mode="ask")
    assert b.ask("what time is it", search="ask", on_sentence=on_sentence) == "No streaming. Here."
    assert spoken == []
    assert connects(log)[0].include_partial_messages is False
    assert b.streamed_chars == 0


def test_hinglish_does_not_stream(tmp_path):
    spoken, on_sentence = sentence_recorder()
    log = []
    b = make_brain(tmp_path, log, lambda n: text_message(["Yeh jawab hai."]) + [ResultMessage("Yeh jawab hai.")],
                   web_mode="auto")
    assert b.ask("मुझे बताओ", search="ask", on_sentence=on_sentence) == "Yeh jawab hai."
    assert spoken == []
    assert connects(log)[0].include_partial_messages is False


def test_stream_option_is_part_of_the_client_key(tmp_path):
    log = []
    spoken, on_sentence = sentence_recorder()
    b = make_brain(tmp_path, log, lambda n: text_message(["Streamed. Ok."]) + [ResultMessage("Streamed. Ok.")],
                   web_mode="off")
    b.ask("one", search="deny", on_sentence=on_sentence)
    b.ask("two", search="deny")                              # streaming off: the client reconnects
    options = connects(log)
    assert [o.include_partial_messages for o in options] == [True, False]
    assert options[1].resume == "sid-1"                      # the same conversation is resumed


# ---------------------------------------------------------------------------
# Server: the first sentence reaches the speech maker before brain.ask returns
# ---------------------------------------------------------------------------
class StreamingBrain(FakeBrain):
    def __init__(self):
        super().__init__()
        self.kwargs = []
        self.streamed_chars = 0

    def ask(self, text, context="", search="ask", on_sentence=None, cancel=None):
        self.kwargs.append({"on_sentence": on_sentence, "cancel": cancel})
        return "Hello."


def _claude(env, monkeypatch, stream=True, web="off"):
    spoken, made, events = _local_speech(env, monkeypatch, stream=stream)
    monkeypatch.setattr(server.settings, "engine", lambda: "claude")
    monkeypatch.setattr(server.settings, "web_search", lambda: web)
    return spoken, made, events


def test_first_sentence_reaches_the_speech_maker_before_brain_ask_returns(env, monkeypatch):
    spoken, made, events = _claude(env, monkeypatch)
    seen_before_return = []

    class Streaming(StreamingBrain):
        def ask(self, text, context="", search="ask", on_sentence=None, cancel=None):
            on_sentence("First sentence here.")
            seen_before_return.append(_wait(events["made"].setdefault("First sentence here.", threading.Event())))
            self.streamed_chars = len("First sentence here.")
            return "First sentence here. Second one."

    env.j.brain = Streaming()
    _handle(env)

    assert seen_before_return == [True], "the first sentence must be made while Claude is still writing"
    assert spoken == ["First sentence here.", "Second one."]


def test_setting_off_asks_without_a_sentence_callback(env, monkeypatch):
    _claude(env, monkeypatch, stream=False)
    env.j.brain = StreamingBrain()
    _handle(env)
    assert env.j.brain.kwargs and env.j.brain.kwargs[0]["on_sentence"] is None


@pytest.mark.parametrize("web", ["ask"])
def test_web_ask_mode_asks_without_a_sentence_callback(env, monkeypatch, web):
    _claude(env, monkeypatch, web=web)
    env.j.brain = StreamingBrain()
    _handle(env)
    assert env.j.brain.kwargs and env.j.brain.kwargs[0]["on_sentence"] is None


def test_stop_during_a_claude_reply_says_stopped_and_does_not_mark_claude_down(env, monkeypatch):
    spoken, made, events = _claude(env, monkeypatch)

    class Stopping(StreamingBrain):
        def ask(self, text, context="", search="ask", on_sentence=None, cancel=None):
            asyncio.run_coroutine_threadsafe(env.j.cancel(), env.j.loop).result(TIMEOUT)   # the Stop button
            _wait(cancel)
            self.streamed_chars = 0
            return brain.SORRY                        # what an interrupted query comes back as

    env.j.brain = Stopping()
    _handle(env)

    said = [row["text"] for row in env.j.history if row.get("who") == "friday"]
    assert said[-1] == "Stopped."
    assert env.j.claude_down is False
    assert spoken == []
    assert env.j.busy is False and env.j.state == "idle"
