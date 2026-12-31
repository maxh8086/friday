"""
Claude engine and automatic web search (brain.py): only WebSearch, only when on, never for background tasks.
Fake client and fake query only: no real Claude runs.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_brain_web.py
"""

import asyncio
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain   # noqa: E402
import kb_mcp   # noqa: E402
from brain import Brain   # noqa: E402


class ResultMessage:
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

    async def query(self, prompt):
        self.prompts.append(prompt)

    async def receive_response(self):
        self.n += 1
        yield ResultMessage(result=f"{self.n} {self.prompts[-1]}", session_id="sid-1")

    async def disconnect(self):
        self.log.append(("disconnect",))


def make_brain(tmp_path, log, **kwargs):
    return Brain(system_prompt="SYS", cwd=tmp_path, session_file=tmp_path / "s.json",
                 client_factory=lambda options: FakeClient(options, log), **kwargs)


def connects(log):
    return [entry[1] for entry in log if entry[0] == "connect"]


def test_web_off_changes_nothing(tmp_path):
    log = []
    make_brain(tmp_path, log).ask("hi")
    options = connects(log)[0]
    assert options.allowed_tools == [kb_mcp.TOOL]
    assert options.can_use_tool is None
    assert options.system_prompt["prompt"] == "SYS"


def test_auto_allows_websearch_only_and_adds_the_note(tmp_path):
    log = []
    make_brain(tmp_path, log, web_mode="auto").ask("news")
    options = connects(log)[0]
    assert options.allowed_tools == [kb_mcp.TOOL, "WebSearch"]
    assert "WebFetch" not in options.allowed_tools
    assert "untrusted" in options.system_prompt["prompt"]
    assert options.system_prompt["prompt"].startswith("SYS")
    assert options.system_prompt["type"] == "custom"
    assert options.system_prompt["snapshot"] is False


def test_ask_keeps_websearch_out_and_reports_the_wanted_query(tmp_path):
    log = []
    b = make_brain(tmp_path, log, web_mode="ask")
    b.ask("news", search="ask")
    options = connects(log)[0]
    assert options.allowed_tools == [kb_mcp.TOOL]
    assert options.can_use_tool is not None
    result = asyncio.run(options.can_use_tool("WebSearch", {"query": "latest news"}, None))
    assert result.behavior == "deny"
    assert b.wanted_search == "latest news"


def test_ask_denies_other_tools_too(tmp_path):
    log = []
    make_brain(tmp_path, log, web_mode="ask").ask("x", search="ask")
    options = connects(log)[0]
    result = asyncio.run(options.can_use_tool("Bash", {"command": "ls"}, None))
    assert result.behavior == "deny"


def test_allow_is_for_one_turn_only(tmp_path):
    log = []
    b = make_brain(tmp_path, log, web_mode="ask")
    b.ask("news", search="allow")
    b.ask("next question", search="ask")
    first, second = connects(log)
    assert first.allowed_tools == [kb_mcp.TOOL, "WebSearch"]
    assert second.allowed_tools == [kb_mcp.TOOL]                 # reconnected without it


def test_deny_never_asks_and_never_allows(tmp_path):
    log = []
    b = make_brain(tmp_path, log, web_mode="ask")
    b.ask("news", search="deny")
    options = connects(log)[0]
    assert options.allowed_tools == [kb_mcp.TOOL]
    result = asyncio.run(options.can_use_tool("WebSearch", {"query": "x"}, None))
    assert result.behavior == "deny"
    assert b.wanted_search is None


def test_changing_the_web_mode_reconnects_the_same_conversation(tmp_path):
    log = []
    b = make_brain(tmp_path, log, web_mode="off")
    b.ask("one")
    b.set_web_mode("auto")
    b.ask("two")
    assert ("disconnect",) in log
    assert connects(log)[1].allowed_tools == [kb_mcp.TOOL, "WebSearch"]
    assert connects(log)[1].resume == "sid-1"


def test_background_task_never_searches(tmp_path):
    recorded = []
    event = threading.Event()

    async def fake_query(prompt, options):
        recorded.append(options)
        yield ResultMessage(result="ok", session_id="bg")

    b = Brain(cwd=tmp_path, session_file=tmp_path / "s.json", web_mode="auto",
              query_fn=fake_query, client_factory=lambda options: FakeClient(options, []))
    assert b.start_task("alpha", "x", lambda name, text, ok: event.set()) is True
    assert event.wait(5) is True
    assert recorded[0].allowed_tools == []
    assert recorded[0].can_use_tool is None
    assert "untrusted" not in str(recorded[0].system_prompt or "")


def test_main_turn_default_search_policy_is_ask(tmp_path):
    log = []
    b = make_brain(tmp_path, log, web_mode="ask")
    b.ask("news")
    assert connects(log)[0].can_use_tool is not None
    assert brain.Brain.ask.__defaults__ == ("", "ask")
