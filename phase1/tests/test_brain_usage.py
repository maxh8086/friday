"""
Tests for the Claude usage record (brain.record_claude_usage): tokens in and out, cache included.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_brain_usage.py
conftest.py points the usage log at a temporary folder.
"""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain       # noqa: E402
import usage_log   # noqa: E402


def test_claude_turn_records_input_output_and_cache_tokens():
    result = SimpleNamespace(usage={"input_tokens": 10, "output_tokens": 4,
                                    "cache_creation_input_tokens": 2, "cache_read_input_tokens": 3})

    brain.record_claude_usage(result, "claude-haiku-5-5", "main", duration_ms=120, ok=True)

    rows = usage_log.read(days=1)
    assert len(rows) == 1
    row = rows[0]
    assert row["provider"] == "claude" and row["model"] == "claude-haiku-5-5"
    assert row["kind"] == "chat" and row["session"] == "main"
    assert row["tokens_in"] == 15, "input plus cache creation and cache read"
    assert row["tokens_out"] == 4
    assert row["ok"] is True


def test_missing_usage_still_records_the_call():
    brain.record_claude_usage(SimpleNamespace(usage=None), "m", "task-alpha", kind="task")

    row = usage_log.read(days=1)[0]
    assert row["tokens_in"] == 0 and row["tokens_out"] == 0
    assert row["kind"] == "task" and row["session"] == "task-alpha"


def test_error_is_recorded_as_a_short_name():
    brain.record_claude_usage(None, "m", "main", ok=False, error=RuntimeError("secret text"))

    row = usage_log.read(days=1)[0]
    assert row["ok"] is False and row["error"] == "RuntimeError"
