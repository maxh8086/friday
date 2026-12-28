"""
Usage view data (usage_log.usage_message): hourly buckets for Today, one bucket per day for 7, 30, 90 days.
Writes JSON lines straight into a temporary folder (conftest) with fixed dates. No network.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_usage_hourly.py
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


def write_row(day, ts, kind="chat", ok=True, tokens_in=10, tokens_out=5, provider="claude"):
    usage_log.DIR.mkdir(parents=True, exist_ok=True)
    row = {"ts": ts, "provider": provider, "model": "haiku", "kind": kind, "session": "main",
           "tokens_in": tokens_in, "tokens_out": tokens_out, "ok": ok, "error": ""}
    with (usage_log.DIR / f"usage-{day.isoformat()}.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row) + "\n")


def test_by_hour_has_24_buckets_with_zeros(fixed_today):
    write_row(TODAY, "2026-12-27T09:05:00")
    write_row(TODAY, "2026-12-27T09:59:59", tokens_in=20, tokens_out=7)
    write_row(TODAY, "2026-12-27T14:00:00", ok=False)
    hours = usage_log.usage_message(1)["by_hour"]
    assert [h["hour"] for h in hours] == list(range(24))
    keys = ("hour", "calls", "tokens_in", "tokens_out", "errors")
    picked = {h["hour"]: {k: h[k] for k in keys} for h in hours}
    assert picked[9] == {"hour": 9, "calls": 2, "tokens_in": 30, "tokens_out": 12, "errors": 0}
    assert picked[14] == {"hour": 14, "calls": 1, "tokens_in": 10, "tokens_out": 5, "errors": 1}
    assert picked[0] == {"hour": 0, "calls": 0, "tokens_in": 0, "tokens_out": 0, "errors": 0}
    assert sum(h["calls"] for h in hours) == 3


def test_yesterday_is_not_in_today(fixed_today):
    write_row(TODAY - dt.timedelta(days=1), "2026-12-26T23:30:00")
    write_row(TODAY, "2026-12-27T08:00:00")
    message = usage_log.usage_message(1)
    assert sum(h["calls"] for h in message["by_hour"]) == 1
    assert [d["date"] for d in message["by_day"]] == ["2026-12-27"]


def test_wake_checks_are_left_out_of_the_hours(fixed_today):
    write_row(TODAY, "2026-12-27T10:00:00", kind="wake")
    write_row(TODAY, "2026-12-27T10:01:00")
    hours = usage_log.usage_message(1)["by_hour"]
    assert hours[10]["calls"] == 1


def test_hour_comes_from_the_local_timestamp(fixed_today):
    write_row(TODAY, "2026-12-27T23:59:59")
    assert usage_log.usage_message(1)["by_hour"][23]["calls"] == 1


@pytest.mark.parametrize("days", [7, 30, 90])
def test_by_day_has_every_day_of_the_range_oldest_first(fixed_today, days):
    message = usage_log.usage_message(days)
    dates = [d["date"] for d in message["by_day"]]
    assert len(dates) == days
    assert dates == sorted(dates)
    assert dates[-1] == "2026-12-27"
    assert dates[0] == (TODAY - dt.timedelta(days=days - 1)).isoformat()


def test_empty_days_are_zero_and_busy_days_count(fixed_today):
    write_row(TODAY - dt.timedelta(days=3), "2026-12-24T12:00:00", tokens_in=4, tokens_out=2)
    write_row(TODAY - dt.timedelta(days=3), "2026-12-24T13:00:00", ok=False)
    by_day = {d["date"]: d for d in usage_log.usage_message(7)["by_day"]}
    busy = by_day["2026-12-24"]
    assert (busy["calls"], busy["tokens_in"], busy["tokens_out"], busy["errors"]) == (2, 14, 7, 1)
    empty = by_day["2026-12-25"]
    assert (empty["calls"], empty["tokens_in"], empty["tokens_out"], empty["errors"]) == (0, 0, 0, 0)


def test_by_day_for_a_range_with_no_data_is_all_zero(fixed_today):
    message = usage_log.usage_message(7)
    assert all(d["calls"] == 0 for d in message["by_day"])
    assert all(h["calls"] == 0 for h in usage_log.usage_message(1)["by_hour"])
