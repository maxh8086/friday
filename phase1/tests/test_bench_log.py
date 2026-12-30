"""
Benchmark fields of the turn log (v0.2.56): since_speech_ms, reply_echo, repeat_prev and barge_phase, and the
bench report (bench.py) that reads them. The turn log must never hold words: every new field is a number or a code.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_bench_log.py
"""

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import bargein   # noqa: E402
import bench     # noqa: E402
import server    # noqa: E402
import turnlog   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402  (the shared fixture)
from test_listening import speech, silence     # noqa: E402


def rows():
    return turnlog.read()


# ---------------------------------------------------------------------------
# The record rules for the new fields
# ---------------------------------------------------------------------------
def test_turn_accepts_the_new_fields_and_rounds_them():
    turn = turnlog.Turn("barge")
    turn.set(since_speech_ms=1234.6, reply_echo=0.98765, repeat_prev=0.4444, barge_phase="quiet")
    turn.finish("ok")
    row = rows()[0]
    assert row["since_speech_ms"] == 1235
    assert row["reply_echo"] == 0.988
    assert row["repeat_prev"] == 0.444
    assert row["barge_phase"] == "quiet"


def test_bad_values_for_the_new_fields_are_dropped():
    turn = turnlog.Turn("barge")
    turn.set(since_speech_ms="soon", reply_echo="high", repeat_prev=True, barge_phase="sideways")
    turn.finish("ok")
    row = rows()[0]
    for name in ("since_speech_ms", "reply_echo", "repeat_prev", "barge_phase"):
        assert name not in row
    turn2 = turnlog.Turn("barge")
    turn2.set(since_speech_ms=-5, reply_echo=1.7, repeat_prev=-0.2)
    turn2.finish("ok")
    row2 = rows()[1]
    assert row2["since_speech_ms"] == 0 and row2["reply_echo"] == 1.0 and row2["repeat_prev"] == 0.0


def test_no_word_of_the_request_is_written_by_the_new_fields():
    turn = turnlog.Turn("talk")
    turn.set(reply_echo=0.5, repeat_prev=0.25, since_speech_ms=10, barge_phase="playing",
             request="zorblax plimfa norquist", transcript="zorblax plimfa norquist")
    turn.finish("ok")
    text = json.dumps(rows()[0])
    assert "zorblax" not in text and "plimfa" not in text and "norquist" not in text


def test_reply_share_compares_normalized_words():
    spoken = "The weather in Paris is sunny."
    assert bargein.reply_share("the weather in paris is sunny", spoken) == 1.0
    assert bargein.reply_share("zorblax plimfa", spoken) == 0.0
    assert bargein.reply_share("weather zorblax", spoken) == 0.5
    assert bargein.reply_share("", spoken) is None           # empty transcript: nothing to share
    assert bargein.reply_share("weather", "") is None        # nothing spoken: omitted


def test_word_overlap_is_jaccard():
    assert bargein.word_overlap(frozenset("a b c".split()), frozenset("a b c".split())) == 1.0
    assert bargein.word_overlap(frozenset("a b".split()), frozenset("b c".split())) == 1 / 3


# ---------------------------------------------------------------------------
# Through the server
# ---------------------------------------------------------------------------
def test_reply_echo_is_high_when_the_transcript_copies_the_reply(env):
    j = env.j
    j.previous_sentence = "The weather in Paris is sunny today."
    j.current_sentence = ""
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = "the weather in paris is sunny today"
    run(env, lambda: asyncio.wait_for(j.start_listening(), TIMEOUT))
    row = [r for r in rows() if r["trigger"] == "talk"][0]
    assert row["reply_echo"] == 1.0


def test_reply_echo_is_zero_for_an_unrelated_transcript(env):
    j = env.j
    j.previous_sentence = "The weather in Paris is sunny today."
    j.current_sentence = ""
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = "zorblax plimfa norquist"
    run(env, lambda: asyncio.wait_for(j.start_listening(), TIMEOUT))
    row = [r for r in rows() if r["trigger"] == "talk"][0]
    assert row["reply_echo"] == 0.0
    assert "zorblax" not in json.dumps(row)


def test_reply_echo_is_omitted_when_nothing_was_spoken(env):
    j = env.j
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = "zorblax plimfa norquist"
    run(env, lambda: asyncio.wait_for(j.start_listening(), TIMEOUT))
    row = [r for r in rows() if r["trigger"] == "talk"][0]
    assert "reply_echo" not in row


def test_since_speech_is_omitted_before_friday_has_spoken(env):
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = "zorblax plimfa norquist"
    run(env, lambda: asyncio.wait_for(env.j.start_listening(), TIMEOUT))
    row = [r for r in rows() if r["trigger"] == "talk"][0]
    assert "since_speech_ms" not in row


def test_since_speech_counts_from_the_end_of_the_last_audio(env):
    env.j._playing = False
    env.j._tail_started = time.time() - 2.0
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = "zorblax plimfa norquist"
    run(env, lambda: asyncio.wait_for(env.j.start_listening(), TIMEOUT))
    row = [r for r in rows() if r["trigger"] == "talk"][0]
    assert 1900 <= row["since_speech_ms"] <= 2600


def test_since_speech_is_zero_while_audio_still_plays(env):
    env.j._playing = True
    env.j._tail_started = time.time() - 5.0
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = "zorblax plimfa norquist"
    run(env, lambda: asyncio.wait_for(env.j.start_listening(), TIMEOUT))
    row = [r for r in rows() if r["trigger"] == "talk"][0]
    assert row["since_speech_ms"] == 0


def test_barge_phase_is_recorded_for_a_talk_over_turn(env):
    env.j.barge.trigger_phase = "quiet"
    env.j._new_turn("barge").finish("ok")
    env.j.barge.trigger_phase = "playing"
    env.j._new_turn("barge").finish("ok")
    phases = [r.get("barge_phase") for r in rows()]
    assert phases == ["quiet", "playing"]


def test_barge_phase_is_absent_for_other_triggers(env):
    env.j.barge.trigger_phase = "playing"
    env.j._new_turn("typed").finish("ok")
    assert "barge_phase" not in rows()[0]


def test_repeated_request_has_repeat_prev_one(env):
    run(env, lambda: env.j.typed_request("zorblax plimfa norquist"))
    run(env, lambda: env.j.typed_request("zorblax plimfa norquist"))
    first, second = rows()
    assert "repeat_prev" not in first
    assert second["repeat_prev"] == 1.0


def test_different_request_has_low_repeat_prev(env):
    run(env, lambda: env.j.typed_request("zorblax plimfa norquist"))
    run(env, lambda: env.j.typed_request("zorblax tembrik"))
    assert rows()[1]["repeat_prev"] == 0.25


# ---------------------------------------------------------------------------
# The bench report (bench.py)
# ---------------------------------------------------------------------------
def _row(trigger="wake", outcome="ok", **fields):
    row = {"trigger": trigger, "outcome": outcome}
    row.update(fields)
    return row


def test_bench_summary_counts_answers_delay_self_hearing_and_repeats():
    data = [
        _row("wake", "ok", end_wait_s=1.0, first_audio_ms=1500),          # 2.5 s
        _row("wake", "nothing_heard"),
        _row("talk", "ok", end_wait_s=2.0, first_audio_ms=2000),          # 4.0 s
        _row("barge", "ok", barge_phase="playing", since_speech_ms=300, audio_s=2.0,
             end_wait_s=0.5, first_audio_ms=500),                          # self-hearing, 1.0 s
        _row("talk", "noise", reply_echo=0.9),                             # self-hearing (echo)
        _row("talk", "ok", repeat_prev=0.8, end_wait_s=1.0, first_audio_ms=1000),
    ]
    summary = bench.summarize(data)
    assert summary["turns"] == 6
    assert summary["per_trigger"]["wake"] == {"turns": 2, "answered": 1, "share_answered": 0.5}
    assert summary["per_trigger"]["talk"]["answered"] == 2
    assert summary["delay"]["n"] == 4
    assert summary["delay"]["under_3s"] == 0.75                           # 2.5, 4.0, 1.0, 2.0 -> 3 of 4
    assert summary["self_hearing"] == 2
    assert summary["repeats"] == 1


def test_bench_summary_is_safe_with_no_rows():
    summary = bench.summarize([])
    assert summary["turns"] == 0 and summary["delay"]["n"] == 0
    text = bench.format_summary(summary)
    assert "0" in text


def test_bench_format_names_the_sections():
    text = bench.format_summary(bench.summarize([_row("typed", "ok", end_wait_s=0.0, first_audio_ms=900)]))
    for word in ("Turns per trigger", "Felt delay", "Self-hearing", "Repeats"):
        assert word in text
