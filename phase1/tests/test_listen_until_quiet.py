"""
Listening lasts as long as you are talking: a turn ends only after 5 s without speech, thinking pauses included,
and long statements are not cut at 30 s. Speech is judged by the voice detector, so room noise cannot hold the
microphone open. Gemma hears at most 30 s of audio at a time, so longer clips go to it in pieces. Fakes only.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_listen_until_quiet.py
"""

import asyncio
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import hearing    # noqa: E402
import server     # noqa: E402
from test_listening import env, run, speech, silence, noise, TIMEOUT  # noqa: E402,F401  (env is a fixture)

REAL_SILENCE = server.SILENCE_SECONDS          # captured before the env fixture patches it


def _fresh_listen(j, follow=True):
    j.chunks, j.listen_samples, j.quiet_samples, j.peak = [], 0, 0, 0.0
    j.heard_speech, j.end_reason, j.listen_follow, j.follow_budget = False, None, follow, 20.0


def _feed(j, blocks):
    for block in blocks:
        j._on_audio(block, len(block), None, None)
    return j.end_reason


def test_a_thinking_pause_does_not_end_your_turn(env):
    server.settings.save_end_wait(5)               # with the 5 s setting, a 4 s pause is only thinking
    for follow in (True, False):
        _fresh_listen(env.j, follow)
        assert _feed(env.j, speech(2.0) + silence(4.0) + speech(2.0) + silence(4.0)) is None


def test_five_seconds_of_silence_ends_your_turn(env):
    server.settings.save_end_wait(5)
    _fresh_listen(env.j)
    assert _feed(env.j, speech(2.0) + silence(5.2)) == "silence"


def test_a_long_statement_is_not_cut_at_thirty_seconds(env, monkeypatch):
    monkeypatch.setattr(server, "MAX_LISTEN_SECONDS", 120.0)
    _fresh_listen(env.j)
    assert _feed(env.j, speech(60.0)) is None
    assert REAL_SILENCE == 2.0


def _check(env, blocks, talked, follow=True):
    j = env.j
    _fresh_listen(j, follow)
    _feed(j, blocks)
    j.window_started = time.monotonic() - 19.0
    return j, run(env, lambda: asyncio.wait_for(j._check_talking(talked), TIMEOUT))


def test_talking_keeps_the_window_open(env):
    j, result = _check(env, speech(25.0), talked=True)
    assert result == (True, None)
    assert j._window_left() > 19.0, "the window did not move on while talking"


def test_room_noise_after_you_spoke_ends_the_turn(env):
    _, result = _check(env, speech(2.0) + noise(6.0), talked=True)
    assert result == (True, "silence")


def test_room_noise_alone_cannot_hold_the_window_open(env):
    _, result = _check(env, noise(25.0), talked=False)
    assert result == (False, "nothing")
    _, result = _check(env, noise(3.0), talked=False)
    assert result == (False, None)


def test_a_clip_longer_than_thirty_seconds_reaches_gemma_in_pieces(monkeypatch):
    pieces = []

    def request(path, body=None, timeout=10):
        pieces.append(len(body["messages"][0]["content"][0]["input_audio"]["data"]))
        return {"choices": [{"message": {"content": f"part{len(pieces)}"}}]}
    monkeypatch.setattr(hearing.local_chat, "request", request)
    monkeypatch.setattr(hearing, "has_speech", lambda audio: True)
    monkeypatch.setattr(hearing, "busy", lambda: False)
    monkeypatch.setattr(hearing, "_accepted", lambda *args, **more: True)
    audio = np.full(70 * hearing.SAMPLE_RATE, 0.2, np.float32)

    assert hearing.transcribe(audio) == "part1 part2 part3"
    limit = (hearing.MAX_CLIP_SECONDS * hearing.SAMPLE_RATE * 2 + 44) * 4 // 3 + 8
    assert max(pieces) <= limit
