"""
Usage split by group (usage_log.usage_message): claude, local (Ollama, research), speech (Whisper, Kokoro),
other. Totals, every hour bucket and every day bucket carry "groups"; their sums equal the existing totals.
Writes JSON lines into a temporary folder with fixed dates. No network.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_usage_groups.py
"""

import datetime as dt
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import usage_log   # noqa: E402

TODAY = dt.date(2026, 12, 27)


@pytest.fixture
def fixed_today(monkeypatch):
    monkeypatch.setattr(usage_log, "today", lambda: TODAY)
    return TODAY


def write_row(day, ts, provider, kind="chat", tokens_in=0, tokens_out=0, ok=True):
    usage_log.DIR.mkdir(parents=True, exist_ok=True)
    row = {"ts": ts, "provider": provider, "model": "m", "kind": kind, "session": "s",
           "tokens_in": tokens_in, "tokens_out": tokens_out, "ok": ok, "error": ""}
    with (usage_log.DIR / f"usage-{day.isoformat()}.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")


@pytest.mark.parametrize("provider, group", [
    ("claude", "claude"),
    ("ollama", "local"),
    ("whisper", "speech"),
    ("kokoro", "speech"),
    ("gemini", "other"),
    ("something-new", "other"),
])
def test_each_provider_goes_to_its_group(provider, group):
    assert usage_log.group_of(provider) == group


def test_totals_split_by_group(fixed_today):
    write_row(TODAY, "2026-12-27T09:00:00", "claude", tokens_in=100, tokens_out=20)
    write_row(TODAY, "2026-12-27T09:30:00", "claude", tokens_in=50, tokens_out=5)
    write_row(TODAY, "2026-12-27T10:00:00", "ollama", tokens_in=7, tokens_out=3)
    write_row(TODAY, "2026-12-27T10:05:00", "whisper")
    write_row(TODAY, "2026-12-27T10:06:00", "gemini", tokens_in=1, tokens_out=1)
    groups = usage_log.usage_message(1)["totals"]["groups"]
    assert groups["claude"] == {"calls": 2, "tokens_in": 150, "tokens_out": 25}
    assert groups["local"] == {"calls": 1, "tokens_in": 7, "tokens_out": 3}
    assert groups["speech"] == {"calls": 1, "tokens_in": 0, "tokens_out": 0}
    assert groups["other"] == {"calls": 1, "tokens_in": 1, "tokens_out": 1}


def test_group_sums_equal_the_existing_totals(fixed_today):
    write_row(TODAY, "2026-12-27T09:00:00", "claude", tokens_in=100, tokens_out=20)
    write_row(TODAY, "2026-12-27T11:00:00", "ollama", tokens_in=7, tokens_out=3)
    write_row(TODAY, "2026-12-27T12:00:00", "kokoro")
    message = usage_log.usage_message(1)
    groups = message["totals"]["groups"]
    for key in ("calls", "tokens_in", "tokens_out"):
        assert sum(g[key] for g in groups.values()) == message["totals"][key]


def test_hour_buckets_carry_groups(fixed_today):
    write_row(TODAY, "2026-12-27T09:05:00", "claude", tokens_in=10, tokens_out=2)
    write_row(TODAY, "2026-12-27T09:50:00", "ollama", tokens_in=4, tokens_out=1)
    hours = usage_log.usage_message(1)["by_hour"]
    assert hours[9]["groups"]["claude"] == {"calls": 1, "tokens_in": 10, "tokens_out": 2}
    assert hours[9]["groups"]["local"] == {"calls": 1, "tokens_in": 4, "tokens_out": 1}
    assert hours[0]["groups"]["claude"] == {"calls": 0, "tokens_in": 0, "tokens_out": 0}
    for hour in hours:
        assert sum(g["calls"] for g in hour["groups"].values()) == hour["calls"]


def test_day_buckets_carry_groups_and_zero_days_too(fixed_today):
    write_row(TODAY - dt.timedelta(days=2), "2026-12-25T12:00:00", "ollama", tokens_in=9, tokens_out=9)
    days = {d["date"]: d for d in usage_log.usage_message(7)["by_day"]}
    assert days["2026-12-25"]["groups"]["local"] == {"calls": 1, "tokens_in": 9, "tokens_out": 9}
    assert days["2026-12-26"]["groups"]["local"] == {"calls": 0, "tokens_in": 0, "tokens_out": 0}
    for day in days.values():
        assert sum(g["calls"] for g in day["groups"].values()) == day["calls"]


def test_wake_checks_stay_out_of_the_groups(fixed_today):
    write_row(TODAY, "2026-12-27T08:00:00", "whisper", kind="wake")
    write_row(TODAY, "2026-12-27T08:01:00", "claude")
    groups = usage_log.usage_message(1)["totals"]["groups"]
    assert groups["speech"]["calls"] == 0
    assert groups["claude"]["calls"] == 1


def test_existing_fields_are_unchanged(fixed_today):
    write_row(TODAY, "2026-12-27T09:00:00", "claude")
    message = usage_log.usage_message(1)
    assert {"calls", "tokens_in", "tokens_out", "errors", "audio_seconds"} <= set(message["totals"])
    assert "by_model" in message and "by_day" in message and "by_hour" in message and "recent" in message
