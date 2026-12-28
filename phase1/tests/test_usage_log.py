"""
Tests for the 90-day usage log (usage_log.py).

Run them with:   .venv\\Scripts\\python.exe -m pytest
conftest.py points usage_log.DIR at a temporary folder, so no test writes to data\\usage.
"""

import datetime as dt
import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import usage_log  # noqa: E402

FAKE_KEY = "AIza" + "x" * 35


def fixed_today(monkeypatch, day):
    monkeypatch.setattr(usage_log, "today", lambda: day)


def file_for(day):
    return usage_log.DIR / ("usage-%s.jsonl" % day.isoformat())


def rows_of(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def test_record_appends_one_json_line(monkeypatch):
    day = dt.date(2026, 12, 27)
    fixed_today(monkeypatch, day)

    usage_log.record("claude", "haiku", "chat", session="main",
                     tokens_in=120, tokens_out=45, duration_ms=800)
    usage_log.record("claude", "haiku", "chat", tokens_in=1, tokens_out=2)

    rows = rows_of(file_for(day))
    assert len(rows) == 2
    first = rows[0]
    assert first["provider"] == "claude"
    assert first["model"] == "haiku"
    assert first["kind"] == "chat"
    assert first["session"] == "main"
    assert first["tokens_in"] == 120 and first["tokens_out"] == 45
    assert first["duration_ms"] == 800
    assert first["ok"] is True and first["error"] == ""
    assert isinstance(first["t"], float)


def test_record_holds_no_text_or_keys(monkeypatch):
    fixed_today(monkeypatch, dt.date(2026, 12, 27))

    usage_log.record("claude", "haiku", "chat", tokens_in=3,
                     ok=False, error=FAKE_KEY)

    raw = file_for(dt.date(2026, 12, 27)).read_text(encoding="utf-8")
    assert FAKE_KEY not in raw
    row = json.loads(raw.strip())
    assert set(row) <= {"t", "ts", "provider", "model", "kind", "session", "tokens_in",
                        "tokens_out", "audio_seconds", "duration_ms", "ok", "error", "turn"}
    assert row["error"] == "error", "a long or spaced message is reduced to a generic code"
    assert row["ok"] is False


def test_error_keeps_a_short_code_or_class_name(monkeypatch):
    fixed_today(monkeypatch, dt.date(2026, 12, 27))

    usage_log.record("claude", "m", "chat", ok=False, error="503")
    usage_log.record("claude", "m", "chat", ok=False, error=ConnectionError("no route"))

    rows = rows_of(file_for(dt.date(2026, 12, 27)))
    assert rows[0]["error"] == "503"
    assert rows[1]["error"] == "ConnectionError"


def test_audio_seconds_recorded(monkeypatch):
    fixed_today(monkeypatch, dt.date(2026, 12, 27))

    usage_log.record("whisper", "small", "hear", audio_seconds=3.25)

    assert rows_of(file_for(dt.date(2026, 12, 27)))[0]["audio_seconds"] == 3.25


def test_write_failure_never_breaks_the_caller(tmp_path, monkeypatch):
    blocker = tmp_path / "not_a_folder"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(usage_log, "DIR", blocker)   # a file where a folder should be

    usage_log.record("claude", "m", "chat")   # must not raise


def test_prune_deletes_files_older_than_90_days(monkeypatch):
    now = dt.date(2026, 12, 27)
    fixed_today(monkeypatch, now)
    usage_log.DIR.mkdir(parents=True, exist_ok=True)
    days = [now - dt.timedelta(days=n) for n in (0, 1, 89, 90, 95, 400)]
    for day in days:
        file_for(day).write_text("{}\n", encoding="utf-8")
    (usage_log.DIR / "notes.txt").write_text("keep", encoding="utf-8")

    removed = usage_log.prune(90)

    assert removed == 3
    kept = sorted(p.name for p in usage_log.DIR.iterdir())
    assert kept == sorted([file_for(now).name, file_for(days[1]).name, file_for(days[2]).name,
                           "notes.txt"])


def test_read_returns_only_the_requested_days(monkeypatch):
    now = dt.date(2026, 12, 27)
    fixed_today(monkeypatch, now)
    usage_log.record("claude", "old", "chat")
    old = file_for(now)
    old.rename(file_for(now - dt.timedelta(days=5)))
    usage_log.record("claude", "new", "chat")

    recent = usage_log.read(days=2)
    assert [row["model"] for row in recent] == ["new"]
    assert {row["model"] for row in usage_log.read(days=10)} == {"old", "new"}


def test_read_skips_damaged_lines(monkeypatch):
    now = dt.date(2026, 12, 27)
    fixed_today(monkeypatch, now)
    usage_log.DIR.mkdir(parents=True, exist_ok=True)
    file_for(now).write_text('{"model": "ok", "kind": "chat"}\nnot json\n', encoding="utf-8")

    assert [row["model"] for row in usage_log.read(days=5)] == ["ok"]


def test_summary_totals_per_model_and_kind(monkeypatch):
    now = dt.date(2026, 12, 27)
    fixed_today(monkeypatch, now)
    usage_log.record("claude", "haiku", "chat", tokens_in=100, tokens_out=50)
    usage_log.record("claude", "haiku", "chat", tokens_in=10, tokens_out=5, ok=False, error="503")
    usage_log.record("whisper", "small", "hear", audio_seconds=2.5)

    result = usage_log.summary(days=7)

    by_key = {(t["provider"], t["model"], t["kind"]): t for t in result["totals"]}
    chat = by_key[("claude", "haiku", "chat")]
    assert chat["calls"] == 2
    assert chat["tokens_in"] == 110 and chat["tokens_out"] == 55
    assert chat["errors"] == 1
    hear = by_key[("whisper", "small", "hear")]
    assert hear["audio_seconds"] == 2.5
    assert len(result["by_day"]) == 1
    assert result["by_day"][0]["calls"] == 3


def test_writes_from_several_threads_are_all_kept(monkeypatch):
    fixed_today(monkeypatch, dt.date(2026, 12, 27))

    def worker():
        for _ in range(25):
            usage_log.record("claude", "m", "chat", tokens_in=1)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(rows_of(file_for(dt.date(2026, 12, 27)))) == 200
