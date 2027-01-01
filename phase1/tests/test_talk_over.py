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
import pytest  # noqa: E402
import sounddevice as sd  # noqa: E402
import bargein  # noqa: E402
import server   # noqa: E402
import settings # noqa: E402
import speaker  # noqa: E402
import talk     # noqa: E402
import usage_log  # noqa: E402
import wake     # noqa: E402
from test_listening import env, run, TIMEOUT, RATE  # noqa: E402,F401  (the shared fixture)
from test_listening import speech, silence  # noqa: E402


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
    j._tail_started = time.time() - 0.5
    assert j.phase() == "tail", "the speaker is still heard 0.5 s after a sentence"
    j._tail_started = time.time() - server.TAIL_SECONDS - 0.01
    assert j.phase() == "quiet"


def test_the_tail_and_the_follow_up_wait_out_the_speaker_delay():
    assert server.TAIL_SECONDS >= 0.9, "the speaker is heard up to 0.46 s after a sentence ends"
    assert server.FOLLOWUP_DELAY_SECONDS >= server.TAIL_SECONDS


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


def test_a_named_yes_over_an_open_question_is_answered_after_the_reply(env):
    j = env.j
    env.transcribe_result = "Friday, yes please"
    j.asks.open({"text": "x", "kind": "claude", "query": "news", "context": "", "pending": None})
    answered = []

    async def fake_handle(text, source="typed", label=None, ask_again=False, clip=None):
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
    env.transcribe_result = "Should I search the web for X? Friday, yes, please."
    j.previous_sentence, j.current_sentence = "", QUESTION
    j.barge.trigger_phase = "playing"                  # the capture began while the question was spoken
    j.asks.open({"text": "x", "kind": "claude", "query": "news", "context": "", "pending": None})
    answered = []

    async def fake_handle(text, source="typed", label=None, ask_again=False, clip=None):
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

    def listen(samplerate, stop, ear, mic=None):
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
    j.announcements.append(("research", "full text", True, None, None, None))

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


# ----- only a stop or the name is acted on while a reply is in progress ------------

from test_listening import _recording_start, fake_listener  # noqa: E402
from test_listening import _until as _until_async  # noqa: E402  (awaitable; _until above is not)
from test_voice_lock_server import FakeLock  # noqa: E402


def _capture_handle(j):
    answered = []

    async def fake_handle(text, source="typed", label=None, ask_again=False, clip=None):
        answered.append(text)
    j.handle = fake_handle
    return answered


def test_a_quiet_phase_capture_of_the_reply_is_ignored(env):
    j = env.j
    env.transcribe_result = "meeting moves to three"
    j.state = "speaking"
    j.current_sentence = "Your meeting moves to three o'clock."
    j.barge.trigger_phase = "quiet"                     # heard in a pause: the echo check does not run
    answered = _capture_handle(j)

    async def body():
        await asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT)
        await asyncio.sleep(0.2)

    run(env, body)

    assert answered == []
    assert j.stop_speaking is False and j.interrupt_pending is False


def _seeds(j):
    """Replaces start_listening: records the seed of each listening round instead of listening."""
    seeds = []

    async def start(seed=None):
        seeds.append(seed)
    j.start_listening = start
    return seeds


def _finish_reply_soon(j):
    """The reply stops speaking a moment after the cut, as the speech thread does."""
    async def finish():
        await asyncio.sleep(0.1)
        j.state = "idle"
    return asyncio.create_task(finish())


def _seed_mic(blocks):
    """A microphone holding the blocks already, as the wake listener's queue does before a seeded round."""
    mic = wake.MicStream(talk.SAMPLE_RATE, open_stream=lambda callback: None)
    for block in blocks:
        mic._callback(block, len(block), None, None)
    return mic


def test_an_unnamed_request_during_speech_cuts_the_reply_and_starts_one_listening_round(env):
    j = env.j
    env.transcribe_result = "what time is it in Paris"
    j.state = "speaking"
    j.current_sentence = "Your meeting moves to three o'clock."
    mic = object()
    j.wake_mic = mic                                    # the wake listener holds the microphone: the round takes it over
    answered = _capture_handle(j)
    seeds = _seeds(j)
    clip = (0.3 * np.ones(RATE)).astype(np.float32)

    async def body():
        _finish_reply_soon(j)
        await asyncio.wait_for(j._handle_barge(clip, j.barge.aborts), TIMEOUT)
        await asyncio.sleep(0.05)

    run(env, body)

    assert j.stop_speaking is True
    assert answered == [], "the request is heard by the listening round, not answered from here"
    assert len(seeds) == 1 and seeds[0] is not None, "exactly one listening round, with a seed"
    seed = seeds[0]
    assert seed.clip is clip and seed.mic is mic and seed.name_only is False
    assert seed.spoken == "Your meeting moves to three o'clock."
    assert j.wake_mic is None, "the round took the microphone over"
    assert j.interrupt_pending is False and j.keep_lock is False
    assert len(env.transcribe_calls) == 2, "a request is heard again with the full hearing"


def test_an_unnamed_request_during_speech_without_a_wake_microphone_starts_a_round_with_no_seed(env):
    j = env.j
    env.transcribe_result = "what time is it in Paris"
    j.state = "speaking"
    j.current_sentence = "Your meeting moves to three o'clock."
    j.wake_mic = None
    seeds = _seeds(j)

    async def body():
        _finish_reply_soon(j)
        await asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT)
        await asyncio.sleep(0.05)

    run(env, body)

    assert j.stop_speaking is True
    assert seeds == [None], "one round, with no seed, when no microphone was held"


def test_an_unnamed_request_from_another_voice_during_speech_is_still_ignored(env):
    j = env.j
    j.voice_lock = FakeLock(locked=True, accept=False)
    env.transcribe_result = "what time is it in Paris"
    j.state = "speaking"
    j.wake_mic = object()
    answered = _capture_handle(j)
    seeds = _seeds(j)

    run(env, lambda: asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT))

    assert seeds == [] and answered == [] and j.stop_speaking is False


def test_noise_during_speech_is_ignored_without_a_second_hearing(env):
    j = env.j
    env.transcribe_result = "you"
    j.state = "speaking"
    j.wake_mic = object()
    seeds = _seeds(j)

    run(env, lambda: asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT))

    assert seeds == [] and j.stop_speaking is False
    assert len(env.transcribe_calls) == 1, "noise is not heard again"


def test_the_replys_own_words_during_speech_are_still_ignored(env):
    j = env.j
    env.transcribe_result = "your meeting moves to three o'clock"
    j.state = "speaking"
    j.current_sentence = "Your meeting moves to three o'clock."
    j.wake_mic = object()
    seeds = _seeds(j)

    async def body():
        _finish_reply_soon(j)
        await asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT)
        await asyncio.sleep(0.05)

    run(env, body)

    assert seeds == [] and j.stop_speaking is False


def test_a_seeded_round_after_talk_over_is_a_barge_round_and_drops_the_echo(env):
    j = env.j
    env.transcribe_result = "your meeting moves to three o'clock what is the weather in Paris"
    answered = _capture_handle(j)
    triggers = []
    make_turn = j._new_turn

    def record(trigger):
        triggers.append(trigger)
        return make_turn(trigger)
    j._new_turn = record
    j._next_trigger = "barge"                           # set by _listen_after_barge before the round starts
    clip = (0.3 * np.ones(RATE // 2)).astype(np.float32)
    mic = _seed_mic(speech(1.0) + silence(3.0))
    seed = wake.Seed(clip=clip, mic=mic, rest="", words=0, name_only=False,
                     spoken="Your meeting moves to three o'clock.")

    run(env, lambda: asyncio.wait_for(j.start_listening(seed), TIMEOUT))

    assert triggers == ["barge"]
    assert answered == ["what is the weather in Paris"], "the reply's own words were not removed"
    assert not any(m.get("type") == "toast" and "Didn't hear" in m.get("text", "") for m in env.sent), \
        "the seeded round ended as nothing heard"


def test_stop_cuts_the_reply_even_when_the_voice_lock_rejects_the_voice(env):
    j = env.j
    j.voice_lock = FakeLock(locked=True, accept=False)
    env.transcribe_result = "stop"
    j.state = "speaking"

    run(env, lambda: asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT))

    assert j.stop_speaking is True
    assert j.voice_lock.locked is True and "end" not in j.voice_lock.calls, "stopping does not touch the lock"


def test_the_name_alone_from_another_voice_cuts_the_reply_and_opens_nothing(env):
    j = env.j
    j.voice_lock = FakeLock(locked=True, accept=False)
    env.transcribe_result = "Friday"
    j.state = "speaking"
    events = []
    _recording_start(j, events)

    run(env, lambda: asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT))

    assert j.stop_speaking is True
    assert events == [], "a listen was opened for another voice"
    assert j.voice_lock.calls == ["accepts"], "the lock was started, ended or updated"


def test_a_name_during_speech_does_not_start_the_voice_lock(env):
    j = env.j
    j.voice_lock = FakeLock(locked=False)
    env.transcribe_result = "Friday"
    j.state = "idle"                                     # the cut is over by the time the name is handled
    events = []
    _recording_start(j, events)

    run(env, lambda: asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT))

    assert j.voice_lock.calls == [], "a capture taken during the reply locked the voice"
    assert [event[0] for event in events] == ["listen"], "the name should still start the listen"


def test_wake_path_stop_without_the_name_cuts_the_reply(env, monkeypatch):
    loud = (0.3 * np.ones(2 * RATE)).astype(np.float32)
    fake_listener([loud], monkeypatch)
    env.transcribe_impl = lambda n: "stop"
    j = env.j
    j.state, j.busy = "speaking", True
    j.voice_lock = FakeLock(locked=True, accept=False)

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
    assert "end" not in j.voice_lock.calls


def test_wake_path_name_from_another_voice_is_not_answered(env, monkeypatch):
    loud = (0.3 * np.ones(2 * RATE)).astype(np.float32)
    fake_listener([loud], monkeypatch)
    env.transcribe_impl = lambda n: "Friday"
    j = env.j
    j.state, j.busy = "speaking", True
    j.voice_lock = FakeLock(locked=True, accept=False)
    events = []
    _recording_start(j, events)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: j.stop_speaking)(), TIMEOUT)
            await asyncio.sleep(0.2)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)
    assert events == [], "a listen was opened for another voice"
    assert j.voice_lock.calls == ["accepts"]


def test_wake_path_unnamed_request_during_speech_is_ignored(env, monkeypatch):
    loud = (0.3 * np.ones(2 * RATE)).astype(np.float32)
    fake_listener([loud], monkeypatch)
    monkeypatch.setattr(server.settings, "talk_interrupt", lambda: False)   # talk-over off: the wake path only
    env.transcribe_impl = lambda n: "what time is it"
    j = env.j
    j.state, j.busy = "speaking", True
    events = []
    _recording_start(j, events)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until_async(lambda: any(m.get("type") == "wake_heard" for m in env.sent)), TIMEOUT)
            await asyncio.sleep(0.1)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)
    assert j.stop_speaking is False and events == []


class _SpyEcho:
    """Stands in for echo.Canceller: records the calls the speak thread and the speaker make."""

    def __init__(self):
        self.calls = []

    def wrote(self, samples, rate, glitch=False):
        self.calls.append(("wrote", len(samples), rate))

    def restarted(self):
        self.calls.append(("restarted",))

    def sentence_done(self):
        self.calls.append(("sentence_done",))


def test_speaking_tells_the_echo_canceller_each_sentence(env, monkeypatch):
    _quiet_sentences(monkeypatch)
    monkeypatch.setattr(server.sd, "play", lambda samples, rate: pytest.fail("sd.play used"), raising=False)
    j = _real_speak(env)
    spy = _SpyEcho()
    j.echo = spy
    j.speaker = speaker.Speaker(on_played=spy.wrote, on_open=spy.restarted,
                                open_stream=lambda rate, callback: TickingStream(rate, callback))

    j.speak("One. Two. Three.")

    kinds = [c[0] for c in spy.calls]
    assert kinds[0] == "restarted", "the stream opens once, before its first sample"
    assert kinds.count("restarted") == 1
    assert kinds.count("sentence_done") == 3
    assert all(c[2] == 16000 for c in spy.calls if c[0] == "wrote")
    assert all(c[1] > 0 for c in spy.calls if c[0] == "wrote")


def test_the_wake_microphone_is_built_with_the_echo_process(env, monkeypatch):
    built = []

    class RecordingMic:
        def __init__(self, rate, process=None):
            built.append((rate, process))
            self.is_open = False

        def open(self):
            self.is_open = True

    monkeypatch.setattr(server.wake, "MicStream", RecordingMic)
    j = env.j
    j.wake_mic = None

    j._wake_mic_ready()

    assert built == [(talk.SAMPLE_RATE, j.echo.process)]


def test_the_barge_detector_asks_the_echo_canceller_if_cancelling_is_trusted(env):
    j = env.j
    assert j.barge.trusted == j.echo.trusted


class TickingStream:
    """A fake output stream: a thread calls the speaker's callback every 10 ms, as a device would. No sound."""

    def __init__(self, rate, callback):
        self.rate = rate
        self.callback = callback
        self.active = False
        self.written = 0
        self._stop = threading.Event()

    def start(self):
        self.active = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self._stop.is_set():
            out = np.zeros((160, 1), np.float32)
            try:
                self.callback(out, 160, None, None)
            except sd.CallbackStop:
                break
            self.written += 160
            time.sleep(0.01)
        self.active = False

    def stop(self):
        self._stop.set()
        self.active = False

    def close(self):
        self.stop()


def test_speech_goes_through_the_own_speaker_and_sd_play_is_not_used(env, monkeypatch):
    _quiet_sentences(monkeypatch)
    j = _real_speak(env)
    streams = []

    def open_stream(rate, callback):
        streams.append(TickingStream(rate, callback))
        return streams[-1]

    j.speaker = speaker.Speaker(on_played=j.echo.wrote, on_open=j.echo.restarted, open_stream=open_stream)
    monkeypatch.setattr(server.sd, "play", lambda samples, rate: pytest.fail("sd.play used"), raising=False)
    done = []
    monkeypatch.setattr(j.echo, "sentence_done", lambda: done.append(1))

    j.speak("One. Two. Three.")

    assert len(streams) == 1, "one output stream for the whole reply"
    assert streams[0].written >= 3 * 1600
    assert len(done) == 3, "the delay is measured after each sentence"


def test_the_own_speaker_wait_ends_once_the_samples_are_handed_over(env, monkeypatch):
    _quiet_sentences(monkeypatch)
    j = _real_speak(env)
    j.speaker = speaker.Speaker(on_played=j.echo.wrote, on_open=j.echo.restarted,
                                open_stream=lambda rate, callback: TickingStream(rate, callback))
    started = time.time()

    j.speak("Only one.")

    assert time.time() - started < 1.0 + 2.0, "speak returns at the sentence end, not at the give-up time"
    assert j.stop_speaking is False


def test_the_own_speaker_is_not_used_when_its_stream_cannot_open(env, monkeypatch):
    _quiet_sentences(monkeypatch)
    j = _real_speak(env)

    def refuse(rate, callback):
        raise OSError("no device in the tests")

    j.speaker = speaker.Speaker(on_played=j.echo.wrote, on_open=j.echo.restarted, open_stream=refuse)
    played = []
    monkeypatch.setattr(server.sd, "play", lambda samples, rate: played.append(len(samples)), raising=False)

    j.speak("One. Two.")

    assert len(played) == 2, "sd.play carries the sentences when the speaker cannot open"


def test_the_echo_is_expected_only_a_while_after_a_sentence_starts(env, monkeypatch):
    """A Bluetooth speaker is heard up to 0.8 s late: until then silence at the microphone says nothing about
    how loud her echo is."""
    _quiet_sentences(monkeypatch)
    j = _real_speak(env)
    seen = []
    monkeypatch.setattr(server.sd, "play", lambda samples, rate: seen.append(j.echo_arrived()), raising=False)

    j.speak("Hello there.")

    assert seen == [False], "the sentence has only just started"
    j._sound_started = time.time() - server.ECHO_ARRIVAL_SECONDS - 0.1
    assert j.echo_arrived() is True
    assert j.barge.arrived == j.echo_arrived
