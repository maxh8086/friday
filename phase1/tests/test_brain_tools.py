"""
Tool allow-list (brain.py). Checked with a fake client only: no SDK process, no network.

- Chat turns get Read, Grep and Glob, plus WebSearch when web search is on. Nothing else.
- Background tasks get Read, Grep, Glob, Edit, Write and Bash. No web tools.
- No MCP servers are used, and the PreToolUse hook denies any tool outside the allow-list.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_brain_tools.py
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain  # noqa: E402


class FakeClient:
    def __init__(self, options):
        self.options = options


def make_brain(tmp_path, web_mode="off"):
    return brain.Brain(model="haiku", web_mode=web_mode, session_file=tmp_path / "s.json",
                       client_factory=lambda options: FakeClient(options))


def hook_decision(b, tool, background=False):
    """'deny', 'allow' (an explicit allow answer) or None (the hook made no decision)."""
    options = b._options(None, model="haiku", background=background)
    callback = options.hooks["PreToolUse"][0].hooks[0]
    out = asyncio.run(callback({"tool_name": tool, "tool_input": {}}, None, None))
    if not out:
        return None
    return out["hookSpecificOutput"]["permissionDecision"]


def test_chat_tools_are_read_only_when_web_search_is_off(tmp_path):
    options = make_brain(tmp_path, "off")._options(None, model="haiku")
    assert options.tools == ["Read", "Grep", "Glob"]
    assert options.strict_mcp_config is True
    assert options.allowed_tools == []


@pytest.mark.parametrize("mode", ["ask", "auto"])
def test_chat_tools_add_websearch_when_search_is_on(tmp_path, mode):
    options = make_brain(tmp_path, mode)._options(None, model="haiku")
    assert options.tools == ["Read", "Grep", "Glob", "WebSearch"]
    assert "WebFetch" not in options.tools


def test_background_tools_are_the_exact_set_without_web_or_mcp(tmp_path):
    options = make_brain(tmp_path, "auto")._options(None, model="haiku", background=True)
    assert options.tools == ["Read", "Grep", "Glob", "Edit", "Write", "Bash"]
    assert options.allowed_tools == []                           # nothing pre-approved: no blanket Bash
    assert options.permission_mode == "acceptEdits"              # edits inside cwd only, no prompt needed
    assert options.strict_mcp_config is True
    assert not options.mcp_servers


def test_background_edits_under_the_data_folder_and_shell_commands_are_denied(tmp_path, monkeypatch):
    b = make_brain(tmp_path, "auto")
    monkeypatch.setattr(brain, "DATA_DIR", tmp_path / "data")

    def decide(tool, file_path=""):
        options = b._options(None, model="haiku", background=True)
        callback = options.hooks["PreToolUse"][0].hooks[0]
        out = asyncio.run(callback({"tool_name": tool, "tool_input": {"file_path": file_path}}, None, None))
        return out.get("hookSpecificOutput", {}).get("permissionDecision")

    assert decide("Write", str(tmp_path / "data" / "conversations" / "x.json")) == "deny"
    assert decide("Edit", str(tmp_path / "notes.txt")) is None   # inside cwd and outside data: allowed to edit
    assert decide("Bash") == "deny"


def test_chat_denies_bash_and_editing_tools(tmp_path):
    b = make_brain(tmp_path, "off")
    for tool in ("Bash", "Edit", "Write", "WebFetch", "mcp__anything__send"):
        assert hook_decision(b, tool) == "deny", tool


def test_chat_keeps_read_tools(tmp_path):
    b = make_brain(tmp_path, "off")
    assert hook_decision(b, "Read") is None
    # With no cwd, a bare Grep would search the process folder (which holds the data folder), so name a path.
    options = b._options(None, model="haiku")
    callback = options.hooks["PreToolUse"][0].hooks[0]
    out = asyncio.run(callback({"tool_name": "Grep", "tool_input": {"pattern": "x", "path": "tests"}}, None, None))
    assert not out


def test_background_denies_messaging_and_scheduling_tools(tmp_path):
    b = make_brain(tmp_path, "auto")
    for tool in ("WebSearch", "WebFetch", "mcp__claude_ai__send", "CronCreate", "SendMessage"):
        assert hook_decision(b, tool, background=True) == "deny", tool
    assert hook_decision(b, "Bash", background=True) == "deny"   # no approver here: a shell command is denied (see test_command_approval.py)


def test_no_turn_may_read_the_data_folder(tmp_path, monkeypatch):
    """Friday's data folder (memory.db and the rest) is closed to chat and background turns alike: no Read,
    Grep or Glob may reach it, directly or through a folder that contains it. Other files stay open."""
    root = tmp_path / "phase1"
    data = root / "data"
    monkeypatch.setattr(brain, "DATA_DIR", data)
    monkeypatch.setenv("HOME", str(root))            # "~" is the phase1 folder here, so "~/data" is the data folder
    monkeypatch.setenv("USERPROFILE", str(root))

    def decide(background, tool, tool_input):
        b = brain.Brain(model="haiku", web_mode="auto", session_file=tmp_path / "s.json", cwd=root,
                        client_factory=lambda options: FakeClient(options))
        options = b._options(None, model="haiku", background=background)
        callback = options.hooks["PreToolUse"][0].hooks[0]
        out = asyncio.run(callback({"tool_name": tool, "tool_input": tool_input}, None, None))
        if not out:
            return None
        return out["hookSpecificOutput"]["permissionDecision"]

    denied = [
        ("Read", {"file_path": str(data / "memory.db")}),
        ("Read", {"file_path": "data/memory.db"}),
        ("Read", {"file_path": str(data / ".." / "data" / "memory.db")}),
        ("Grep", {"pattern": "Friday", "path": str(root)}),
        ("Grep", {"pattern": "Friday", "path": "."}),
        ("Grep", {"pattern": "Friday", "path": str(data)}),
        ("Grep", {"pattern": "Friday", "path": "data"}),
        ("Grep", {"pattern": "Friday"}),
        ("Glob", {"pattern": "*.db", "path": str(data)}),
        ("Glob", {"pattern": "data/*"}),
        ("Glob", {"pattern": str(data / "**" / "*")}),
        ("Glob", {"pattern": "*.py"}),
        ("Glob", {"pattern": "../phase1/data/*"}),
        ("Glob", {"pattern": "*/../../phase1/data/*", "path": str(root / "tests")}),
        ("Glob", {"pattern": "{data,x}/*"}),
        ("Glob", {"pattern": "{data,x}/*", "path": str(root)}),
        ("Read", {"file_path": "~/data/memory.db"}),
        ("Grep", {"pattern": "Friday", "path": "~"}),
        ("Glob", {"pattern": "~/data/*"}),
        ("Glob", {"pattern": "*.db", "path": "~/data"}),
    ]
    for background in (False, True):
        for tool, tool_input in denied:
            assert decide(background, tool, tool_input) == "deny", (background, tool, tool_input)

    allowed = [
        ("Read", {"file_path": str(root / "brain.py")}),
        ("Read", {"file_path": "brain.py"}),
        ("Grep", {"pattern": "def", "path": str(root / "tests")}),
        ("Grep", {"pattern": "def", "path": "tests"}),
        ("Glob", {"pattern": "tests/*.py"}),
        ("Glob", {"pattern": "*.py", "path": str(root / "tests")}),
        ("Read", {"file_path": "~/brain.py"}),
        ("Glob", {"pattern": "tests/{unit,e2e}/*.py"}),
    ]
    for background in (False, True):
        for tool, tool_input in allowed:
            assert decide(background, tool, tool_input) is None, (background, tool, tool_input)


@pytest.mark.skipif(sys.platform != "win32", reason="upper-case paths name the same folder on Windows only")
def test_data_folder_check_ignores_case_on_windows(tmp_path, monkeypatch):
    root = tmp_path / "phase1"
    monkeypatch.setattr(brain, "DATA_DIR", root / "data")
    assert brain._reaches_data("Grep", {"pattern": "x", "path": str(root / "DATA")}, root) is True
    assert brain._reaches_data("Read", {"file_path": str(root / "Data" / "memory.db")}, root) is True


@pytest.mark.skipif(sys.platform != "win32", reason="Git Bash style drive paths are a Windows form")
def test_git_bash_drive_paths_reach_the_data_folder_on_windows(tmp_path, monkeypatch):
    root = tmp_path / "phase1"
    monkeypatch.setattr(brain, "DATA_DIR", root / "data")
    posix = root.as_posix()                                   # e.g. C:/Users/x/.../phase1
    git_bash = "/" + posix[0].lower() + posix[2:]              # e.g. /c/Users/x/.../phase1
    assert brain._reaches_data("Read", {"file_path": git_bash + "/data/memory.db"}, root) is True
    assert brain._reaches_data("Grep", {"pattern": "x", "path": git_bash}, root) is True
    assert brain._reaches_data("Glob", {"pattern": "*.db", "path": git_bash + "/data"}, root) is True
    assert brain._reaches_data("Read", {"file_path": git_bash + "/tests/test_brain.py"}, root) is False
