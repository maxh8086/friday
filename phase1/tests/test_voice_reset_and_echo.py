"""
Tests for the voice lock reset (the HUD's voice_reset message), the state sent to a newly connected HUD, and the
follow-up echo check: a follow-up with no name that is the reply's own last words is ignored, while a real
follow-up question is answered. The follow-up window waits before it listens. Fakes only; no sound card.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_voice_reset_and_echo.py
"""

import asyncio
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server     # noqa: E402
import settings   # noqa: E402
from test_listening import env, run, TIMEOUT, fake_listener  # noqa: E402,F401  (env is a fixture)
from test_voice_lock_server import FakeLock, last_lock_message  # noqa: E402


def test_voice_reset_releases_the_lock_and_tells_the_hud(env, monkeypatch):
    monkeypatch.setattr(settings, "voice_lock", lambda: True)
    j = env.j
    j.voice_lock = FakeLock(locked=True)

    run(env, lambda: asyncio.wait_for(j.reset_voice_lock(), TIMEOUT))

    assert j.voice_lock.locked is False
    assert last_lock_message(env)["locked"] is False
    assert settings.voice_lock() is True, "the reset must not turn the voice lock off in settings"


def test_a_newly_connected_hud_is_sent_the_lock_state(env):
    j = env.j
    j.voice_lock = FakeLock(locked=True)
    assert j.voice_lock_message() == {"type": "voice_lock", "locked": True}
    j.voice_lock = FakeLock(locked=False)
    assert j.voice_lock_message() == {"type": "voice_lock", "locked": False}


def test_the_follow_up_window_waits_before_it_listens():
    assert server.FOLLOWUP_DELAY_SECONDS >= 0.9, "the speaker's tail must not be captured as a follow-up"


def _window_open(j, sentence):
    """A follow-up window is open after the reply that was just spoken. Listening again is recorded, not run."""
    j.current_sentence = sentence
    j.window_started = time.monotonic()
    listened = []

    async def fake_again(why):
        listened.append(why)
    j._listen_again_in_window = fake_again
    return listened


def _answers(j):
    answered = []

    async def fake_handle(text, source="typed", label=None, ask_again=False, clip=None):
        answered.append(text)
    j.handle = fake_handle
    return answered


def test_an_echo_of_the_reply_in_the_follow_up_window_is_ignored(env):
    j = env.j
    listened = _window_open(j, "the weather in London today is mild and wet.")
    answered = _answers(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("mild and wet"), TIMEOUT))

    assert answered == [], "the reply's own words were answered"
    assert listened == ["echo of the reply"], "the window must keep listening"


def test_a_real_follow_up_question_in_the_window_is_answered(env):
    j = env.j
    listened = _window_open(j, "the weather in London today is mild and wet.")
    answered = _answers(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("and how about Paris tomorrow"), TIMEOUT))

    assert answered == ["and how about Paris tomorrow"]
    assert listened == []


def test_an_open_yes_in_the_follow_up_window_is_answered(env):
    j = env.j
    listened = _window_open(j, "Should I search the web? Say yes or no.")
    j.asks.open({"text": "x", "kind": "claude", "query": "news", "context": "", "pending": None})
    answered = _answers(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("yes please"), TIMEOUT))

    assert answered == ["yes please"]
    assert listened == []


def test_a_follow_up_repeating_a_name_the_reply_said_is_an_echo(env):
    j = env.j
    listened = _window_open(j, "It is Friday today.")
    answered = _answers(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("Friday today"), TIMEOUT))

    assert answered == [], "the reply's own words, with its name, were answered"
    assert listened == ["echo of the reply"]


# ----- a long reply: only the sentences being spoken count for the talk-over checks ------------

LONG_REPLY = ("Friday has a note: wait for the bus at the stop, then thanks. "
              + " ".join("The forecast for part %d is mild." % i for i in range(20)))


def test_a_stop_is_heard_when_an_early_sentence_of_the_reply_has_the_stop_word(env):
    j = env.j
    j.state = "speaking"
    j.busy = True
    j.speaking_text = LONG_REPLY
    j.previous_sentence = "The forecast for part 18 is mild."
    j.current_sentence = "The forecast for part 19 is mild."
    j.barge.trigger_phase = "playing"
    env.transcribe_result = "Friday stop"
    loud = np.ones(16000, np.float32) * 0.3
    gen = j.barge.aborts

    async def quiet_say_line(*args, **kwargs):
        return None
    j.say_line = quiet_say_line

    run(env, lambda: asyncio.wait_for(j._handle_barge(loud, gen), TIMEOUT))

    assert j.stop_speaking is True, "Friday stop was ignored because an early sentence of the reply said stop"


def test_the_wake_loop_releases_a_stale_lock_and_tells_the_hud(env, monkeypatch):
    fake_listener([], monkeypatch)                    # hears only silence, then gives up
    j = env.j
    j.voice_lock = FakeLock(locked=True)
    j.state = "idle"

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            async def until_released():
                while not (last_lock_message(env) and last_lock_message(env)["locked"] is False):
                    await asyncio.sleep(0.02)
            await asyncio.wait_for(until_released(), TIMEOUT)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    run(env, body)

    assert j.voice_lock.locked is False
    assert last_lock_message(env)["locked"] is False, "the HUD still shows the lock"


def test_a_follow_up_not_opened_after_a_stop_tells_the_hud_the_lock_ended(env, monkeypatch):
    monkeypatch.setattr(server, "FOLLOWUP_DELAY_SECONDS", 0.0)
    j = env.j
    j.voice_lock = FakeLock(locked=True)
    j.stop_speaking = True
    j.window_wanted = False

    run(env, lambda: asyncio.wait_for(j._open_follow_up(), TIMEOUT))

    assert j.voice_lock.locked is False
    assert last_lock_message(env)["locked"] is False, "the HUD still shows the lock"


def test_an_utterance_straddling_the_reply_end_does_not_wake_friday_on_its_own_name(env, monkeypatch):
    loud = np.ones(2 * 16000, np.float32) * 0.3       # a 2 s utterance
    fake_listener([loud], monkeypatch)
    env.transcribe_result = "Friday today"
    j = env.j
    j.current_sentence = "It is Friday today."
    j._tail_started = time.time() - 0.5               # the reply's tail ended 0.5 s ago: the utterance began before it
    j.voice_lock = FakeLock(locked=False)
    started = []

    async def start_soon():
        started.append(1)
    j._start_listening_soon = start_soon

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            async def until_heard():
                while not any(m.get("type") == "wake_heard" for m in env.sent):
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(until_heard(), TIMEOUT)
            await asyncio.sleep(0.1)
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    run(env, body)

    assert started == [], "Friday woke on the name in its own reply"
    assert "start" not in j.voice_lock.calls, "a voice lock started on Friday's own voice"
