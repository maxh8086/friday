"""
Tests for talking over Friday (server.py): the sentence pause, stop in the pause, the hold on the last
sentence, the replay of a cut sentence, the settings, and the barge-in outcomes of the wake loop.
No sound card is used: sd.play and sd.stop are fakes, and each sentence is 0.1 s of silence.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_talk_over.py
"""

import asyncio
import sys
import threading
import time
from pathlib import Path

import contextlib

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
import bargein  # noqa: E402
import server   # noqa: E402
import settings # noqa: E402
import talk     # noqa: E402
import usage_log  # noqa: E402
import wake     # noqa: E402
from test_listening import env, run, TIMEOUT, RATE  # noqa: E402,F401  (the shared fixture)


def _quiet_sentences(monkeypatch, pause=0.05):
    monkeypatch.setattr(talk, "synthesize_local", lambda kokoro, text: (np.zeros(1600, np.float32), 16000))
    monkeypatch.setattr(settings, "sentence_pause", lambda: pause)
    monkeypatch.setattr(usage_log, "record", lambda *args, **kwargs: None)


def _real_speak(env):
    """The real speak, with the level messages dropped (there is no event loop in these tests)."""
    j = env.j
    j.speak = server.Friday.speak.__get__(j)
    j.send_from_thread = lambda message: None
    return j


def test_speak_plays_every_sentence(env, monkeypatch):
    _quiet_sentences(monkeypatch)
    played = []
    monkeypatch.setattr(server.sd, "play", lambda samples, rate: played.append(len(samples)), raising=False)
    j = _real_speak(env)

    j.speak("One. Two. Three.")

    assert len(played) == 3
    assert j.hold.is_set() is False


def test_sentence_pause_comes_from_settings(env, monkeypatch):
    _quiet_sentences(monkeypatch, pause=0.4)
    monkeypatch.setattr(server.sd, "play", lambda samples, rate: None, raising=False)
    j = _real_speak(env)

    started = time.time()
    j.speak("One. Two.")

    assert time.time() - started >= 0.4


def test_stop_in_the_pause_ends_speech(env, monkeypatch):
    _quiet_sentences(monkeypatch, pause=1.0)
    played = []
    monkeypatch.setattr(server.sd, "play", lambda samples, rate: played.append(1), raising=False)
    j = _real_speak(env)
    timer = threading.Timer(0.5, lambda: setattr(j, "stop_speaking", True))
    timer.start()

    started = time.time()
    j.speak("One. Two. Three.")
    timer.join()

    assert len(played) == 1
    assert time.time() - started < 0.9


def test_hold_on_the_last_sentence_waits_and_the_cut_sentence_is_replayed(env, monkeypatch):
    _quiet_sentences(monkeypatch)
    j = _real_speak(env)
    played = []

    def play(samples, rate):
        played.append(1)
        if len(played) == 1:
            j.hold.set()                                   # a barge-in during the only sentence
            threading.Timer(0.3, j.hold.clear).start()     # released without a stop

    monkeypatch.setattr(server.sd, "play", play, raising=False)
    started = time.time()
    j.speak("Only one.")

    assert len(played) == 2, "the cut sentence is played again from its start"
    assert time.time() - started >= 0.3, "speak does not return while held"
    assert j.hold.is_set() is False


def test_hold_is_cleared_when_speech_ends(env, monkeypatch):
    _quiet_sentences(monkeypatch)
    j = _real_speak(env)
    j.hold.set()
    monkeypatch.setattr(server.sd, "play", lambda samples, rate: None, raising=False)
    threading.Timer(0.2, j.hold.clear).start()

    j.speak("Hello there.")

    assert j.hold.is_set() is False


def test_phase_is_playing_then_tail_then_quiet(env, monkeypatch):
    _quiet_sentences(monkeypatch)
    j = _real_speak(env)
    seen = []
    monkeypatch.setattr(server.sd, "play", lambda samples, rate: seen.append(j.phase()), raising=False)

    j.speak("Hello there.")

    assert seen == ["playing"]
    assert j.phase() == "tail"
    time.sleep(0.25)
    assert j.phase() == "quiet"


def test_the_settings_message_has_the_pause_and_the_interrupt(env, monkeypatch):
    monkeypatch.setattr(settings, "sentence_pause", lambda: 0.7)
    monkeypatch.setattr(settings, "talk_interrupt", lambda: True)
    message = env.j.settings_message()

    assert message["sentence_pause"] == 0.7
    assert message["talk_interrupt"] is True


def test_cancel_clears_the_hold_and_drops_a_capture(env):
    j = env.j
    j.hold.set()
    before = j.barge.aborts

    run(env, lambda: asyncio.wait_for(j.cancel(), TIMEOUT))

    assert j.hold.is_set() is False
    assert j.barge.aborts == before + 1


def test_a_stop_while_talking_stops_the_reply(env):
    j = env.j
    env.transcribe_result = "stop"
    j.stop_speaking = False

    run(env, lambda: asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT))

    assert j.stop_speaking is True
    assert any(m.get("type") == "transcript" and m.get("who") == "you" for m in env.sent)


def test_a_yes_over_an_open_question_is_answered_after_the_reply(env):
    j = env.j
    env.transcribe_result = "yes please"
    j.asks.open({"text": "x", "kind": "claude", "query": "news", "context": "", "pending": None})
    answered = []

    async def fake_handle(text, source="typed", label=None):
        answered.append(text)

    j.handle = fake_handle

    async def body():
        await asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT)
        await asyncio.sleep(0.2)

    run(env, body)

    assert answered == ["yes please"]
    assert j.interrupt_pending is False


def test_a_dropped_capture_after_cancel_is_not_answered(env):
    j = env.j
    env.transcribe_result = "stop"
    gen = j.barge.aborts
    j.barge.abort()

    run(env, lambda: asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), gen), TIMEOUT))

    assert j.stop_speaking is False


QUESTION = "Should I search the web for X?"


def test_a_yes_that_starts_with_the_question_is_answered_as_yes(env):
    j = env.j
    env.transcribe_result = "Should I search the web for X? Yes, please."
    j.previous_sentence, j.current_sentence = "", QUESTION
    j.barge.trigger_phase = "playing"                  # the capture began while the question was spoken
    j.asks.open({"text": "x", "kind": "claude", "query": "news", "context": "", "pending": None})
    answered = []

    async def fake_handle(text, source="typed", label=None):
        answered.append(text)

    j.handle = fake_handle

    async def body():
        await asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT)
        await asyncio.sleep(0.2)

    run(env, body)

    assert len(answered) == 1
    assert bargein.normalize(answered[0]) == ["yes", "please"], "the question's words must not reach the model"


def _barge_listener(env, monkeypatch, prepare):
    """Replaces wake.listen_for_utterance: the first pass hears a barge-in (prepare(j) runs first); later
    passes hear nothing and return at once."""
    calls = []

    def listen(samplerate, stop, ear):
        if not calls:
            calls.append(1)
            prepare(env.j)
            ear.barged = True
            return (0.3 * np.ones(2 * RATE)).astype(np.float32)
        time.sleep(0.05)
        return None

    monkeypatch.setattr(wake, "listen_for_utterance", listen)


def _until(predicate):
    async def wait():
        while not predicate():
            await asyncio.sleep(0.01)
    return wait


def test_wake_loop_clears_the_hold_when_transcribing_a_barge_in_fails(env, monkeypatch):
    j = env.j
    env.transcribe_error = RuntimeError("whisper exploded")
    _barge_listener(env, monkeypatch, lambda j: j.hold.set())

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: env.transcribe_calls)(), TIMEOUT)
            await asyncio.sleep(0.1)
            assert j.hold.is_set() is False, "the speech stays silent after a failed barge-in"
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)


def test_wake_loop_drops_a_barge_in_cancelled_while_it_was_heard_and_clears_the_hold(env, monkeypatch):
    j = env.j
    env.transcribe_result = "stop"

    def cancel_during_capture(j):
        j.hold.set()
        j.barge.capture_gen = j.barge.aborts           # the capture was triggered at this count
        j.barge.abort()                                  # a Cancel lands while it is heard
    _barge_listener(env, monkeypatch, cancel_during_capture)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: env.transcribe_calls)(), TIMEOUT)
            await asyncio.sleep(0.1)
            assert j.hold.is_set() is False
            assert j.stop_speaking is False
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)


def test_a_cancel_earlier_in_the_pass_does_not_drop_a_later_stop(env, monkeypatch):
    j = env.j
    env.transcribe_result = "stop"

    def cancel_then_barge(j):
        j.barge.abort()                                  # a Cancel while idle, before this capture
        j.barge.capture_gen = j.barge.aborts              # the capture triggers after it
        j.hold.set()
    _barge_listener(env, monkeypatch, cancel_then_barge)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: j.stop_speaking)(), TIMEOUT)
            assert j.hold.is_set() is False
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)


def test_announcements_wait_while_a_hold_or_a_pending_answer_is_set(env):
    j = env.j
    spoken = []

    async def fake_say(who, text, model=None):
        spoken.append(text)
    j.say_line = fake_say
    j.announcements.append(("research", "full text", True, None, None))

    async def body():
        task = asyncio.create_task(j.announce_loop())
        try:
            for flag in ("hold", "interrupt_pending"):
                if flag == "hold":
                    j.hold.set()
                else:
                    j.interrupt_pending = True
                await asyncio.sleep(0.6)
                assert spoken == [] and len(j.announcements) == 1, f"spoke while {flag} was set"
                j.hold.clear()
                j.interrupt_pending = False
            await asyncio.wait_for(_until(lambda: not j.announcements)(), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)
    assert spoken, "the announcement was never said once the hold cleared"
