"""
Both engines use the conversation store (conversations.py): Claude sees the turns the Local engine made
(once, as a labelled block), and the first start imports the old Claude session and Local history.
Fake client only (no SDK, no Ollama); every file lives in tmp_path (conftest points conversations.DIR there).

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_engine_store.py
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain           # noqa: E402
import conversations   # noqa: E402
from brain import Brain, catch_up   # noqa: E402


class ResultMessage:
    """Stands in for claude_agent_sdk.ResultMessage (Brain matches on the class name)."""

    def __init__(self, result, session_id="sid-1"):
        self.result = result
        self.is_error = False
        self.session_id = session_id


class FakeClient:
    def __init__(self, options, log):
        self.options = options
        self.log = log
        self.prompts = []

    async def connect(self):
        self.log.append(("connect", self.options))

    async def query(self, prompt):
        self.prompts.append(prompt)

    async def receive_response(self):
        yield ResultMessage(result="1 " + self.prompts[-1])

    async def disconnect(self):
        self.log.append(("disconnect",))


def add(role, text, engine="local"):
    return conversations.append({"role": role, "text": text, "engine": engine, "model": "m"})


def test_catch_up_is_empty_when_nothing_is_unseen():
    turns = [{"role": "user", "text": "a"}, {"role": "assistant", "text": "b"}]
    assert catch_up(turns, 2) == ""
    assert catch_up([], 0) == ""


def test_catch_up_labels_the_unseen_turns():
    turns = [{"role": "user", "text": "seen"}, {"role": "user", "text": "from local"},
             {"role": "assistant", "text": "local reply"}]
    block = catch_up(turns, 1)
    assert "from local" in block and "Friday: local reply" in block
    assert "seen" not in block.split("\n", 1)[1]
    assert "left out" not in block


def test_catch_up_keeps_the_newest_twenty_exchanges_and_says_so():
    turns = [{"role": "user", "text": f"t{i}"} for i in range(50)]
    block = catch_up(turns, 0)
    assert "t49" in block and "t10" in block and "t9\n" not in block
    assert "10 older turn(s) were left out." in block


def test_catch_up_stops_at_the_character_limit():
    turns = [{"role": "user", "text": "x" * 5000} for _ in range(4)]
    block = catch_up(turns, 0)
    assert len(block) <= brain.SEED_CHARS + 200
    assert "left out" in block


def test_claude_sees_local_turns_once(tmp_path):
    add("user", "from local")
    add("assistant", "local reply")
    clients = []

    def factory(options):
        client = FakeClient(options, [])
        clients.append(client)
        return client

    b = Brain(system_prompt="SYS", cwd=tmp_path, session_file=tmp_path / "s.json", client_factory=factory)
    b.ask("now")
    first = clients[0].prompts[0]
    assert "from local" in first and "local reply" in first and "now" in first
    b.ask("again")
    assert "from local" not in clients[0].prompts[1]
    assert conversations.current()["claude_seen"] == len(conversations.current()["turns"]) == 6


def test_end_conversation_is_not_seen_by_the_new_one(tmp_path):
    clients = []

    def factory(options):
        client = FakeClient(options, [])
        clients.append(client)
        return client

    b = Brain(system_prompt="SYS", cwd=tmp_path, session_file=tmp_path / "s.json", client_factory=factory)
    b.ask("old topic")
    b.end_conversation()
    b.ask("fresh")
    assert "old topic" not in clients[-1].prompts[0]


class SessionMessage:
    """Stands in for claude_agent_sdk.SessionMessage (the import reads .type and .message)."""

    def __init__(self, type, message):
        self.type = type
        self.message = message


TRANSCRIPT = [
    SessionMessage("user", {"role": "user", "content": "[Where things stand: today]\nhi there"}),
    SessionMessage("assistant", {"role": "assistant", "content": [{"type": "text", "text": "hello"}]}),
    SessionMessage("user", {"role": "user", "content": [{"type": "tool_result", "content": "x"}]}),
]


def test_first_start_import_brings_in_the_claude_session_and_local_history(tmp_path):
    session = tmp_path / "claude_session.json"
    session.write_text(json.dumps({"id": "sess-1", "model": "haiku"}), encoding="utf-8")
    local = tmp_path / "local_history.json"
    local.write_text(json.dumps([{"role": "user", "content": "hi local"}]), encoding="utf-8")
    reader = lambda sid: TRANSCRIPT if sid == "sess-1" else []     # the fake transcript reader
    assert brain.import_first_start(session, local, transcript_reader=reader) is True
    current = conversations.current()
    assert current["claude_session"] == "sess-1"
    assert [turn["text"] for turn in current["turns"]] == ["hi there", "hello"]   # tool results skipped, prefix gone
    assert all(turn["ts"] is None for turn in current["turns"])                  # no made-up times
    titles = sorted(row["title"] for row in conversations.list_conversations())
    assert titles == ["hi local", "hi there"]
    assert brain.import_first_start(session, local, transcript_reader=reader) is False   # the marker stops a second import


def test_an_unreadable_or_empty_transcript_writes_no_marker_so_the_next_start_retries(tmp_path):
    session = tmp_path / "claude_session.json"
    session.write_text(json.dumps({"id": "sess-1"}), encoding="utf-8")
    local = tmp_path / "local_history.json"
    local.write_text("[]", encoding="utf-8")

    def broken(sid):
        raise OSError("transcript unreadable")

    assert brain.import_first_start(session, local, transcript_reader=broken) is False
    assert brain.import_first_start(session, local, transcript_reader=lambda sid: []) is False
    assert not (conversations.DIR / conversations.MARKER).exists()
    assert brain.import_first_start(session, local, transcript_reader=lambda sid: TRANSCRIPT) is True


class AskingClient(FakeClient):
    """Asks for WebSearch through the real permission callback, as the SDK would, when ask mode is on."""

    async def receive_response(self):
        if self.options.can_use_tool is not None:
            await self.options.can_use_tool("WebSearch", {"query": "weather"}, None)
        yield ResultMessage(result="I need your permission to search.")


def test_ask_then_allow_stores_one_user_turn_and_one_reply(tmp_path):
    clients = []

    def factory(options):
        client = AskingClient(options, [])
        clients.append(client)
        return client

    b = Brain(system_prompt="SYS", cwd=tmp_path, session_file=tmp_path / "s.json", client_factory=factory,
              web_mode="ask")
    b.ask("what is the weather", search="ask")
    assert b.wanted_search == "weather"
    assert conversations.current()["turns"] == []                 # the permission exchange is not stored
    b.ask("what is the weather", search="allow")                  # the user said yes
    turns = conversations.current()["turns"]
    assert [turn["role"] for turn in turns] == ["user", "assistant"]
    assert turns[0]["text"] == "what is the weather"
