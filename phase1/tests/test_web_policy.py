"""
Web search policy (brain.py, research.py, local_chat.py), checked without any network or model.

- A PreToolUse hook decides WebSearch and WebFetch for every Friday turn and every background task,
  so a permissions.allow rule in the user's Claude settings cannot bypass "off" or "ask".
- A bare "research X" that reads as a statement is not a research command.
- Ollama cloud models are not offered as Local models.
"""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain        # noqa: E402
import local_chat   # noqa: E402
import research     # noqa: E402


class FakeClient:
    def __init__(self, options):
        self.options = options


def make_brain(tmp_path, web_mode):
    captured = []

    def factory(options):
        captured.append(options)
        return FakeClient(options)

    return brain.Brain(model="haiku", web_mode=web_mode, session_file=tmp_path / "s.json",
                       client_factory=factory), captured


def decide(b, tool, search="ask", background=False):
    """The hook's answer for one tool call: 'allow', 'deny', or None (no decision made)."""
    b._turn_search = search
    options = b._options(None, model="haiku", background=background)
    matcher = options.hooks["PreToolUse"][0]
    callback = matcher.hooks[0]
    out = asyncio.run(callback({"tool_name": tool, "tool_input": {"query": "solar"}}, None, None))
    if not out:
        return None
    return out["hookSpecificOutput"]["permissionDecision"]


def test_the_hook_is_registered_for_every_tool(tmp_path):
    b, _ = make_brain(tmp_path, "ask")
    matcher = b._options(None, model="haiku").hooks["PreToolUse"][0]
    assert matcher.matcher is None        # every tool call passes through the hook


@pytest.mark.parametrize("mode, search, expected", [
    ("auto", "ask", "allow"),      # auto: WebSearch on for every turn
    ("ask", "allow", "allow"),     # ask mode, the user said yes
    ("ask", "ask", "deny"),        # ask mode, no answer yet
    ("ask", "deny", "deny"),       # ask mode, the user said no
    ("off", "allow", "deny"),      # off wins over everything
    ("off", "ask", "deny"),
])
def test_websearch_follows_the_mode_and_the_answer(tmp_path, mode, search, expected):
    b, _ = make_brain(tmp_path, mode)
    assert decide(b, "WebSearch", search) == expected


def test_settings_allow_rules_cannot_bypass_off(tmp_path):
    b, _ = make_brain(tmp_path, "off")
    assert decide(b, "WebSearch", "allow") == "deny"     # the hook decides, whatever the settings allow


def test_ask_mode_records_the_query_and_denies(tmp_path):
    b, _ = make_brain(tmp_path, "ask")
    assert decide(b, "WebSearch", "ask") == "deny"
    assert b.wanted_search == "solar"


def test_webfetch_is_always_denied_in_chat_turns(tmp_path):
    for mode in ("auto", "ask", "off"):
        b, _ = make_brain(tmp_path, mode)
        assert decide(b, "WebFetch", "allow") == "deny", mode


def test_background_tasks_get_no_web_tools_even_in_auto(tmp_path):
    b, _ = make_brain(tmp_path, "auto")
    assert decide(b, "WebSearch", "allow", background=True) == "deny"
    assert decide(b, "WebFetch", "allow", background=True) == "deny"


def test_chat_tools_outside_the_allow_list_are_denied_by_the_hook(tmp_path):
    b, _ = make_brain(tmp_path, "off")
    assert decide(b, "Bash", "deny") == "deny"
    assert decide(b, "Read", "deny") is None          # allowed tools are not decided by the hook
    assert decide(b, "Bash", "deny", background=True) == "deny"  # background Bash waits for the owner; none here, so denied


# ---- research: a statement is not a command -----------------------------------
@pytest.mark.parametrize("text", [
    "research methods for my course are confusing",
    "research solar batteries is a hard topic",
    "research it was fine",
    "research cats, i think they are nice",
])
def test_bare_research_inside_a_statement_is_not_a_command(text):
    assert research.parse_command(text) is None


@pytest.mark.parametrize("text, expected", [
    ("research solar batteries", ("topic", "solar batteries")),
    ("research this", ("previous", "")),
    ("research this: solar batteries", ("topic", "solar batteries")),
    ("research on solar batteries", ("topic", "solar batteries")),
])
def test_explicit_research_commands_still_work(text, expected):
    assert research.parse_command(text) == expected


# ---- local models: cloud models are not local --------------------------------
def test_ollama_cloud_models_are_left_out_of_local():
    names = ["llama:8b", "gpt-oss:120b-cloud"]
    caps = {name: ["completion"] for name in names}
    assert local_chat.usable_models(names, caps) == ["llama:8b"]


def test_models_ollama_reports_as_remote_are_left_out_of_local():
    names = ["plain:1b", "remote:1b"]
    caps = {name: ["completion"] for name in names}
    assert local_chat.usable_models(names, caps, remote={"remote:1b"}) == ["plain:1b"]
