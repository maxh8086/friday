"""
Tests for the Sessions registry (sessions.py): one entry per conversation actor, one per background
task, and the local ears and voice. Fed from usage rows and task start/finish; updates are throttled.

The clock is injected and nothing is written to disk.
Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_sessions.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import sessions  # noqa: E402


class Clock:
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def reg(clock):
    return sessions.Registry(clock=clock)


def by_id(items):
    return {item["id"]: item for item in items}


def row(**fields):
    base = {"provider": "claude", "model": "claude-haiku-5-5", "kind": "chat", "session": "main",
            "tokens_in": 0, "tokens_out": 0, "audio_seconds": 0.0, "ok": True, "error": ""}
    base.update(fields)
    return base


def test_starts_with_the_fixed_entries(reg):
    items = reg.items()
    assert [item["id"] for item in items] == ["claude", "local", "local_conv", "research"]
    assert [item["name"] for item in items] == [
        "Claude conversation", "Local ears and voice",
        "Local conversation", "Research"]
    assert all(item["state"] == "idle" for item in items)
    assert all(item["calls"] == 0 for item in items)


def test_local_conversation_counts_its_calls_and_model(reg):
    reg.set_model(sessions.LOCAL_CONV_ID, "gemma-local")
    reg.on_usage(row(provider="ollama", kind="chat", model="qwen-local", tokens_in=12, tokens_out=4))
    entry = by_id(reg.items())["local_conv"]
    assert entry["calls"] == 1
    assert (entry["tokens_in"], entry["tokens_out"]) == (12, 4)
    assert entry["model"] == "qwen-local"          # the model that actually answered
    assert entry["provider"] == "ollama"


@pytest.mark.parametrize("fields, expected", [
    ({"provider": "claude", "kind": "chat"}, "claude"),
    ({"provider": "claude", "kind": "task", "session": "alpha"}, "task:alpha"),
    ({"provider": "whisper", "kind": "hear", "model": "local"}, "local"),
    ({"provider": "whisper", "kind": "wake", "model": "local"}, "local"),
    ({"provider": "kokoro", "kind": "speak", "model": "local"}, "local"),
    ({"provider": "other", "kind": "chat"}, None),
])
def test_usage_rows_route_to_one_entry(fields, expected):
    assert sessions.entry_for_usage(row(**fields)) == expected


def test_usage_adds_calls_tokens_and_model(reg):
    reg.on_usage(row(tokens_in=15, tokens_out=4))
    reg.on_usage(row(tokens_in=5, tokens_out=1))

    claude = by_id(reg.items())["claude"]
    assert claude["calls"] == 2
    assert claude["tokens_in"] == 20 and claude["tokens_out"] == 5
    assert claude["model"] == "claude-haiku-5-5"


def test_wake_checks_count_under_local_and_hold_no_text(reg):
    reg.on_usage({"provider": "whisper", "model": "local", "kind": "wake", "ok": True, "error": "",
                  "tokens_in": 0, "tokens_out": 0, "audio_seconds": 1.5,
                  "text": "must never be kept"})

    local = by_id(reg.items())["local"]
    assert local["calls"] == 1 and local["audio_seconds"] == 1.5
    allowed = {"id", "name", "kind", "provider", "model", "state", "started", "last_active", "ended",
               "calls", "tokens_in", "tokens_out", "audio_seconds"}
    for item in reg.items():
        assert set(item) == allowed


def test_task_start_and_finish(clock, reg):
    assert reg.start_task("alpha", model="haiku") is True

    item = by_id(reg.items())["task:alpha"]
    assert item["name"] == "alpha" and item["kind"] == "task" and item["state"] == "working"
    assert item["started"] == 1000.0 and item["ended"] is None

    clock.advance(12)
    reg.finish_task("alpha", ok=True)
    item = by_id(reg.items())["task:alpha"]
    assert item["state"] == "done" and item["ended"] == 1012.0


def test_failed_task_is_marked_failed(reg):
    reg.start_task("beta", model="haiku")
    reg.finish_task("beta", ok=False)
    assert by_id(reg.items())["task:beta"]["state"] == "failed"


def test_a_running_name_is_refused(reg):
    assert reg.start_task("alpha", model="haiku") is True
    assert reg.start_task("alpha", model="haiku") is False


def test_task_usage_counts_under_the_task(reg):
    reg.start_task("alpha", model="haiku")
    reg.on_usage(row(kind="task", session="alpha", tokens_in=100, tokens_out=40))

    item = by_id(reg.items())["task:alpha"]
    assert item["calls"] == 1 and item["tokens_out"] == 40


def test_discard_removes_a_task_that_did_not_start(reg):
    reg.start_task("gamma", model="haiku")
    reg.discard_task("gamma")
    assert "task:gamma" not in by_id(reg.items())


def test_only_the_last_20_finished_tasks_are_kept(reg):
    for n in range(25):
        reg.start_task("t%d" % n, model="haiku")
        reg.finish_task("t%d" % n, ok=True)

    tasks = [item["name"] for item in reg.items() if item["kind"] == "task"]
    assert len(tasks) == 20
    assert tasks[0] == "t5" and tasks[-1] == "t24"


def test_running_tasks_are_never_dropped(reg):
    reg.start_task("live", model="haiku")
    for n in range(25):
        reg.start_task("x%d" % n, model="haiku")
        reg.finish_task("x%d" % n, ok=True)

    assert by_id(reg.items())["task:live"]["state"] == "working"


def test_unknown_states_are_ignored(reg):
    reg.set_state("claude", "working")
    reg.set_state("claude", "bogus")
    assert by_id(reg.items())["claude"]["state"] == "working"


def test_updates_are_sent_at_most_four_times_a_second(clock, reg):
    reg.set_state("claude", "working")
    first = reg.take_update()
    assert first is not None and by_id(first)["claude"]["state"] == "working"

    reg.set_state("claude", "idle")
    assert reg.take_update() is None          # inside 0.25 s of the last update
    clock.advance(0.25)
    second = reg.take_update()
    assert by_id(second)["claude"]["state"] == "idle"
    assert reg.take_update() is None          # nothing changed since


def test_items_are_copies(reg):
    reg.items()[0]["state"] = "failed"
    assert reg.items()[0]["state"] == "idle"


def test_the_claude_conversation_keeps_its_chat_model_too(reg):
    reg.on_usage(row(provider="claude", kind="chat", model="claude-sonnet-5-6"))
    reg.on_usage(row(provider="claude", kind="summary", model="claude-haiku-5-5"))

    assert by_id(reg.items())["claude"]["model"] == "claude-sonnet-5-6"
