"""
Tests for the Usage tab's data (usage_log.usage_message): message shape, range handling, wake
records left out of totals and tiles, the recent list, and the record listeners the Sessions tab uses.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_usage_view.py
conftest.py points usage_log.DIR at a temporary folder, so no test writes to data\\usage.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import usage_log  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_listeners(monkeypatch):
    monkeypatch.setattr(usage_log, "LISTENERS", [])


def test_message_has_the_agreed_shape():
    usage_log.record("claude", "haiku", "chat", tokens_in=100, tokens_out=50)
    usage_log.record("whisper", "local", "hear", audio_seconds=2.0)

    message = usage_log.usage_message(7)

    assert set(message) == {"type", "days", "totals", "by_model", "by_day", "by_hour", "recent", "wake_calls"}
    assert message["type"] == "usage" and message["days"] == 7
    totals = message["totals"]
    assert {key: totals[key] for key in ("calls", "tokens_in", "tokens_out", "errors", "audio_seconds")} == {
        "calls": 2, "tokens_in": 100, "tokens_out": 50, "errors": 0, "audio_seconds": 2.0}
    assert "groups" in totals
    assert {"provider", "model", "kind", "calls", "tokens_in", "tokens_out", "errors",
            "audio_seconds"} <= set(message["by_model"][0])
    assert message["by_day"][-1]["calls"] == 2
    assert {"date", "calls", "tokens_in", "tokens_out"} <= set(message["by_day"][-1])


def test_wake_records_are_left_out_of_totals_and_tiles():
    usage_log.record("whisper", "local", "wake", audio_seconds=0.8)
    usage_log.record("whisper", "local", "wake", audio_seconds=0.8)
    usage_log.record("claude", "haiku", "chat", tokens_in=10, tokens_out=5)

    message = usage_log.usage_message(7)

    assert message["totals"]["calls"] == 1
    assert message["wake_calls"] == 2
    assert all(item["kind"] != "wake" for item in message["by_model"])
    assert all(item["kind"] != "wake" for item in message["recent"])
    assert sum(day["calls"] for day in message["by_day"]) == 1


def test_empty_log_gives_zero_totals_and_empty_lists():
    message = usage_log.usage_message(30)

    assert message["totals"]["calls"] == 0
    assert message["by_model"] == [] and message["recent"] == []
    assert len(message["by_day"]) == 30                       # one zero-filled entry per day of the range
    assert all(day["calls"] == 0 for day in message["by_day"])
    assert message["wake_calls"] == 0


@pytest.mark.parametrize("asked, used", [(1, 1), (7, 7), (30, 30), (90, 90),
                                         (5, 7), ("7", 7), (None, 7), (True, 7)])
def test_days_are_one_of_the_four_ranges(asked, used):
    assert usage_log.usage_message(asked)["days"] == used


def test_recent_lists_the_newest_30_first():
    for n in range(35):
        usage_log.record("claude", "m%d" % n, "chat")

    recent = usage_log.usage_message(1)["recent"]

    assert len(recent) == 30
    assert recent[0]["model"] == "m34"
    times = [item["t"] for item in recent]
    assert times == sorted(times, reverse=True)


def test_each_record_is_passed_to_listeners():
    seen = []
    usage_log.add_listener(seen.append)

    usage_log.record("claude", "m", "chat", tokens_in=3)

    assert len(seen) == 1 and seen[0]["provider"] == "claude"


def test_a_failing_listener_never_breaks_the_call():
    def boom(_row):
        raise RuntimeError("listener failed")

    usage_log.add_listener(boom)
    usage_log.record("claude", "m", "chat")   # must not raise

    assert usage_log.read(days=1)[0]["model"] == "m"
