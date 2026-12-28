"""
One-breath commands (v0.2.5): "Friday, what time is it" in one breath.

Covers the microphone owner (wake.MicStream), the address check (wake.addressed_rest), the hand-over from
the wake listener to a listening round, the name-only and words-after-name rounds, the setting, the Talk
press while the wake stream is open, yield, the talk-over Ear, queue overflow and the turn log fields.

Run from phase1:   .venv\\Scripts\\python.exe -m pytest tests\\test_one_breath.py -q -p no:cacheprovider
No microphone, speaker or model is used (see test_listening.py for the fakes).
"""

import asyncio
import contextlib
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server     # noqa: E402
import wake       # noqa: E402
import settings   # noqa: E402
import turnlog    # noqa: E402
from test_listening import (env, run, speech, silence, fake_listener,  # noqa: E402,F401  (env is a fixture)
                            RATE, BLOCK, TIMEOUT)


def block(value=0.0):
    return np.full((BLOCK, 1), value, np.float32)


def clip_audio(seconds=1.0):
    """A loud clip, as the wake listener hands it over: 1-D float32, a name spoken."""
    return (0.3 * np.ones(int(RATE * seconds))).astype(np.float32)


class FakeStream:
    def __init__(self, callback):
        self.callback = callback
        self.started = self.stopped = self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


def make_mic(opened):
    def factory(callback):
        stream = FakeStream(callback)
        opened.append(stream)
        return stream
    return wake.MicStream(RATE, open_stream=factory)


# ---------------------------------------------------------------------------
# addressed_rest and the script label (pure)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("Friday, what time is it", "what time is it"),
    ("Friday what time is it", "what time is it"),
    ("Hey Friday, what time is it", "what time is it"),
    ("ok friday what time", "what time"),
    ("Hi Friday", ""),
    ("Friday", ""),
    ("Friday.", ""),
    ("फ्राइडे, क्या समय है", "क्या समय है"),
    ("see you on Friday", None),
    ("Friday's plan", None),
    ("what happened on Friday", None),
    ("", None),
    (None, None),
])
def test_addressed_rest_takes_the_words_after_a_leading_name(text, expected):
    assert wake.addressed_rest(text) == expected


def test_script_of_labels_latin_devanagari_and_mixed():
    assert wake.script_of("what time is it") == "latin"
    assert wake.script_of("क्या समय है") == "devanagari"
    assert wake.script_of("what समय is it") == "mixed"


# ---------------------------------------------------------------------------
# wake.MicStream: one stream, a bounded queue, one hand-over order
# ---------------------------------------------------------------------------
def test_micstream_hand_over_keeps_clip_backlog_and_new_blocks_in_order():
    opened = []
    mic = make_mic(opened)
    mic.open()
    push = opened[0].callback
    push(block(0), BLOCK, None, None)
    push(block(1), BLOCK, None, None)
    assert float(mic.take()[0, 0]) == 0.0                 # the listener read block 0 ...
    push(block(2), BLOCK, None, None)                     # ... and block 2 arrives during transcription
    got = []
    mic.attach(lambda b: got.append(float(b[0, 0])), prefix=[block(9)])
    push(block(3), BLOCK, None, None)
    assert got == [9.0, 1.0, 2.0, 3.0]                    # clip, then backlog, then new; nothing lost or repeated


def test_micstream_queue_drops_the_oldest_blocks_past_ten_seconds():
    opened = []
    mic = make_mic(opened)
    mic.open()
    for i in range(120):                                  # 12 s of 100 ms blocks
        opened[0].callback(block(i), BLOCK, None, None)
    assert mic.dropped == 20
    assert float(mic.take()[0, 0]) == 20.0                # the oldest two seconds went, the rest stayed in order


def test_micstream_one_stream_at_a_time_and_close_releases_it():
    opened = []
    mic = make_mic(opened)
    mic.open()
    mic.open()
    assert len(opened) == 1
    assert opened[0].started
    mic.close()
    assert opened[0].stopped and opened[0].closed
    assert mic.is_open is False


def test_listener_feeds_the_queue_to_the_ear_in_order():
    opened = []
    mic = make_mic(opened)
    mic.open()
    for i in range(3):
        opened[0].callback(block(i), BLOCK, None, None)
    seen = []

    class Ear:                                            # stands in for bargein.Ear: it is fed the queue, in order
        def feed(self, samples):
            seen.append(float(samples[0]))
            return np.zeros(1) if len(seen) == 3 else None

    assert wake.listen_for_utterance(RATE, lambda: False, Ear(), mic) is not None
    assert seen == [0.0, 1.0, 2.0]


# ---------------------------------------------------------------------------
# the setting and the turn log
# ---------------------------------------------------------------------------
def test_one_breath_is_on_by_default_and_follows_the_saved_setting(monkeypatch):
    monkeypatch.setattr(settings, "_read_preferences", lambda: {})
    assert settings.one_breath() is True
    monkeypatch.setattr(settings, "_read_preferences", lambda: {"one_breath": False})
    assert settings.one_breath() is False


def test_turn_log_knows_the_one_breath_trigger_and_the_new_fields():
    assert turnlog.VERSION == "0.2.27"
    turn = turnlog.Turn("wake_one_breath")
    assert turn._base["trigger"] == "wake_one_breath"
    turn.set(words_after_name=4, script="mixed")
    assert turn.has("words_after_name") and turn.has("script")


def test_a_refused_talk_press_while_a_round_is_open_records_busy(env, monkeypatch):
    finished = []
    monkeypatch.setattr(turnlog.Turn, "finish", lambda self, outcome, error="": finished.append(outcome))
    j = env.j
    j.stream = object()                                   # a round is open

    async def body():
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
    run(env, body)
    assert finished == ["busy"]


# ---------------------------------------------------------------------------
# the rounds: name only, words after the name, mid-sentence name
# ---------------------------------------------------------------------------
def name_only_seed(env, monkeypatch, tones):
    monkeypatch.setattr(server.sounds, "ready", lambda: tones.append("ready"))
    mic = wake.MicStream(RATE)
    mic.open()
    return wake.Seed(clip=clip_audio(), mic=mic, rest="", words=0, name_only=True)


def test_name_only_plays_the_ready_tone_and_the_clip_does_not_count(env, monkeypatch):
    tones = []
    seed = name_only_seed(env, monkeypatch, tones)
    j = env.j

    async def body():
        assert await asyncio.wait_for(j._open_microphone(ready_tone=True, seed=seed), TIMEOUT) is True
    run(env, body)
    assert tones == ["ready"]
    assert j.stream is seed.mic
    assert j.listen_samples == 0 and j.heard_speech is False and j.peak == 0.0 and j.quiet_samples == 0


def test_name_only_talk_check_ignores_the_clip(env, monkeypatch):
    seed = name_only_seed(env, monkeypatch, [])
    j = env.j

    async def body():
        assert await asyncio.wait_for(j._open_microphone(ready_tone=True, seed=seed), TIMEOUT) is True
        return await asyncio.wait_for(j._check_talking(False), TIMEOUT)
    # the clip is loud (the fake voice detector says "speaking" for it), but no speech came after it
    assert run(env, body) == (False, None)


def test_name_only_blocks_captured_while_the_tone_plays_are_dropped(env, monkeypatch):
    tones = []
    seed = name_only_seed(env, monkeypatch, tones)
    j = env.j
    monkeypatch.setattr(server.sounds, "ready", lambda: (tones.append("ready"), env.streams[0].callback(block(0.5), BLOCK, None, None)))

    async def body():
        assert await asyncio.wait_for(j._open_microphone(ready_tone=True, seed=seed), TIMEOUT) is True
    run(env, body)
    assert j.listen_samples == 0 and j.heard_speech is False
    assert len(j.chunks) == 1                             # only the clip is in the recording


def test_name_only_round_ends_nothing_eight_seconds_after_the_clip(env, monkeypatch):
    seed = name_only_seed(env, monkeypatch, [])
    j = env.j

    async def body():
        assert await asyncio.wait_for(j._open_microphone(ready_tone=True, seed=seed), TIMEOUT) is True
        for _ in range(79):                               # 7.9 s of quiet after the clip
            env.streams[0].callback(block(0.0), BLOCK, None, None)
        assert j.end_reason is None
        env.streams[0].callback(block(0.0), BLOCK, None, None)   # 8.0 s
        assert j.end_reason == "nothing"
    run(env, body)


def test_words_after_the_name_join_the_round_with_no_tone_and_handle_gets_the_request(env, monkeypatch):
    tones, handled = [], []
    monkeypatch.setattr(server.sounds, "ready", lambda: tones.append("ready"))
    monkeypatch.setattr(server.sounds, "done", lambda: None)
    monkeypatch.setattr(server, "SILENCE_SECONDS", 5.0)
    env.transcribe_result = "Friday what time is it"
    j = env.j

    async def fake_handle(text, **kwargs):
        handled.append(text)
    j.handle = fake_handle
    mic = wake.MicStream(RATE)
    mic.open()
    seed = wake.Seed(clip=clip_audio(), mic=mic, rest="what time is it", words=4, name_only=False)

    async def body():
        assert await asyncio.wait_for(j._open_microphone(ready_tone=True, seed=seed), TIMEOUT) is True
        assert j.end_reason is None
        for _ in range(49):                               # 4.9 s of quiet after the clip
            env.streams[0].callback(block(0.0), BLOCK, None, None)
        assert j.end_reason is None
        env.streams[0].callback(block(0.0), BLOCK, None, None)   # 5.0 s
        assert j.end_reason == "silence"
        await asyncio.wait_for(j.stop_listening(), TIMEOUT)
    run(env, body)
    assert tones == []
    assert handled == ["what time is it"]


def test_a_name_mid_sentence_drops_the_clip_and_starts_the_usual_round(env, monkeypatch):
    seeds = []
    env.transcribe_result = ""
    env.transcribe_impl = lambda n: "see you on Friday"
    fake_listener([clip_audio()], monkeypatch)
    j = env.j

    async def start(seed=None):
        seeds.append(seed)
    j.start_listening = start

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            async def until_started():
                while not seeds:
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(until_started(), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    run(env, body)
    assert seeds == [None]


def test_the_wake_loop_hands_a_name_and_request_to_the_round_with_the_setting_on(env, monkeypatch):
    seeds = []
    env.transcribe_impl = lambda n: "Friday, what time is it"
    fake_listener([clip_audio()], monkeypatch)
    j = env.j

    async def start(seed=None):
        seeds.append(seed)
    j.start_listening = start

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            async def until_started():
                while not seeds:
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(until_started(), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    run(env, body)
    assert seeds[0] is not None
    assert seeds[0].rest == "what time is it" and seeds[0].words == 4 and seeds[0].name_only is False


def test_the_wake_loop_passes_no_seed_when_the_setting_is_off(env, monkeypatch):
    seeds = []
    monkeypatch.setattr(server.settings, "one_breath", lambda: False)
    env.transcribe_impl = lambda n: "Friday, what time is it"
    fake_listener([clip_audio()], monkeypatch)
    j = env.j

    async def start(seed=None):
        seeds.append(seed)
    j.start_listening = start

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            async def until_started():
                while not seeds:
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(until_started(), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    run(env, body)
    assert seeds == [None]


def test_the_hand_over_keeps_the_order_of_blocks_that_arrive_during_transcription(env, monkeypatch):
    def transcribe(call_number):
        if call_number == 1:                              # the wake check: blocks 1, 2, 3 arrive meanwhile
            for value in (1.0, 2.0, 3.0):
                env.streams[0].callback(block(value), BLOCK, None, None)
            return "Friday what time is it"
        return "Friday what time is it"
    env.transcribe_impl = transcribe
    fake_listener([clip_audio()], monkeypatch)
    j = env.j

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            async def until_round():
                while j.stream is None:
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(until_round(), TIMEOUT)
            values = [float(c[0, 0]) for c in j.chunks]
            assert values[-3:] == [1.0, 2.0, 3.0]
            assert len(j.chunks) > 3                      # the clip's blocks come before them
            await asyncio.wait_for(j.stop_listening(cancel=True), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    run(env, body)


# ---------------------------------------------------------------------------
# one owner: Talk, yield, quit
# ---------------------------------------------------------------------------
def test_a_talk_press_closes_the_wake_stream_so_one_stream_is_open(env):
    j = env.j
    wake_mic = wake.MicStream(RATE)
    wake_mic.open()
    j.wake_mic = wake_mic

    async def body():
        assert await asyncio.wait_for(j._open_microphone(ready_tone=False), TIMEOUT) is True
    run(env, body)
    open_streams = [s for s in env.streams if not s.closed]
    assert open_streams == [j.stream]
    assert j.wake_mic is None


def test_yield_closes_the_wake_stream(env, monkeypatch):
    fake_listener([], monkeypatch)                        # the listener waits in silence until it is told to stop
    j = env.j

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            async def until_open():
                while j.wake_mic is None or not j.wake_mic.is_open:
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(until_open(), TIMEOUT)
            j.quitting.set()                              # the wake listener must yield
            async def until_closed():
                while j.wake_mic is not None:
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(until_closed(), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    run(env, body)
    assert env.streams and all(s.closed for s in env.streams)


def test_talk_over_still_reaches_the_ear_from_the_queue(env):
    # the Ear is fed by the wake listener from the same queue; the barge-in code itself is in test_talk_over.py
    opened = []
    mic = make_mic(opened)
    mic.open()
    opened[0].callback(block(0.25), BLOCK, None, None)
    got = []

    class Ear:
        def feed(self, samples):
            got.append(float(samples[0]))
            return np.zeros(1)
    wake.listen_for_utterance(RATE, lambda: False, Ear(), mic)
    assert got == [0.25]


# ---------------------------------------------------------------------------
# review fixes: block size, and talk-over backlog
# ---------------------------------------------------------------------------
def test_micstream_opens_the_stream_with_the_wake_block_size(monkeypatch):
    opened = []

    class RecordingSD:
        @staticmethod
        def InputStream(**kwargs):
            opened.append(kwargs)
            return FakeStream(kwargs["callback"])
    monkeypatch.setattr(wake, "sd", RecordingSD)
    mic = wake.MicStream(RATE)
    mic.open()
    assert opened[0]["blocksize"] == int(wake.CHUNK_SECONDS * RATE) == BLOCK


def _backlog_mic(env, blocks=5):
    mic = wake.MicStream(RATE)
    mic.open()                                            # the wake.sd fake from test_listening.env
    for i in range(blocks):
        env.streams[-1].callback(block(i), BLOCK, None, None)
    return mic


def _listen_once(env, monkeypatch):
    """Replaces the wake listener: records the backlog it is given, then makes the wake loop yield."""
    seen = []
    j = env.j

    def listen(samplerate, stop, detector, mic=None):
        seen.append(mic.queued)
        j.quitting.set()
        return None
    monkeypatch.setattr(wake, "listen_for_utterance", listen)
    return seen


def test_talk_over_discards_the_backlog_while_a_reply_is_spoken(env, monkeypatch):
    seen = _listen_once(env, monkeypatch)
    j = env.j
    j.state = "speaking"
    j.busy = True
    j.wake_mic = _backlog_mic(env)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until_true(lambda: seen), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    run(env, body)
    assert seen == [0]                                    # the old reply's audio is not heard late


def test_talk_over_discards_the_backlog_after_a_reply_that_ended_speaking(env, monkeypatch):
    seen = _listen_once(env, monkeypatch)
    j = env.j
    j.state = "idle"
    j._wake_spoke_last = True                             # the previous pass ended while speaking
    j.wake_mic = _backlog_mic(env)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until_true(lambda: seen), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    run(env, body)
    assert seen == [0]


def test_idle_keeps_the_backlog_for_the_wake_listener(env, monkeypatch):
    seen = _listen_once(env, monkeypatch)
    j = env.j
    j.state = "idle"
    j.wake_mic = _backlog_mic(env)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until_true(lambda: seen), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    run(env, body)
    assert seen == [5]


def test_a_pass_that_ends_while_speaking_is_remembered(env, monkeypatch):
    seen = _listen_once(env, monkeypatch)
    j = env.j
    j.state = "speaking"
    j.busy = True
    j.wake_mic = _backlog_mic(env)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until_true(lambda: j._wake_spoke_last), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
    run(env, body)
    assert j._wake_spoke_last is True


async def _until_true(predicate):
    while not predicate():
        await asyncio.sleep(0.01)
