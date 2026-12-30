"""
Tests for a Claude that is not signed in: Friday says so (brain.SIGNED_OUT) instead of the generic SORRY.

The SDK reports it as an AssistantMessage with error "authentication_failed" and the CLI text "Not logged in ·
Please run /login", then a ResultMessage with is_error True, and the one-shot query() raises ResultError.
No real Claude runs: the Brain gets fake clients and a fake query function.
"""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain   # noqa: E402
import conversations   # noqa: E402
from brain import Brain   # noqa: E402

CLI_TEXT = "Not logged in · Please run /login"


class ResultMessage:
    """Stands in for claude_agent_sdk.ResultMessage (Brain matches on the class name)."""

    def __init__(self, result, is_error=False, session_id="sid-1"):
        self.result = result
        self.is_error = is_error
        self.session_id = session_id
        self.usage = {}


class AssistantMessage:
    """Stands in for claude_agent_sdk.AssistantMessage (Brain matches on the class name)."""

    def __init__(self, error=None, content=None, parent_tool_use_id=None):
        self.error = error
        self.content = content or []
        self.parent_tool_use_id = parent_tool_use_id


class ResultError(Exception):
    """Stands in for the error the one-shot query() raises when the result is an error."""


def signed_out_messages():
    return [AssistantMessage(error="authentication_failed", content=[]),
            ResultMessage(result=CLI_TEXT, is_error=True)]


class ScriptedClient:
    """A client whose answer to each query is taken from a script: a list of messages, or an exception to raise.
    The script is a list with one entry per query."""

    def __init__(self, script, log):
        self.script = script
        self.log = log
        self.prompts = []

    async def connect(self):
        self.log.append(("connect",))

    async def query(self, prompt):
        self.prompts.append(prompt)

    async def receive_response(self):
        step = self.script.pop(0)
        for message in step["messages"]:
            yield message
        if step.get("raise"):
            raise step["raise"]

    async def disconnect(self):
        self.log.append(("disconnect",))


def conversation_brain(tmp_path, steps):
    log = []
    script = list(steps)
    b = Brain(system_prompt="SYS", cwd=tmp_path, session_file=tmp_path / "s.json",
              client_factory=lambda options: ScriptedClient(script, log))
    return b


def signed_out_step():
    return {"messages": signed_out_messages()}


def raised_signed_out_step():
    return {"messages": [AssistantMessage(error="authentication_failed", content=[])],
            "raise": ResultError(CLI_TEXT)}


def normal_step(text):
    return {"messages": [ResultMessage(result=text, is_error=False, session_id="sid-1")]}


def other_error_step():
    return {"messages": [AssistantMessage(error="rate_limit", content=[]),
                         ResultMessage(result="Rate limited, try later", is_error=True)]}


def stored_text(turns):
    return " | ".join(str(turn.get("text", "")) for turn in turns)


# ---------------------------------------------------------------------------
# brain.failed
# ---------------------------------------------------------------------------

def test_failed_is_true_for_both_failure_replies():
    assert brain.failed(brain.SORRY)
    assert brain.failed(brain.SIGNED_OUT)


def test_failed_is_false_for_an_answer():
    assert not brain.failed("Water boils at 100 C.")
    assert not brain.failed("")


def test_signed_out_text_says_what_to_do():
    assert brain.SIGNED_OUT == "Claude isn't signed in on this computer. Open a terminal, run claude, sign in, then ask me again."


# ---------------------------------------------------------------------------
# Conversation path (ask)
# ---------------------------------------------------------------------------

def test_signed_out_via_returned_result_says_signed_out(tmp_path):
    b = conversation_brain(tmp_path, [signed_out_step()])
    reply = b.ask("what time is it")
    assert reply == brain.SIGNED_OUT
    assert CLI_TEXT not in reply and "/login" not in reply


def test_signed_out_via_raised_error_says_signed_out(tmp_path):
    b = conversation_brain(tmp_path, [raised_signed_out_step()])
    reply = b.ask("what time is it")
    assert reply == brain.SIGNED_OUT
    assert "/login" not in reply


def test_signed_out_reply_is_not_stored(tmp_path):
    b = conversation_brain(tmp_path, [signed_out_step()])
    b.ask("what time is it")
    turns = conversations.current()["turns"]
    assert "/login" not in stored_text(turns)
    assert "Not logged in" not in stored_text(turns)


def test_other_error_still_says_sorry(tmp_path):
    b = conversation_brain(tmp_path, [other_error_step()])
    assert b.ask("what time is it") == brain.SORRY


def test_next_request_after_signed_out_is_normal(tmp_path):
    b = conversation_brain(tmp_path, [signed_out_step(), normal_step("Half past two.")])
    assert b.ask("first") == brain.SIGNED_OUT
    assert b.ask("second") == "Half past two."


def test_next_request_after_raised_signed_out_is_normal(tmp_path):
    b = conversation_brain(tmp_path, [raised_signed_out_step(), normal_step("Fine.")])
    assert b.ask("first") == brain.SIGNED_OUT
    assert b.ask("second") == "Fine."


def test_next_request_after_signed_out_other_error_is_sorry(tmp_path):
    b = conversation_brain(tmp_path, [signed_out_step(), other_error_step()])
    assert b.ask("first") == brain.SIGNED_OUT
    assert b.ask("second") == brain.SORRY


# ---------------------------------------------------------------------------
# One-shot path (ask_once)
# ---------------------------------------------------------------------------

def once_brain(query_fn):
    return Brain(query_fn=query_fn)


def test_ask_once_signed_out_via_returned_result(tmp_path):
    async def fake_query(prompt, options=None):
        for message in signed_out_messages():
            yield message

    assert once_brain(fake_query).ask_once("hello") == brain.SIGNED_OUT


def test_ask_once_signed_out_via_raised_error(tmp_path):
    async def fake_query(prompt, options=None):
        yield AssistantMessage(error="authentication_failed", content=[])
        raise ResultError(CLI_TEXT)

    assert once_brain(fake_query).ask_once("hello") == brain.SIGNED_OUT


def test_ask_once_other_error_still_says_sorry(tmp_path):
    async def fake_query(prompt, options=None):
        yield ResultMessage(result="Rate limited", is_error=True)

    assert once_brain(fake_query).ask_once("hello") == brain.SORRY


def test_ask_once_next_request_is_normal(tmp_path):
    answers = [list(signed_out_messages()), [ResultMessage(result="Ok.", is_error=False)]]

    async def fake_query(prompt, options=None):
        for message in answers.pop(0):
            yield message

    b = once_brain(fake_query)
    assert b.ask_once("first") == brain.SIGNED_OUT
    assert b.ask_once("second") == "Ok."


# ---------------------------------------------------------------------------
# Background task path (start_task)
# ---------------------------------------------------------------------------

def run_task(brain_obj, name, prompt):
    calls = []
    event = threading.Event()
    on_done = lambda n, text, ok: (calls.append((n, text, ok)), event.set())   # noqa: E731
    assert brain_obj.start_task(name, prompt, on_done) is True
    assert event.wait(5) is True
    return calls[0]


def test_task_signed_out_via_returned_result(tmp_path):
    async def fake_query(prompt, options=None):
        for message in signed_out_messages():
            yield message

    b = Brain(cwd=tmp_path, session_file=tmp_path / "s.json", query_fn=fake_query,
              client_factory=lambda options: ScriptedClient([], []))
    name, text, ok = run_task(b, "alpha", "check")
    assert (name, text, ok) == ("alpha", brain.SIGNED_OUT, False)


def test_task_signed_out_via_raised_error(tmp_path):
    async def fake_query(prompt, options=None):
        yield AssistantMessage(error="authentication_failed", content=[])
        raise ResultError(CLI_TEXT)

    b = Brain(cwd=tmp_path, session_file=tmp_path / "s.json", query_fn=fake_query,
              client_factory=lambda options: ScriptedClient([], []))
    name, text, ok = run_task(b, "alpha", "check")
    assert (text, ok) == (brain.SIGNED_OUT, False)
    assert "/login" not in text


def test_task_other_error_still_says_sorry(tmp_path):
    async def fake_query(prompt, options=None):
        raise RuntimeError("network is down")
        yield   # noqa: unreachable - makes this an async generator

    b = Brain(cwd=tmp_path, session_file=tmp_path / "s.json", query_fn=fake_query,
              client_factory=lambda options: ScriptedClient([], []))
    name, text, ok = run_task(b, "alpha", "check")
    assert (text, ok) == (brain.SORRY, False)


def test_task_after_signed_out_is_normal(tmp_path):
    answers = [list(signed_out_messages()), [ResultMessage(result="done", is_error=False)]]

    async def fake_query(prompt, options=None):
        for message in answers.pop(0):
            yield message

    b = Brain(cwd=tmp_path, session_file=tmp_path / "s.json", query_fn=fake_query,
              client_factory=lambda options: ScriptedClient([], []))
    assert run_task(b, "alpha", "one")[1:] == (brain.SIGNED_OUT, False)
    assert run_task(b, "beta", "two")[1:] == ("done", True)
