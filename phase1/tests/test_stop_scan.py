"""
Stop-sound scan during a reply (stopword.Scanner, server.Friday._scan_block / _end_stop_scan).

While a reply plays, the microphone blocks are matched against the saved stop-word sounds on a cadence of their own,
not only after the barge-in detector triggers. Mode FRIDAY_STOP_SCAN: "log" (default) only logs numbers; "on" also
cuts the reply on the first match; "off" does nothing. Synthetic sounds and temporary files only.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_stop_scan.py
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
import server     # noqa: E402
import stopword   # noqa: E402
from test_listening import env, run, TIMEOUT, RATE  # noqa: E402,F401  (env is a fixture)
from test_stop_sound import word  # noqa: E402
from test_talk_over import _until  # noqa: E402

BLOCK = RATE // 10


def silence(seconds):
    return np.zeros(int(seconds * RATE), np.float32)


def loud(seconds, seed=3):
    rng = np.random.default_rng(seed)
    return (0.2 * rng.standard_normal(int(seconds * RATE))).astype(np.float32)


def blocks_of(audio):
    return [audio[i:i + BLOCK] for i in range(0, len(audio), BLOCK)]


def scan_all(scanner, audio, templates_checked=None):
    """Feeds the audio to a bare Scanner and checks each due cadence, as the server does (synchronously)."""
    for block in blocks_of(audio):
        if scanner.feed(block):
            windows = scanner.windows()
            if windows:
                scanner.note(scanner.check(windows), len(windows))


# --- stopword.Scanner -------------------------------------------------------------------------------------------

def test_windows_are_the_last_0_6_0_9_and_1_2_seconds():
    scanner = stopword.Scanner([])
    for block in blocks_of(loud(1.2)):
        scanner.feed(block)
    assert [len(w) for w in scanner.windows()] == [9600, 14400, 19200]


def test_a_short_buffer_gives_only_the_windows_it_is_long_enough_for():
    scanner = stopword.Scanner([])
    for block in blocks_of(loud(0.6)):
        scanner.feed(block)
    assert [len(w) for w in scanner.windows()] == [9600]
    for block in blocks_of(loud(0.3, seed=4)):
        scanner.feed(block)
    assert [len(w) for w in scanner.windows()] == [9600, 14400]


def test_the_buffer_keeps_only_the_last_1_2_seconds():
    scanner = stopword.Scanner([])
    for block in blocks_of(loud(3.0)):
        scanner.feed(block)
    assert scanner.buffer.size == 19200


def test_a_check_is_due_every_two_blocks():
    scanner = stopword.Scanner([])
    due = [scanner.feed(block) for block in blocks_of(loud(1.0))]
    assert due == [False, True] * 5


def test_windows_are_copies_not_views():
    scanner = stopword.Scanner([])
    for block in blocks_of(loud(1.2)):
        scanner.feed(block)
    window = scanner.windows()[0]
    window[:] = 0.0
    assert np.any(scanner.buffer != 0.0)


def test_quiet_audio_gives_no_windows():
    scanner = stopword.Scanner([stopword.features(word(seed=0))])
    for block in blocks_of(silence(1.2)):
        scanner.feed(block)
    assert scanner.windows() == []
    assert scanner.check([]) == stopword.NOT_COMPARABLE


def test_no_templates_means_not_comparable():
    scanner = stopword.Scanner([])
    for block in blocks_of(loud(1.2)):
        scanner.feed(block)
    assert scanner.check(scanner.windows()) == stopword.NOT_COMPARABLE


def test_a_planted_word_in_a_stream_is_matched():
    scanner = stopword.Scanner([stopword.features(word(seed=0))])
    stream = np.concatenate([silence(0.5), word(seed=1, amplitude=0.25), silence(0.8)])
    scan_all(scanner, stream)
    stats = scanner.take()
    assert stats["matches"] >= 1
    assert stats["best"] < stopword.MATCH_DISTANCE


def test_a_different_word_in_a_stream_is_not_matched():
    scanner = stopword.Scanner([stopword.features(word(seed=0))])
    stream = np.concatenate([silence(0.5), word(freqs=(1800, 250), seed=1), silence(0.8)])
    scan_all(scanner, stream)
    stats = scanner.take()
    assert stats["matches"] == 0


def test_take_returns_the_counts_once_then_resets():
    scanner = stopword.Scanner([stopword.features(word(seed=0))])
    assert scanner.take() is None                       # nothing checked
    stream = np.concatenate([silence(0.3), word(seed=1, amplitude=0.25), silence(0.8)])
    scan_all(scanner, stream)
    stats = scanner.take()
    assert set(stats) == {"windows", "best", "matches"}
    assert stats["windows"] >= 1
    assert scanner.take() is None
    assert scanner.buffer.size == 0


def test_note_counts_windows_and_checks():
    scanner = stopword.Scanner([])
    scanner.note(1.0, 3)
    scanner.note(3.0, 2)
    assert scanner.take() == {"windows": 5, "best": 1.0, "matches": 1}


# --- server ----------------------------------------------------------------------------------------------------

async def _feed(j, audio):
    """Feeds the audio to the server's scan as the microphone thread would, letting the loop run in between."""
    for block in blocks_of(audio):
        j._scan_block(block)
        await asyncio.sleep(0.002)
    await asyncio.wait_for(_until(lambda: j._scan_task is None or j._scan_task.done())(), TIMEOUT)


def _templates(monkeypatch, tmp_path):
    assert stopword.save([word(seed=0)]) == 1


def _playing(j):
    j._playing = True


def test_mode_defaults_to_log_and_unknown_values_are_log(monkeypatch):
    monkeypatch.delenv("FRIDAY_STOP_SCAN", raising=False)
    assert server.stop_scan_mode() == "log"
    monkeypatch.setenv("FRIDAY_STOP_SCAN", "banana")
    assert server.stop_scan_mode() == "log"
    monkeypatch.setenv("FRIDAY_STOP_SCAN", " ON ")
    assert server.stop_scan_mode() == "on"
    monkeypatch.setenv("FRIDAY_STOP_SCAN", "off")
    assert server.stop_scan_mode() == "off"


def test_log_mode_counts_and_logs_but_does_not_cut(env, monkeypatch, caplog):
    monkeypatch.setenv("FRIDAY_STOP_SCAN", "log")
    _templates(monkeypatch, None)
    caplog.set_level(logging.INFO)
    j = env.j
    _playing(j)
    cuts = []
    monkeypatch.setattr(j, "_cut_reply", lambda **kw: cuts.append(kw))

    async def body():
        j._loop = asyncio.get_running_loop()
        await _feed(j, np.concatenate([silence(0.3), word(seed=1, amplitude=0.25), silence(0.8)]))
        j._playing = False
        j._end_stop_scan()

    run(env, body)
    assert cuts == []
    assert j.stop_speaking is False
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("stop scan: windows")]
    assert len(lines) == 1
    assert "matches 0" not in lines[0]


def test_on_mode_cuts_the_reply_once(env, monkeypatch, caplog):
    monkeypatch.setenv("FRIDAY_STOP_SCAN", "on")
    _templates(monkeypatch, None)
    caplog.set_level(logging.INFO)
    j = env.j
    _playing(j)
    cuts = []
    real_cut = j._cut_reply
    monkeypatch.setattr(j, "_cut_reply", lambda **kw: cuts.append(kw) or real_cut(**kw))

    async def body():
        j._loop = asyncio.get_running_loop()
        await _feed(j, np.concatenate([silence(0.3), word(seed=1, amplitude=0.25), silence(0.8)]))
        await _feed(j, np.concatenate([word(seed=1, amplitude=0.25), silence(0.8)]))

    run(env, body)
    assert len(cuts) == 1
    assert j.stop_speaking is True
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "stop scan: stopped the reply (distance" in text


def test_off_mode_does_nothing(env, monkeypatch):
    monkeypatch.setenv("FRIDAY_STOP_SCAN", "off")
    _templates(monkeypatch, None)
    checked = []
    monkeypatch.setattr(stopword, "nearest", lambda audio, templates: checked.append(1) or 0.0)
    j = env.j
    _playing(j)

    async def body():
        j._loop = asyncio.get_running_loop()
        await _feed(j, word(seed=1))

    run(env, body)
    assert j._scan is None
    assert checked == []


def test_no_templates_does_nothing(env, monkeypatch):
    monkeypatch.setenv("FRIDAY_STOP_SCAN", "log")
    j = env.j
    _playing(j)

    async def body():
        j._loop = asyncio.get_running_loop()
        await _feed(j, word(seed=1))

    run(env, body)
    assert j._scan is None


def test_not_fed_while_idle_or_in_the_tail(env, monkeypatch):
    monkeypatch.setenv("FRIDAY_STOP_SCAN", "log")
    _templates(monkeypatch, None)
    j = env.j

    async def body():
        j._loop = asyncio.get_running_loop()
        j._playing = False
        j._tail_started = time.time()                    # the tail: nothing is fed
        await _feed(j, word(seed=1))
        j._tail_started = float("-inf")                  # quiet
        await _feed(j, word(seed=1))

    run(env, body)
    assert j._scan is None


def test_a_failing_check_is_logged_by_type_and_does_not_break_the_loop(env, monkeypatch, caplog):
    monkeypatch.setenv("FRIDAY_STOP_SCAN", "on")
    _templates(monkeypatch, None)
    caplog.set_level(logging.INFO)

    def broken(audio, templates):
        raise RuntimeError("secret words 12345")
    monkeypatch.setattr(stopword, "nearest", broken)
    j = env.j
    _playing(j)

    async def body():
        j._loop = asyncio.get_running_loop()
        await _feed(j, np.concatenate([silence(0.3), word(seed=1, amplitude=0.25), silence(0.8)]))
        assert j._scan_task is not None and j._scan_task.exception() is None

    run(env, body)
    assert j.stop_speaking is False
    text = "\n".join(r.getMessage() for r in caplog.records)
    assert "RuntimeError" in text
    assert "secret words" not in text


def test_a_result_that_finishes_after_the_reply_ended_is_dropped(env, monkeypatch, caplog):
    monkeypatch.setenv("FRIDAY_STOP_SCAN", "log")
    _templates(monkeypatch, None)
    caplog.set_level(logging.INFO)
    real = stopword.nearest

    def slow(audio, templates):
        time.sleep(0.2)
        return real(audio, templates)
    monkeypatch.setattr(stopword, "nearest", slow)
    j = env.j
    _playing(j)

    async def body():
        j._loop = asyncio.get_running_loop()
        for block in blocks_of(np.concatenate([silence(0.3), word(seed=1, amplitude=0.25)])):
            j._scan_block(block)
            await asyncio.sleep(0.002)
        j._playing = False
        j._end_stop_scan()                               # the reply ends while the check runs
        await asyncio.wait_for(_until(lambda: j._scan_task is None or j._scan_task.done())(), TIMEOUT)

    run(env, body)
    assert not [r for r in caplog.records if r.getMessage().startswith("stop scan: windows")]
    assert j._scan is None
