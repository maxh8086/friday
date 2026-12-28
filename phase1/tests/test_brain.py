"""
Tests for brain.py: one long-lived Claude conversation on the Claude Agent SDK.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_brain.py
No real Claude runs: the Brain gets a FakeClient and a fake query function.
"""

import asyncio
import json
import sys
import threading
from pathlib import Path

import pytest
from claude_agent_sdk import ClaudeAgentOptions

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain   # noqa: E402
import conversations   # noqa: E402
from brain import Brain, build_message, is_close_command, parse_background_command   # noqa: E402

THIS = sys.modules[__name__]
FAIL_RESUME = False
SLOW = False


class ResultMessage:
    """Stands in for claude_agent_sdk.ResultMessage (Brain matches on the class name)."""

    def __init__(self, result, is_error=False, session_id="sid-1"):
        self.result = result
        self.is_error = is_error
        self.session_id = session_id


class FakeClient:
    def __init__(self, options, log):
        self.options = options
        self.log = log
        self.prompts = []
        self.n = 0

    async def connect(self):
        self.log.append(("connect", self.options))
        if self.options.resume and FAIL_RESUME:
            raise RuntimeError("no such session")

    async def query(self, prompt):
        self.prompts.append(prompt)

    async def receive_response(self):
        self.n += 1
        if SLOW:
            await asyncio.sleep(5)
        yield ResultMessage(result=f"{self.n} {self.prompts[-1]}", is_error=False,
                            session_id="sid-1")

    async def disconnect(self):
        self.log.append(("disconnect",))


def make_brain(tmp_path, log, **kwargs):
    return Brain(system_prompt="SYS", cwd=tmp_path, session_file=tmp_path / "s.json",
                 client_factory=lambda options: FakeClient(options, log), **kwargs)


def connects(log):
    return [entry[1] for entry in log if entry[0] == "connect"]


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def test_build_message():
    assert build_message("hi", "shift: backshift") == "[Where things stand: shift: backshift]\nhi"
    assert build_message("hi", "") == "hi"


@pytest.mark.parametrize("text", [
    "close the conversation",
    "end the conversation",
    "new conversation",
    "start a new conversation",
    "Close the conversation please",
    "please end a chat",
    "new conversation please.",
])
def test_is_close_command_true(text):
    assert is_close_command(text) is True


@pytest.mark.parametrize("text", [
    "what time is it",
    "close the window",
    "I'm on backshift this week",
    "How do I end a chat politely",
    "did I open a new conversation yesterday",
    "please close the chat window and tell me the time",
    "",
])
def test_is_close_command_false(text):
    assert is_close_command(text) is False


@pytest.mark.parametrize("text, expected", [
    ("run a background task: check my disk space", (None, "check my disk space")),
    ("start a background session called alpha: summarise the news",
     ("alpha", "summarise the news")),
    ("run background task named beta-2, list the files", ("beta-2", "list the files")),
    ("run a background task", None),
    ("what time is it", None),
])
def test_parse_background_command(text, expected):
    assert parse_background_command(text) == expected


# ---------------------------------------------------------------------------
# One client for the whole conversation
# ---------------------------------------------------------------------------
def test_two_asks_use_one_client(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    assert b.ask("one") == "1 one"
    assert b.ask("two") == "2 two"
    assert sum(1 for entry in log if entry[0] == "connect") == 1


def test_options_and_saved_id(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    b.ask("hello")
    options = connects(log)[0]
    assert isinstance(options, ClaudeAgentOptions)
    assert options.model == "haiku"
    assert options.resume is None
    assert options.setting_sources == []   # chat turns load no user, project or local settings
    assert "PreToolUse" in options.hooks   # the tool hook still applies to chat turns
    assert isinstance(options.system_prompt, dict)
    assert options.system_prompt == {"type": "custom", "prompt": "SYS", "snapshot": False}
    assert conversations.current()["claude_session"] == "sid-1"   # kept in the conversation store


def test_new_brain_resumes_saved_id(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    b.ask("first")
    b.stop()
    b2 = make_brain(tmp_path, log)
    b2.ask("second")
    assert connects(log)[1].resume == "sid-1"


def test_set_model_reconnects_same_conversation(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    b.ask("one")
    b.set_model("sonnet")
    b.ask("two")
    opts = connects(log)
    assert len(opts) == 2
    assert opts[1].model == "sonnet"
    assert opts[1].resume == "sid-1"
    kinds = [entry[0] for entry in log]
    assert "disconnect" in kinds[kinds.index("connect") + 1:kinds.index("connect", 1)]


def test_set_system_prompt_applies_on_next_ask_and_resumes_session(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    b.ask("one")                       # saves sid-1 on the old prompt
    b.set_system_prompt("NEW NAME")
    b.ask("two")
    opts = connects(log)
    assert len(opts) == 2
    assert opts[1].system_prompt["prompt"] == "NEW NAME"
    assert opts[1].resume == "sid-1"
    kinds = [entry[0] for entry in log]
    assert "disconnect" in kinds[kinds.index("connect") + 1:kinds.index("connect", 1)]


def test_set_system_prompt_before_first_ask_is_used(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    b.set_system_prompt("NEW NAME")
    b.ask("hi")
    assert connects(log)[0].system_prompt["prompt"] == "NEW NAME"


def test_background_keeps_the_preset_with_append(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    options = b._options(background=True)
    assert options.system_prompt == {"type": "preset", "preset": "claude_code", "append": "SYS"}


def test_background_task_keeps_setting_sources(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    assert b._options(background=True).setting_sources == brain.SETTING_SOURCES
    assert b._options(background=False).setting_sources == []


def test_end_conversation_starts_a_new_one_and_keeps_the_old(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    b.ask("one")
    old = conversations.current()["id"]
    b.end_conversation()
    assert conversations.current()["id"] != old
    b.ask("two")
    assert connects(log)[-1].resume is None                                    # the new conversation starts fresh
    assert conversations.open_conversation(old)["turns"][0]["text"] == "one"   # the old one is kept, read after


def test_timeout_keeps_saved_id(tmp_path, monkeypatch):
    log = []
    b = make_brain(tmp_path, log)
    assert b.ask("fast") == "1 fast"   # saves sid-1
    monkeypatch.setattr(brain, "TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(THIS, "SLOW", True)
    assert b.ask("slow") == brain.SORRY
    assert conversations.current()["claude_session"] == "sid-1"


def test_failed_resume_starts_a_new_session(tmp_path, monkeypatch):
    conv = conversations.current()
    conversations.set_claude(conv["id"], "old-id", 0)
    monkeypatch.setattr(THIS, "FAIL_RESUME", True)
    log = []
    b = make_brain(tmp_path, log)
    assert b.ask("x") == "1 x"                       # the retry runs in a new session
    assert [c.resume for c in connects(log)] == ["old-id", None]
    assert conversations.current()["claude_session"] == "sid-1"


def test_other_resume_error_keeps_the_session_id(tmp_path, monkeypatch):
    conv = conversations.current()
    conversations.set_claude(conv["id"], "old-id", 0)

    class Broken(FakeClient):
        async def connect(self):
            raise RuntimeError("network is down")

    b = Brain(system_prompt="SYS", cwd=tmp_path, session_file=tmp_path / "s.json",
              client_factory=lambda options: Broken(options, []))
    assert b.ask("x") == brain.SORRY
    assert conversations.current()["claude_session"] == "old-id"


# ---------------------------------------------------------------------------
# Background tasks
# ---------------------------------------------------------------------------
def test_background_task_reports_result(tmp_path):
    async def fake_query(prompt, options):
        yield ResultMessage(result="done: " + prompt, is_error=False, session_id="bg-1")

    calls = []
    event = threading.Event()
    on_done = lambda name, text, ok: (calls.append((name, text, ok)), event.set())   # noqa: E731
    b = Brain(cwd=tmp_path, session_file=tmp_path / "s.json", query_fn=fake_query,
              client_factory=lambda options: FakeClient(options, []))
    assert b.start_task("alpha", "check", on_done) is True
    assert event.wait(5) is True
    assert calls == [("alpha", "done: check", True)]


def test_background_limits(tmp_path):
    release = threading.Event()

    async def held_query(prompt, options):
        while not release.is_set():
            await asyncio.sleep(0.01)
        yield ResultMessage(result="ok", is_error=False, session_id="bg")

    done = threading.Event()
    on_done = lambda name, text, ok: done.set()   # noqa: E731
    b = Brain(cwd=tmp_path, session_file=tmp_path / "s.json", query_fn=held_query,
              client_factory=lambda options: FakeClient(options, []), max_tasks=1)
    assert b.start_task("a", "x", on_done) is True
    assert b.start_task("b", "y", on_done) is False     # over the limit
    assert b.start_task("a", "z", on_done) is False     # name already in use
    release.set()
    assert done.wait(5) is True
    done.clear()
    assert b.start_task("c", "w", on_done) is True
    assert done.wait(5) is True


# ---------------------------------------------------------------------------
# Model policy: haiku by default, sonnet on request, never opus
# ---------------------------------------------------------------------------
def test_opus_is_refused(tmp_path):
    log = []
    b = make_brain(tmp_path, log, model="opus")
    b.ask("hi")
    assert connects(log)[0].model == "haiku"


def test_set_model_refuses_opus(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    b.set_model("claude-opus-5-6")
    b.set_model("opus")
    b.ask("hi")
    assert connects(log)[-1].model == "haiku"
    for options in connects(log):
        assert "opus" not in (options.model or "")


def test_sonnet_allowed(tmp_path):
    log = []
    b = make_brain(tmp_path, log)
    b.set_model("sonnet")
    b.ask("hi")
    assert connects(log)[-1].model == "sonnet"


def test_background_always_haiku(tmp_path):
    recorded = []
    event = threading.Event()

    async def fake_query(prompt, options):
        recorded.append(options)
        yield ResultMessage(result="ok", is_error=False, session_id="bg")

    on_done = lambda name, text, ok: event.set()   # noqa: E731
    b = Brain(model="sonnet", cwd=tmp_path, session_file=tmp_path / "s.json",
              query_fn=fake_query, client_factory=lambda options: FakeClient(options, []))
    assert b.start_task("alpha", "x", on_done) is True
    assert event.wait(5) is True
    assert recorded[0].model == "haiku"
