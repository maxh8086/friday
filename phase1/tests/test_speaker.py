"""
Tests for speaker.py: Friday's speech goes through one output stream that is kept open, so the speaker delay
stays steady between sentences. Every stream here is a fake; no sound card is opened and nothing is played.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_speaker.py
"""

import logging
import sys
import threading
from pathlib import Path

import numpy as np
import sounddevice as sd

sys.path.insert(0, str(Path(__file__).parent.parent))
import speaker  # noqa: E402

RATE = 24000


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class FakeStream:
    """Stands in for sd.OutputStream. tick() plays the callback once, as PortAudio would."""

    def __init__(self, rate, callback, log):
        self.rate = rate
        self.callback = callback
        self.active = False
        self.closed = False
        self.stopped_calls = 0
        self.log = log

    def start(self):
        self.active = True
        self.log.append(("start", self.rate))

    def stop(self):
        self.stopped_calls += 1
        self.active = False

    def close(self):
        self.closed = True
        self.active = False

    def tick(self, frames=2400, status=None):
        out = np.full((frames, 1), 9.0, np.float32)     # 9.0 marks anything the callback did not write
        try:
            self.callback(out, frames, None, status)
        except sd.CallbackStop:
            self.active = False
        return out.reshape(-1)


class Factory:
    def __init__(self, fail=False):
        self.streams = []
        self.log = []
        self.fail = fail

    def __call__(self, rate, callback):
        if self.fail:
            raise OSError("no output device")
        stream = FakeStream(rate, callback, self.log)
        self.streams.append(stream)
        return stream


def make(clock=None, factory=None, on_played=None, on_open=None):
    clock = clock or Clock()
    factory = factory or Factory()
    played = on_played if on_played is not None else (lambda *args: None)
    spk = speaker.Speaker(on_played=played, on_open=on_open, open_stream=factory, clock=clock)
    return spk, factory, clock


def test_constants_match_the_spec():
    assert speaker.IDLE_SECONDS == 120.0
    assert speaker.STALL_SECONDS == 1.0


def test_play_returns_false_when_no_stream_can_open_and_never_raises(caplog, monkeypatch):
    monkeypatch.setattr(speaker, "log", logging.getLogger("friday"))     # the warning is checked here
    spk, factory, _ = make(factory=Factory(fail=True))

    assert spk.play(np.zeros(100, np.float32), RATE) is False
    assert spk.play(np.zeros(100, np.float32), RATE) is False
    assert spk.playing() is False
    warnings = [r for r in caplog.records if "speaker" in r.getMessage()]
    assert len(warnings) == 1, "one warning, not one per failed play"


def test_default_factory_is_used_when_none_is_given(monkeypatch):
    made = []

    def refuse(rate, callback):
        made.append(rate)
        raise RuntimeError("tests never open an output stream")

    monkeypatch.setattr(speaker, "_default_open", refuse)
    spk = speaker.Speaker()

    assert spk.play(np.zeros(10, np.float32), RATE) is False
    assert made == [RATE]


def test_one_stream_is_kept_across_sentences_and_opened_once():
    spk, factory, _ = make()

    assert spk.play(np.ones(480, np.float32), RATE) is True
    factory.streams[0].tick()
    assert spk.play(np.ones(480, np.float32), RATE) is True

    assert len(factory.streams) == 1
    assert factory.streams[0].closed is False
    assert factory.log == [("start", RATE)]


def test_on_open_runs_once_per_open_before_the_first_sample_is_written():
    order = []
    spk, factory, _ = make(on_open=lambda: order.append("open"),
                           on_played=lambda out, rate, glitch: order.append(("played", rate)))

    spk.play(np.ones(240, np.float32), RATE)
    factory.streams[0].tick(frames=240)
    spk.play(np.ones(240, np.float32), RATE)

    assert order[0] == "open"
    assert order.count("open") == 1
    assert order[1] == ("played", RATE)


def test_callback_writes_the_samples_in_order_then_zeros_and_reports_the_copy():
    reports = []
    spk, factory, _ = make(on_played=lambda out, rate, glitch: reports.append((out.copy(), rate, glitch)))
    first = np.arange(1, 301, dtype=np.float32) / 1000
    spk.play(first, RATE)

    out = factory.streams[0].tick(frames=500)

    assert np.array_equal(out[:300], first)
    assert np.all(out[300:] == 0)
    assert len(reports) == 1
    played, rate, glitch = reports[0]
    assert rate == RATE and glitch is False
    assert played.ndim == 1 and np.array_equal(played, out)


def test_a_sentence_longer_than_a_callback_continues_in_the_next_one():
    spk, factory, _ = make()
    sentence = np.arange(1, 1001, dtype=np.float32)
    spk.play(sentence, RATE)
    stream = factory.streams[0]

    a = stream.tick(frames=600)
    b = stream.tick(frames=600)

    assert np.array_equal(np.concatenate([a, b])[:1000], sentence)
    assert np.all(b[400:] == 0)


def test_status_flag_reaches_on_played_as_glitch():
    reports = []
    spk, factory, _ = make(on_played=lambda out, rate, glitch: reports.append(glitch))
    spk.play(np.ones(100, np.float32), RATE)

    factory.streams[0].tick(frames=100, status="underflow")

    assert reports == [True]


def test_stop_drops_what_has_not_been_handed_over_and_keeps_the_stream():
    spk, factory, _ = make()
    spk.play(np.ones(24000, np.float32), RATE)
    stream = factory.streams[0]
    stream.tick(frames=2400)

    spk.stop()
    out = stream.tick(frames=2400)

    assert np.all(out == 0)
    assert stream.closed is False
    assert spk.playing() is False


def test_playing_is_true_until_the_samples_are_handed_to_the_device():
    spk, factory, _ = make()
    spk.play(np.ones(4800, np.float32), RATE)
    stream = factory.streams[0]

    assert spk.playing() is True
    stream.tick(frames=2400)
    assert spk.playing() is True
    stream.tick(frames=2400)
    assert spk.playing() is False


def test_after_two_minutes_with_nothing_to_play_the_stream_stops_itself_and_the_next_play_reopens():
    clock = Clock()
    spk, factory, _ = make(clock=clock)
    spk.play(np.ones(240, np.float32), RATE)
    first = factory.streams[0]
    first.tick(frames=240)

    for step in range(1, 120):                  # keep the callback alive every 0.5 s
        clock.now = step * 0.5
        first.tick(frames=240)
    assert first.active is True

    clock.now = 60.0 + speaker.IDLE_SECONDS + 1.0
    first.tick(frames=240)                      # nothing to play for longer than IDLE_SECONDS
    assert first.active is False

    assert spk.play(np.ones(240, np.float32), RATE) is True
    assert len(factory.streams) == 2
    assert first.closed is True


def test_idle_stop_still_writes_zeros_and_reports_that_block():
    clock = Clock()
    reports = []
    spk, factory, _ = make(clock=clock, on_played=lambda out, rate, glitch: reports.append(out.copy()))
    spk.play(np.ones(10, np.float32), RATE)
    stream = factory.streams[0]
    stream.tick(frames=10)
    clock.now = speaker.IDLE_SECONDS + 5.0

    out = stream.tick(frames=240)

    assert np.all(out == 0)
    assert len(reports) == 2 and len(reports[1]) == 240


def test_a_stalled_stream_is_dead_and_play_opens_a_new_one():
    clock = Clock()
    spk, factory, _ = make(clock=clock)
    spk.play(np.ones(48000, np.float32), RATE)
    first = factory.streams[0]
    first.tick(frames=2400)

    clock.now = speaker.STALL_SECONDS + 0.5          # no callback for longer than STALL_SECONDS
    assert spk.playing() is False
    assert spk.play(np.ones(240, np.float32), RATE) is True

    assert len(factory.streams) == 2
    assert first.closed is True


def test_a_stream_that_is_not_active_is_reopened():
    spk, factory, _ = make()
    spk.play(np.ones(240, np.float32), RATE)
    factory.streams[0].active = False

    spk.play(np.ones(240, np.float32), RATE)

    assert len(factory.streams) == 2


def test_a_new_rate_reopens_the_stream_at_that_rate():
    spk, factory, _ = make()
    spk.play(np.ones(240, np.float32), RATE)
    factory.streams[0].tick(frames=240)

    spk.play(np.ones(240, np.float32), 16000)

    assert [s.rate for s in factory.streams] == [RATE, 16000]


def test_a_callback_is_never_refused_and_a_failing_on_played_is_swallowed():
    def broken(out, rate, glitch):
        raise ValueError("the echo canceller failed")

    spk, factory, _ = make(on_played=broken)
    spk.play(np.ones(100, np.float32), RATE)

    factory.streams[0].tick(frames=100)          # must not raise
    assert spk.playing() is False


def test_close_stops_and_closes_the_stream_and_forgets_the_queue():
    spk, factory, _ = make()
    spk.play(np.ones(48000, np.float32), RATE)
    stream = factory.streams[0]

    spk.close()

    assert stream.closed is True
    assert spk.playing() is False


def test_the_stream_is_not_rebuilt_after_a_failed_open_until_the_next_play():
    fail = Factory(fail=True)
    spk, _, _ = make(factory=fail)
    assert spk.play(np.ones(10, np.float32), RATE) is False

    fail.fail = False
    assert spk.play(np.ones(10, np.float32), RATE) is True
    assert len(fail.streams) == 1


def test_a_callback_that_runs_as_the_stream_starts_still_gets_the_rate():
    """PortAudio may call back on its own thread before play() has finished opening the stream."""
    reports = []

    class EarlyStream(FakeStream):
        def start(self):
            super().start()
            self.thread = threading.Thread(target=self.tick, kwargs={"frames": 100})
            self.thread.start()

    made = []

    def factory(rate, callback):
        made.append(EarlyStream(rate, callback, []))
        return made[-1]

    spk = speaker.Speaker(on_played=lambda out, rate, glitch: reports.append(rate), open_stream=factory)
    assert spk.play(np.ones(100, np.float32), RATE) is True
    made[0].thread.join(timeout=2.0)

    assert reports == [RATE]
