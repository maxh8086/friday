"""
A typed message is taken while Friday listens or speaks, and Tap to send sends what was said even when a follow-up
would have dropped it as noise. Fakes only.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_send_any_time.py
"""

import asyncio
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from test_listening import env, run, TIMEOUT  # noqa: E402,F401  (env is a fixture)


class _Stream:
    closed = False

    def stop(self):
        pass

    def close(self):
        self.closed = True


def _answers(j):
    answered = []

    async def fake_handle(text, source="typed", label=None, ask_again=False, clip=None):
        answered.append((text, source))
    j.handle = fake_handle
    return answered


def test_typing_while_friday_listens_sends_the_text_and_drops_the_listen(env):
    j = env.j
    answered = _answers(j)
    stream = j.stream = _Stream()
    j.state, j.listen_follow = "listening", True

    run(env, lambda: asyncio.wait_for(j.typed_request("add this to the list"), TIMEOUT))

    assert answered == [("add this to the list", "typed")]
    assert stream.closed and j.stream is None and j.state == "idle"
    assert env.transcribe_calls == [], "what the microphone heard must not be sent too"


def test_typing_while_friday_speaks_stops_the_speech_then_sends(env):
    j = env.j
    answered = _answers(j)
    j.state, j.busy = "speaking", True
    stopped = []

    async def fake_cancel(window=False):
        stopped.append(True)
        j.state, j.busy = "idle", False
    j.cancel = fake_cancel

    run(env, lambda: asyncio.wait_for(j.typed_request("shorter please"), TIMEOUT))

    assert stopped == [True] and answered == [("shorter please", "typed")]


def test_tap_to_send_in_a_follow_up_sends_even_one_word(env):
    j = env.j
    answered = _answers(j)
    env.transcribe_impl = lambda n: "yes"
    j.stream = _Stream()
    j.state, j.listen_follow = "listening", True
    j.chunks = [np.zeros((16000, 1), np.float32)]

    async def body():
        j.end_window_by_user()                      # what the Tap to send button does first
        await asyncio.wait_for(j.stop_listening(), TIMEOUT)
    run(env, body)

    assert answered == [("yes", "voice")]
