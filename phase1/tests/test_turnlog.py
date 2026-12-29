"""
Turn log (turnlog.py): one record per turn in data\\turns\\turns-YYYY-MM-DD.jsonl, kept 90 days.

Unit tests cover the record rules; the server tests drive Friday through its real paths with the fakes
from test_listening.py (env fixture) and check the outcome written for each turn.
Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_turnlog.py
"""

import asyncio
import datetime as dt
import json
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))
import turnlog      # noqa: E402
import usage_log    # noqa: E402
import hearing      # noqa: E402
import local_chat   # noqa: E402
import llama        # noqa: E402
import server       # noqa: E402
from test_listening import env, run, speech, silence, toasts, TIMEOUT   # noqa: F401,E402


def rows():
    return turnlog.read()


def finished(trigger="typed"):
    return turnlog.Turn(trigger)


# ---------------------------------------------------------------------------
# Record rules
# ---------------------------------------------------------------------------
def test_record_has_schema_id_time_version_and_outcome():
    turn = finished("typed")
    turn.finish("ok")
    (row,) = rows()
    assert row["schema"] == 1
    assert row["version"] == turnlog.VERSION == "0.2.50"
    assert row["id"] == turn.id and len(row["id"]) == 8
    assert row["trigger"] == "typed"
    assert row["outcome"] == "ok"
    assert dt.datetime.fromisoformat(row["ts"])   # local time, ISO format


def test_finish_writes_exactly_once():
    turn = finished()
    assert turn.finish("ok") is True
    assert turn.finish("error", error="late") is False
    turn.set(route="instant")                         # changes after finish are ignored
    assert len(rows()) == 1
    assert rows()[0]["outcome"] == "ok"
    assert "route" not in rows()[0]


def test_unknown_outcome_and_trigger_become_codes_that_are_allowed():
    turn = turnlog.Turn("shouting at the cat")
    turn.finish("whatever")
    row = rows()[0]
    assert row["trigger"] == ""
    assert row["outcome"] == "error"


def test_write_failure_never_raises(monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(turnlog, "_append", boom)
    turn = finished()
    turn.set(peak_rms=0.5)
    assert turn.finish("ok") is False                 # reported as not written, no exception


def test_no_text_field_can_be_stored():
    turn = finished("talk")
    turn.set(route="what is the weather in Paris", model="tell me a joke", engine="secret reply text",
             cut="stop", hear_engine="gemma", hear_fallback="a long message from the server",
             listen_end="silence", script="latin", words_after_name=4)
    turn.set(request="my password is hunter2", reply="sure", transcript="hello", path="C:/x/y")
    turn.finish("ok")
    row = rows()[0]
    assert "route" not in row and "model" not in row and "engine" not in row   # dropped, not stored
    assert "hear_fallback" not in row
    assert row["cut"] == "stop" and row["hear_engine"] == "gemma"
    assert row["listen_end"] == "silence" and row["script"] == "latin"
    assert row["words_after_name"] == 4
    for name in ("request", "reply", "transcript", "path"):
        assert name not in row
    assert "hunter2" not in json.dumps(row)


def test_short_codes_and_model_names_are_kept():
    turn = finished()
    turn.set(route="claude", engine="claude", model="claude-haiku-5-5", error="RuntimeError")
    turn.finish("error", error="RuntimeError")
    row = rows()[0]
    assert row["route"] == "claude" and row["model"] == "claude-haiku-5-5"
    assert row["error"] == "RuntimeError"


def test_numbers_are_rounded_and_bad_numbers_dropped():
    turn = finished()
    turn.set(audio_s=2.123456, peak_rms="loud", noise_rms=True, speak_ms=-5)
    turn.finish("ok")
    row = rows()[0]
    assert row["audio_s"] == 2.123
    assert "peak_rms" not in row and "noise_rms" not in row
    assert row["speak_ms"] == 0


def test_stage_timing_sets_ms_field():
    turn = finished()
    turn.stage_start("hear")
    turn.stage_end("hear")
    turn.finish("ok")
    assert rows()[0]["hear_ms"] >= 0


def test_new_turn_finishes_the_previous_one_first():
    first = finished("talk")
    turnlog.begin(first)
    second = finished("barge")
    turnlog.begin(second, previous_outcome="cancelled")
    assert [r["outcome"] for r in rows()] == ["cancelled"]
    assert rows()[0]["id"] == first.id
    turnlog.current().finish("ok")
    assert [r["id"] for r in rows()] == [first.id, second.id]


# ---------------------------------------------------------------------------
# Files, pruning and the report
# ---------------------------------------------------------------------------
def test_one_file_per_local_day(monkeypatch):
    monkeypatch.setattr(turnlog, "today", lambda: dt.date(2026, 12, 28))
    finished().finish("ok")
    assert (turnlog.DIR / "turns-2026-12-28.jsonl").exists()


def test_prune_keeps_ninety_days(monkeypatch):
    base = dt.date(2026, 12, 28)
    monkeypatch.setattr(turnlog, "today", lambda: base)
    for days_back in (0, 89, 90, 400):
        day = base - dt.timedelta(days=days_back)
        turnlog.DIR.mkdir(parents=True, exist_ok=True)
        (turnlog.DIR / ("turns-%s.jsonl" % day.isoformat())).write_text("{}\n", encoding="utf-8")
    removed = turnlog.prune()
    names = sorted(p.name for p in turnlog.DIR.glob("turns-*.jsonl"))
    assert removed == 2
    assert names == ["turns-2026-09-30.jsonl", "turns-2026-12-28.jsonl"]


def test_maybe_prune_runs_once_a_day(monkeypatch):
    monkeypatch.setattr(turnlog, "today", lambda: dt.date(2026, 12, 28))
    assert turnlog.maybe_prune() == 0
    calls = []
    monkeypatch.setattr(turnlog, "prune", lambda days=turnlog.KEEP_DAYS: calls.append(days) or 0)
    turnlog._pruned_on = None
    turnlog.maybe_prune()
    turnlog.maybe_prune()
    assert calls == [turnlog.KEEP_DAYS]


def test_report_counts_outcomes_fallbacks_and_false_wakes(monkeypatch):
    monkeypatch.setattr(turnlog, "today", lambda: dt.date(2026, 12, 28))
    for outcome, fallback, trigger in (("ok", "", "wake"), ("nothing_heard", "timeout", "wake"),
                                       ("nothing_heard", "", "talk"), ("busy", "busy", "typed")):
        turn = turnlog.Turn(trigger)
        turn.set(hear_fallback=fallback, hear_ms=120)
        turn.finish(outcome)
    text = turnlog.report(7)
    assert "ok" in text and "nothing_heard" in text and "busy" in text
    assert "timeout" in text and "busy" in text
    assert "false wakes" in text and "1" in text
    assert "120" in text                               # the median of hear_ms


def test_report_is_text_when_nothing_is_recorded():
    assert "no turns" in turnlog.report(7).lower()


def test_report_command_line(monkeypatch, capsys):
    monkeypatch.setattr(turnlog, "today", lambda: dt.date(2026, 12, 28))
    finished().finish("ok")
    turnlog.main(["--days", "7"])
    assert "ok" in capsys.readouterr().out


# ---------------------------------------------------------------------------
# Hearing fallback and usage rows
# ---------------------------------------------------------------------------
def test_hearing_reports_busy_as_fallback(monkeypatch):
    monkeypatch.setattr(hearing, "busy", lambda: True)
    info = {}
    assert hearing.transcribe(b"\x00" * 10, info=info) is None
    assert info["fallback"] == "busy"


def test_hearing_fallback_codes(monkeypatch):
    import local_chat
    monkeypatch.setattr(hearing, "busy", lambda: False)
    monkeypatch.setattr(hearing, "has_speech", lambda audio: True)
    monkeypatch.setattr(hearing, "preload", lambda: None)
    import numpy as np
    clip = np.ones(16000, dtype=np.float32) * 0.1

    def down(path, body=None, timeout=10):
        raise local_chat.LocalError("Ollama isn't running.")
    monkeypatch.setattr(local_chat, "request", down)
    info = {}
    assert hearing.transcribe(clip, info=info) is None
    assert info["fallback"] == "down"

    def slow(path, body=None, timeout=10):
        raise TimeoutError("timed out")
    monkeypatch.setattr(local_chat, "request", slow)
    info = {}
    hearing.transcribe(clip, info=info)
    assert info["fallback"] == "timeout"

    def broken(path, body=None, timeout=10):
        raise ValueError("bad json")
    monkeypatch.setattr(local_chat, "request", broken)
    info = {}
    hearing.transcribe(clip, info=info)
    assert info["fallback"] == "error"


def test_hearing_without_info_keeps_the_return_value(monkeypatch):
    monkeypatch.setattr(hearing, "busy", lambda: True)
    assert hearing.transcribe(b"\x00" * 10) is None
    assert hearing.take_fallback() == "busy"
    assert hearing.take_fallback() == ""             # taken once


def test_usage_row_carries_turn_id_and_duration(tmp_path):
    usage_log.record("kokoro", "local", "speak", audio_seconds=1.0, duration_ms=340, turn="abc12345")
    row = usage_log.read()[0]
    assert row["turn"] == "abc12345"
    assert row["duration_ms"] == 340


def test_usage_error_filter_is_named_short_error():
    assert usage_log.short_error("503") == "503"
    assert usage_log.short_error(ValueError("secret key sk-123")) == "ValueError"
    assert usage_log.short_error("sk-123 leaked text") == "error"


def test_kokoro_usage_has_duration_from_the_server(env, monkeypatch):
    seen = []
    monkeypatch.setattr(server.usage_log, "record", lambda *a, **k: seen.append((a, k)))
    j = env.j
    j.kokoro = object()
    def slow_synthesis(kokoro, sentence):
        time.sleep(0.05)                             # the real call takes time; the row must say so
        return [0.0] * 24000, 24000
    monkeypatch.setattr(server.talk, "synthesize_local", slow_synthesis)
    monkeypatch.setattr(j, "_play_sentence", lambda samples, rate: True)
    run(env, lambda: asyncio.to_thread(server.Friday.speak, j, "Hello there."))   # the real method (env replaces it)
    speaks = [(a, k) for a, k in seen if a[:3] == ("kokoro", "local", "speak")]
    assert speaks
    assert speaks[0][1]["duration_ms"] >= 30


# ---------------------------------------------------------------------------
# Outcomes through the server
# ---------------------------------------------------------------------------
def test_typed_request_ok_is_recorded(env):
    run(env, lambda: env.j.typed_request("what time is it"))
    (row,) = rows()
    assert row["trigger"] == "typed"
    assert row["outcome"] == "ok"
    assert row["schema"] == 1
    assert "what time is it" not in json.dumps(row)


def test_error_in_handle_is_recorded_as_error(env, monkeypatch):
    def broken(text):
        raise RuntimeError("boom with secret")
    monkeypatch.setattr(server.router, "route", broken)
    run(env, lambda: env.j.typed_request("tell me something"))
    (row,) = rows()
    assert row["outcome"] == "error"
    assert row["error"] == "RuntimeError"
    assert "secret" not in json.dumps(row)


def test_busy_refusal_is_recorded_as_busy(env):
    async def body():
        env.j.busy = True
        await env.j.handle("hello", source="typed")
        env.j.busy = False
    run(env, body)
    (row,) = rows()
    assert row["outcome"] == "busy"
    assert any("busy" in str(t.get("text", "")).lower() or t.get("text") for t in toasts(env))


def test_nothing_heard_is_recorded_when_the_clip_is_empty(env):
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = ""
    run(env, lambda: env.j.start_listening())
    (row,) = rows()
    assert row["trigger"] == "talk"
    assert row["outcome"] == "nothing_heard"
    assert row["listen_end"] == "silence"
    assert row["audio_s"] > 0


def test_nothing_at_all_is_recorded_as_nothing_heard(env):
    env.blocks = silence(9.0)
    run(env, lambda: env.j.start_listening())
    (row,) = rows()
    assert row["outcome"] == "nothing_heard"
    assert row["listen_end"] == "nothing"


def test_hearing_fallback_reaches_the_record(env, monkeypatch):
    env.blocks = speech(1.0) + silence(3.0)

    def fake_hear_result(whisper, audio, kind="hear", english=False):
        hearing._state.fallback = "timeout"          # what hearing.transcribe leaves for the caller
        return ""
    monkeypatch.setattr(server.talk, "transcribe", fake_hear_result)
    run(env, lambda: env.j.start_listening())
    (row,) = rows()
    assert row["hear_fallback"] == "timeout"


def test_cancel_while_listening_is_recorded_as_cancelled(env):
    env.blocks = []                                  # no sound: the listen stays open until Stop

    async def body():
        task = asyncio.ensure_future(env.j.start_listening())
        await asyncio.sleep(0.2)
        await env.j.cancel()
        await asyncio.wait_for(task, TIMEOUT)
    run(env, body)
    (row,) = rows()
    assert row["outcome"] == "cancelled"


def test_a_turn_talked_over_by_a_new_one_is_cancelled(env, monkeypatch):
    async def body():
        turnlog.begin(turnlog.Turn("talk"))
        await env.j.typed_request("what time is it")
    run(env, body)
    outcomes = [r["outcome"] for r in rows()]
    assert outcomes[0] == "cancelled"
    assert outcomes[-1] == "ok"


def test_server_logging_uses_a_rotating_file_handler(monkeypatch, tmp_path):
    import logging.handlers
    monkeypatch.setattr(server, "DATA", tmp_path / "data")
    server.log.handlers = [h for h in server.log.handlers if not isinstance(h, logging.FileHandler)]
    server.setup_logging()
    handlers = [h for h in server.log.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
    assert handlers and handlers[0].maxBytes == 5 * 1024 * 1024 and handlers[0].backupCount == 5
    for handler in handlers:
        server.log.removeHandler(handler)
        handler.close()


# ---------------------------------------------------------------------------
# Review fixes
# ---------------------------------------------------------------------------
def test_refused_talk_press_leaves_the_open_reply_intact(env):
    reply = env.j._new_turn("typed")
    env.j.busy = True
    run(env, lambda: env.j.start_listening())
    env.j.busy = False
    assert env.j.turn is reply and not reply.done
    assert [r["outcome"] for r in rows()] == ["busy"]          # the refused press has its own record
    env.j._finish_turn("ok", turn=reply)
    assert [r["outcome"] for r in rows()] == ["busy", "ok"]
    assert rows()[1]["id"] == reply.id


def test_refused_typed_request_leaves_the_open_reply_intact(env):
    reply = env.j._new_turn("typed")
    env.j.busy = True
    run(env, lambda: env.j.handle("hello there", source="typed"))
    env.j.busy = False
    assert env.j.turn is reply and not reply.done
    assert [r["outcome"] for r in rows()] == ["busy"]


def test_first_audio_is_recorded_for_a_typed_request(env, monkeypatch):
    monkeypatch.setattr(server.talk, "synthesize_local", lambda kokoro, sentence: ([0.0] * 2400, 24000))
    env.j.kokoro = object()
    env.j.speak_reply = lambda text: server.Friday.speak(env.j, text)
    run(env, lambda: env.j.typed_request("tell me a joke"))
    (row,) = rows()
    assert row["outcome"] == "ok"
    assert "first_audio_ms" in row


def test_talk_button_ending_the_round_is_listen_end_hand(env):
    env.blocks = []

    async def body():
        task = asyncio.ensure_future(env.j.start_listening())
        await asyncio.sleep(0.2)
        env.j.sent_by_hand = True
        await env.j.stop_listening()
        await asyncio.wait_for(task, TIMEOUT)
    run(env, body)
    (row,) = rows()
    assert row["listen_end"] == "hand"
    assert "audio_s" in row and "peak_rms" in row and "end_wait_s" in row


def test_cancel_sets_listen_end_and_listening_stats(env):
    env.blocks = []

    async def body():
        task = asyncio.ensure_future(env.j.start_listening())
        await asyncio.sleep(0.2)
        await env.j.cancel()
        await asyncio.wait_for(task, TIMEOUT)
    run(env, body)
    (row,) = rows()
    assert row["outcome"] == "cancelled" and row["listen_end"] == "cancel"
    assert "audio_s" in row and "noise_rms" in row


def test_cut_reply_marks_talk_over_and_leaves_the_record_open(env):
    reply = env.j._new_turn("typed")
    env.j.state = "speaking"
    env.j._cut_reply()
    env.j.state = "idle"
    assert not reply.done and rows() == []
    assert reply.has("cut")
    reply.finish("ok")
    assert rows()[0]["cut"] == "talk_over"


def test_close_command_is_recorded_as_command(env):
    run(env, lambda: env.j.typed_request("close the conversation"))
    (row,) = rows()
    assert row["route"] == "command"
    assert "engine" not in row and "model" not in row


def test_one_word_follow_up_is_recorded_as_noise(env, monkeypatch):
    async def stay_open(self, why):
        return None
    monkeypatch.setattr(server.Friday, "_listen_again_in_window", stay_open)
    env.j._new_turn("follow_up")
    run(env, lambda: env.j._followup_heard("hmm"))
    (row,) = rows()
    assert row["trigger"] == "follow_up" and row["outcome"] == "noise"


def test_other_voice_in_a_follow_up_is_recorded(env, monkeypatch):
    async def stay_open(self, why):
        return None
    monkeypatch.setattr(server.Friday, "_listen_again_in_window", stay_open)
    env.j.voice_lock = SimpleNamespace(locked=True, accepts=lambda *a, **k: False, end=lambda: None)
    env.j._new_turn("follow_up")
    run(env, lambda: env.j._followup_heard("what is the weather today", np.zeros(1600, np.float32)))
    (row,) = rows()
    assert row["outcome"] == "other_voice"


def test_closing_phrase_in_a_follow_up_is_ok(env, monkeypatch):
    env.j.voice_lock = SimpleNamespace(locked=False, end=lambda: None)
    env.j._new_turn("follow_up")
    run(env, lambda: env.j._followup_heard("thanks"))
    (row,) = rows()
    assert row["outcome"] == "ok"


def _gemma(monkeypatch, content=None, error=None, long=False):
    monkeypatch.setattr(hearing, "busy", lambda: False)
    monkeypatch.setattr(hearing, "has_speech", lambda audio: True)
    monkeypatch.setattr(hearing, "preload", lambda: None)

    def request(path, body=None, timeout=10):
        if error is not None:
            raise error
        return {"raw": True}
    monkeypatch.setattr(local_chat, "request", request)
    monkeypatch.setattr(hearing.llama, "reply", lambda raw: {"content": content})
    seconds = hearing.MAX_CLIP_SECONDS + 5 if long else 1
    return np.ones(int(seconds * hearing.SAMPLE_RATE), np.float32) * 0.1


def test_gemma_answer_on_a_long_clip_is_recorded_as_gemma(monkeypatch):
    clip = _gemma(monkeypatch, content="hello there", long=True)
    info = {}
    assert hearing.transcribe(clip, info=info)
    assert info["engine"] == "gemma"


def test_gemma_empty_reply_is_recorded_as_whisper(monkeypatch):
    clip = _gemma(monkeypatch, content="")
    info = {}
    assert hearing.transcribe(clip, info=info) is None
    assert info["fallback"] == "empty"
    assert info.get("engine", "whisper") == "whisper"


def test_slow_llama_server_is_a_timeout(monkeypatch):
    clip = _gemma(monkeypatch, error=local_chat.LocalError("llama-server took too long to answer."))
    info = {}
    hearing.transcribe(clip, info=info)
    assert info["fallback"] == "timeout"


def test_open_turn_id_fills_usage_rows_except_wake_checks():
    turn = turnlog.Turn("typed")
    turnlog.begin(turn)
    usage_log.record("claude", "m", "chat")
    usage_log.record("whisper", "local", "wake", audio_seconds=0.5)
    turn.finish("ok")
    found = usage_log.read()
    assert found[0]["turn"] == turn.id
    assert found[1]["turn"] == ""
