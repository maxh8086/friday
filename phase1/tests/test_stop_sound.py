"""
A stop word recognised by its sound during a reply (stopword.py, server.py). The templates are made from synthetic
"words" (tone sequences), never from recordings. The file goes to a temporary folder (conftest.py).

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_stop_sound.py
"""

import asyncio
import contextlib
import logging
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest  # noqa: E402
import bargein    # noqa: E402
import server     # noqa: E402
import stopword   # noqa: E402
from test_listening import env, run, TIMEOUT, RATE, fake_listener  # noqa: E402,F401  (env is a fixture)
from test_talk_over import _until  # noqa: E402


def word(freqs=(400, 900, 500), seconds_each=0.15, amplitude=0.3, seed=0):
    """A synthetic word: one tone per segment, in the given order, with a little noise."""
    rng = np.random.default_rng(seed)
    n = int(seconds_each * RATE)
    parts = []
    for freq in freqs:
        t = np.arange(n) / RATE
        parts.append(amplitude * np.sin(2 * np.pi * freq * t))
    clip = np.concatenate(parts).astype(np.float32)
    return clip + (0.002 * rng.standard_normal(clip.size)).astype(np.float32)


def templates_of(*clips):
    return [stopword.features(c) for c in clips]


# ----- the sound match ----------------------------------------------------------------------------------------------

def test_the_same_word_said_slightly_differently_matches():
    said = word(freqs=(400, 900, 500), amplitude=0.25, seed=1)
    saved = word(freqs=(400, 900, 500), seed=0)
    assert stopword.nearest(said, templates_of(saved)) < stopword.MATCH_DISTANCE


def test_a_different_word_does_not_match():
    other = word(freqs=(1800, 250, 2600, 300), seconds_each=0.1, seed=2)
    saved = word(freqs=(400, 900, 500), seed=0)
    assert stopword.nearest(other, templates_of(saved)) >= stopword.MATCH_DISTANCE


def test_a_clip_longer_than_max_seconds_is_never_matched():
    one = word(freqs=(400, 900, 500))                  # 0.45 s
    longer = np.tile(one, 8)                           # 3.6 s: over MAX_SECONDS
    assert stopword.MAX_SECONDS == 3.0
    assert stopword.nearest(longer, templates_of(longer)) == 99.0


def test_silence_never_matches():
    saved = word(freqs=(400, 900, 500), seed=0)
    assert stopword.nearest(np.zeros(2 * RATE, np.float32), templates_of(saved)) == 99.0


def test_too_short_speech_has_no_features():
    assert stopword.features(word(freqs=(400,), seconds_each=0.05)) is None


def test_no_templates_means_not_comparable():
    assert stopword.nearest(word(), []) == 99.0


def test_distance_equals_the_reference_dynamic_time_warping():
    rng = np.random.default_rng(3)
    x, y = rng.standard_normal((9, 12)), rng.standard_normal((11, 12))
    cost = np.linalg.norm(x[:, None] - y[None], axis=2)
    total = np.full((len(x) + 1, len(y) + 1), np.inf)
    total[0, 0] = 0
    for i in range(1, len(x) + 1):
        for j in range(1, len(y) + 1):
            total[i, j] = cost[i - 1, j - 1] + min(total[i - 1, j], total[i, j - 1], total[i - 1, j - 1])
    expected = total[-1, -1] / (len(x) + len(y))
    assert stopword.distance(x, y) == pytest.approx(expected, rel=1e-9)


def test_distance_of_clips_whose_lengths_differ_too_much_is_99():
    assert stopword.distance(np.zeros((10, 12)), np.zeros((30, 12))) == 99.0


def test_nearest_over_ten_templates_takes_under_100_ms():
    saved = [word(freqs=(400 + 10 * k, 900, 500), seed=k) for k in range(10)]
    templates = templates_of(*saved)
    said = word(freqs=(410, 905, 505), seconds_each=0.6, seed=9)    # about 1.8 s
    stopword.nearest(said, templates)                               # warm up
    started = time.perf_counter()
    stopword.nearest(said, templates)
    assert time.perf_counter() - started < 0.1


# ----- saving and loading ------------------------------------------------------------------------------------------

def test_save_then_load_keeps_features_and_no_audio(tmp_path):
    clip = word(freqs=(400, 900, 500))
    path = tmp_path / "stop.bin"
    assert stopword.save([clip], path) == 1
    loaded = stopword.load(path)
    assert len(loaded) == 1
    assert loaded[0].ndim == 2 and loaded[0].shape[1] == 12
    assert all(len(t) != clip.size for t in loaded)
    assert stopword.nearest(clip, loaded) < stopword.MATCH_DISTANCE


def test_save_skips_clips_without_speech_and_writes_nothing_when_none_is_usable(tmp_path):
    path = tmp_path / "stop.bin"
    assert stopword.save([np.zeros(RATE, np.float32)], path) == 0
    assert not path.exists()


def test_a_missing_file_loads_as_no_templates(tmp_path):
    assert stopword.load(tmp_path / "none.bin") == []


def test_a_corrupt_file_loads_as_no_templates(tmp_path):
    path = tmp_path / "stop.bin"
    path.write_bytes(b"this is not a protected file")
    assert stopword.load(path) == []


# ----- the server ----------------------------------------------------------------------------------------------------

def _save_templates(clip):
    assert stopword.save([clip]) == 1


def _barge(env, monkeypatch, heard, utterance):
    """One talk-over capture during a reply; every hearing with kind 'wake' gives `heard`."""
    calls = []

    def transcribe(whisper, audio, kind="hear", english_only=False, **more):
        calls.append(kind)
        return heard
    monkeypatch.setattr(server.talk, "transcribe", transcribe)
    j = env.j
    j.state, j.busy, j.current_sentence = "speaking", True, "पहला point यह है."
    j._answer_interrupt = _no_answer

    async def body():
        await asyncio.wait_for(j._handle_barge(utterance, j.barge.aborts), TIMEOUT)
        await asyncio.sleep(0.05)
    run(env, body)
    return j, calls


async def _no_answer(core):
    return None


def test_a_matching_talk_over_cuts_the_reply_whatever_the_transcript_says(env, monkeypatch):
    said = word(freqs=(400, 900, 500), amplitude=0.25, seed=1)
    _save_templates(word(freqs=(400, 900, 500), seed=0))
    j, _ = _barge(env, monkeypatch, heard="you", utterance=said)
    assert j.stop_speaking is True


def test_no_templates_leaves_the_reply_unchanged(env, monkeypatch):
    said = word(freqs=(400, 900, 500), seed=1)
    j, _ = _barge(env, monkeypatch, heard="you", utterance=said)
    assert j.stop_speaking is False


def test_a_transcript_that_is_already_a_stop_is_not_checked_by_sound(env, monkeypatch):
    _save_templates(word(freqs=(400, 900, 500), seed=0))
    seen = []
    monkeypatch.setattr(stopword, "nearest", lambda audio, templates: seen.append(1) or 99.0)
    j, _ = _barge(env, monkeypatch, heard="ruko", utterance=word(freqs=(400, 900, 500), seed=1))
    assert j.stop_speaking is True
    assert seen == []


def test_templates_are_loaded_once(env, monkeypatch):
    _save_templates(word(freqs=(400, 900, 500), seed=0))
    loads = []
    real_load = stopword.load
    monkeypatch.setattr(stopword, "load", lambda path=None: loads.append(1) or real_load(path))
    j, _ = _barge(env, monkeypatch, heard="hmm", utterance=word(freqs=(1800, 250), seed=1))
    j._stop_by_sound(word(freqs=(400, 900, 500), seed=1), 0.0)
    assert len(loads) == 1


def test_a_matching_error_counts_as_no_match_and_logs_the_type_only(env, monkeypatch, caplog):
    _save_templates(word(freqs=(400, 900, 500), seed=0))

    def broken(audio, templates):
        raise RuntimeError("secret words 12345")
    monkeypatch.setattr(stopword, "nearest", broken)
    caplog.set_level(logging.INFO)
    j, _ = _barge(env, monkeypatch, heard="hmm", utterance=word(freqs=(400, 900, 500), seed=1))
    assert j.stop_speaking is False
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "RuntimeError" in text
    assert "secret words" not in text


def test_each_checked_utterance_logs_one_distance_line_without_words(env, monkeypatch, caplog):
    _save_templates(word(freqs=(400, 900, 500), seed=0))
    caplog.set_level(logging.INFO)
    _barge(env, monkeypatch, heard="hmm", utterance=word(freqs=(400, 900, 500), seed=1))
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("stop sound:")]
    assert len(lines) == 1
    assert "match True" in lines[0]
    assert "hmm" not in lines[0]


def test_the_wake_loop_cuts_a_reply_by_a_matching_sound(env, monkeypatch):
    _save_templates(word(freqs=(400, 900, 500), seed=0))
    fake_listener([word(freqs=(400, 900, 500), amplitude=0.25, seed=1)], monkeypatch)
    env.transcribe_impl = lambda n: "hmm"
    j = env.j
    j.state, j.busy = "speaking", True

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: j.stop_speaking)(), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)
    assert j.stop_speaking is True


def test_the_sound_is_not_used_while_idle(env, monkeypatch):
    _save_templates(word(freqs=(400, 900, 500), seed=0))
    fake_listener([word(freqs=(400, 900, 500), seed=1)], monkeypatch)
    env.transcribe_impl = lambda n: "hmm"
    j = env.j
    checked = []
    real_check = j._stop_by_sound
    j._stop_by_sound = lambda utterance, skip_head: checked.append(1) or real_check(utterance, skip_head)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: len(env.transcribe_calls) >= 1)(), TIMEOUT)
            await asyncio.sleep(0.2)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)
    assert checked == []
    assert j.stop_speaking is False
