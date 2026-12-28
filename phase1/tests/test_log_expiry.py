"""
The request log expires: rows older than 90 days are removed at startup and by the hourly sweep.

Temporary files only: LOG_FILE is pointed at tmp_path, and no server is started. The clock is passed in,
so the 90-day cut-off is fixed.
"""

import asyncio
import json
import logging
import os
import threading
import time
from datetime import datetime, timedelta

import pytest

import server

NOW = datetime(2026, 12, 28, 12, 0, 0)


def _row(days_ago, text):
    ts = (NOW - timedelta(days=days_ago)).isoformat(timespec="seconds")
    return json.dumps({"ts": ts, "tier": 2, "model": "haiku", "source": "voice", "secs": 1.0,
                       "you": text, "friday": "ok"})


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "log.jsonl"
    monkeypatch.setattr(server, "LOG_FILE", path)   # read at call time, so the fixture is what runs
    return path


def _write(path, lines):
    path.write_text("".join(line + "\n" for line in lines), encoding="utf-8")


def _texts(path):
    return [json.loads(line).get("you") for line in path.read_text(encoding="utf-8").splitlines()
            if line.startswith("{")]


def _bare_friday():
    """A Friday object without its models: the log code uses no model."""
    return server.Friday.__new__(server.Friday)


def test_rows_older_than_90_days_are_removed(log_file):
    _write(log_file, [_row(91, "too old"), _row(120, "much too old"), _row(89, "kept"),
                      _row(90, "exactly 90 kept"), _row(0, "today")])
    removed = server.prune_log(now=NOW)
    assert removed == 2
    assert _texts(log_file) == ["kept", "exactly 90 kept", "today"]


def test_unreadable_rows_and_rows_without_a_time_are_kept(log_file):
    lines = [
        "not json at all",
        json.dumps({"you": "no time"}),
        json.dumps({"ts": "garbage", "you": "bad time"}),
        json.dumps({"ts": 12345, "you": "number time"}),
        json.dumps([1, 2, 3]),
        _row(400, "old row that goes"),
    ]
    _write(log_file, lines)
    assert server.prune_log(now=NOW) == 1
    kept = log_file.read_text(encoding="utf-8").splitlines()
    assert kept == lines[:5]   # the unreadable lines survive byte for byte


def test_nothing_old_means_no_rewrite(log_file, monkeypatch):
    _write(log_file, [_row(1, "a"), _row(30, "b")])
    before = log_file.read_bytes()

    def no_replace(src, dst):
        raise AssertionError("the log was rewritten with no old row in it")

    monkeypatch.setattr(server.os, "replace", no_replace)
    assert server.prune_log(now=NOW) == 0
    assert log_file.read_bytes() == before


def test_missing_log_is_nothing_to_do(tmp_path, monkeypatch):
    missing = tmp_path / "missing.jsonl"
    monkeypatch.setattr(server, "LOG_FILE", missing)
    assert server.prune_log(now=NOW) == 0
    assert not missing.exists()


def test_rewrite_holds_the_log_lock_and_uses_a_temporary_file(log_file, monkeypatch):
    _write(log_file, [_row(200, "old"), _row(1, "new")])
    seen = []
    real_replace = os.replace

    def watching_replace(src, dst):
        seen.append((server.LOG_LOCK.locked(), os.path.dirname(os.path.abspath(src))))
        return real_replace(src, dst)

    monkeypatch.setattr(server.os, "replace", watching_replace)
    server.prune_log(now=NOW)
    assert seen == [(True, str(log_file.parent))]   # locked while replacing, temp file in the same folder
    assert _texts(log_file) == ["new"]


def test_row_written_during_a_prune_is_not_lost(log_file, monkeypatch):
    _write(log_file, [_row(200, "old")])
    real_replace = os.replace
    writers = []

    def slow_replace(src, dst):
        writer = threading.Thread(target=_bare_friday().log, args=("during", "reply", 1.0, "voice", 2))
        writers.append(writer)
        writer.start()
        time.sleep(0.3)                    # the writer is blocked on LOG_LOCK by now
        return real_replace(src, dst)

    monkeypatch.setattr(server.os, "replace", slow_replace)
    monkeypatch.setattr(server.memory, "log_request", lambda *a, **k: None)
    server.prune_log(now=NOW)
    writers[0].join(5)                     # the lock is free now; the writer appends to the new file
    assert not writers[0].is_alive()
    assert _texts(log_file) == ["during"]


def test_friday_prune_never_raises_and_keeps_the_log(log_file, monkeypatch, caplog):
    rows = [_row(200, "old"), _row(1, "new")]
    _write(log_file, rows)

    def broken_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(server.os, "replace", broken_replace)
    friday = _bare_friday()
    with caplog.at_level(logging.ERROR, logger="friday"):
        friday.prune_log()                 # must not raise
    assert any("disk full" in record.getMessage() for record in caplog.records)
    assert log_file.read_text(encoding="utf-8").splitlines() == rows
    assert not [p for p in log_file.parent.iterdir() if p != log_file]   # temporary file removed


def test_hourly_sweep_also_prunes_the_log(monkeypatch):
    friday = _bare_friday()
    calls = []
    friday.sweep_store = lambda: calls.append("sweep")
    friday.prune_log = lambda: calls.append("prune")
    sleeps = []

    class Stop(Exception):
        pass

    async def fake_sleep(seconds):
        sleeps.append(seconds)
        if len(sleeps) > 1:
            raise Stop()

    monkeypatch.setattr(server.asyncio, "sleep", fake_sleep)
    with pytest.raises(Stop):
        asyncio.run(friday.sweep_loop())
    assert "prune" in calls
