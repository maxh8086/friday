"""
Tests for echo.py: Friday's own voice is removed from the microphone while she speaks.

The reference is what the speaker wrote, counted in samples on the canceller's clock. A fake clock drives the
time, and a fake processor stands in for pywebrtc_audio, except for the one test that runs the real WebRTC
processor on synthetic audio. No sound card or microphone is used.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_echo.py
"""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import echo  # noqa: E402
import wake  # noqa: E402

RATE = 16000
DELAY = 9600            # the speaker delay used by the synthetic echo: 0.6 s
BLOCK = RATE // 10      # 0.1 s of microphone and of reference


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class FakeProcessor:
    """Records each frame pair it is given; the output is the near frame times scale (0 = silence)."""

    def __init__(self, fail=False, scale=0.0):
        self.calls = []
        self.fail = fail
        self.scale = scale

    def process(self, near, far=None):
        if self.fail:
            raise RuntimeError("boom")
        self.calls.append((near.copy(), far.copy()))
        return (near * self.scale).astype(np.float32)


def speechlike(seconds, seed, rate=RATE):
    """Noise with a slow loudness wobble, so it has the bursts of speech."""
    rng = np.random.default_rng(seed)
    n = int(seconds * rate)
    t = np.arange(n) / rate
    envelope = 0.5 + 0.5 * np.abs(np.sin(2 * np.pi * 3.0 * t))
    return (0.2 * envelope * rng.standard_normal(n)).astype(np.float32)


def mic_with_echo(reference, seconds, seed, delay=DELAY, gain=0.3, noise=0.01):
    """Microphone noise plus the reference heard `delay` samples later (reference at 16 kHz)."""
    rng = np.random.default_rng(seed + 100)
    mic = (noise * rng.standard_normal(int(seconds * RATE))).astype(np.float32)
    n = min(len(reference), len(mic) - delay)
    mic[delay:delay + n] += gain * reference[:n]
    return mic


def block_at(mic, now):
    """The 0.1 s microphone block that arrives at time now (it ends at now)."""
    end = round(now * RATE)
    return mic[end - BLOCK:end].copy()


def tick(c, clock, reference, mic, k0, k1):
    """Ticks k0..k1-1, one per 0.1 s: the speaker writes its next 0.1 s, then the microphone block arrives.
    reference is the 16 kHz sound (zeros where nothing plays). Returns the processed microphone blocks."""
    outputs = []
    for k in range(k0, k1):
        clock.now = k / 10
        c.wrote(reference[k * BLOCK:(k + 1) * BLOCK], RATE)
        if k >= 1:
            outputs.append(c.process(block_at(mic, clock.now)))
    return outputs


def scene(seconds=3.0, seed=2):
    """Four sentences of `seconds`, one every 3 s, as the speaker would play them (16 kHz), and the microphone
    that hears them with the echo delay."""
    sound = speechlike(seconds, seed)
    reference = np.zeros(int(12 * RATE), np.float32)
    for k in range(4):
        reference[int(k * 3 * RATE):int(k * 3 * RATE) + len(sound)] = sound
    mic = mic_with_echo(reference, 13.5, seed)
    return reference, mic


def setup_echo(seconds=3.0, seed=2, make=None):
    """A canceller that has been fed the echo of the first sentence, then its sentence_done()."""
    clock = Clock()
    fake = make() if make else FakeProcessor()
    c = echo.Canceller(RATE, make_processor=lambda rate: fake, clock=clock)
    reference, mic = scene(seconds, seed)
    tick(c, clock, reference, mic, 0, round(seconds * 10) + 1)
    c.sentence_done()
    return c, clock, fake, reference, mic


def test_passthrough_before_anything_is_played():
    clock = Clock()
    fake = FakeProcessor()
    c = echo.Canceller(RATE, make_processor=lambda rate: fake, clock=clock)
    block = np.full(BLOCK, 0.1, np.float32)

    out = c.process(block)

    assert out is block
    assert fake.calls == []
    assert c.delay is None


def test_passthrough_when_the_package_is_missing():
    def missing(rate):
        raise ImportError("pywebrtc_audio is not installed")

    clock = Clock()
    c = echo.Canceller(RATE, make_processor=missing, clock=clock)
    block = np.full(BLOCK, 0.1, np.float32)
    c.wrote(speechlike(1.0, 1), RATE)
    c.sentence_done()

    assert c.available is False
    assert c.active() is False
    assert c.trusted() is False
    assert c.process(block) is block


def test_passthrough_after_the_processor_raises():
    c, clock, _, _, mic = setup_echo(make=lambda: FakeProcessor(fail=True))
    assert c.delay is not None

    clock.now = 3.6
    block = block_at(mic, clock.now)
    out = c.process(block)

    assert out is block
    assert c.available is False
    assert c.active() is False
    assert c.process(block_at(mic, 3.7)) is not None


def test_a_synthetic_echo_gives_the_speaker_delay():
    c, _, _, _, _ = setup_echo()

    assert c.delay == pytest.approx(0.6, abs=0.01)


def test_unrelated_noise_on_the_microphone_gives_no_delay():
    clock = Clock()
    c = echo.Canceller(RATE, make_processor=lambda rate: FakeProcessor(), clock=clock)
    sound = speechlike(4.0, 2)
    other = speechlike(6.0, 9)            # not an echo of the sound
    reference = np.concatenate([sound, np.zeros(RATE, np.float32)])
    tick(c, clock, reference, other, 0, 26)
    c.sentence_done()

    assert c.delay is None


def test_once_the_delay_is_known_frames_of_160_go_to_the_processor_in_microphone_order():
    c, clock, fake, reference, mic = setup_echo()
    fake.calls.clear()

    tick(c, clock, reference, mic, 31, 34)

    assert fake.calls, "the processor was never called"
    for near, far in fake.calls:
        assert len(near) == 160 and len(far) == 160
    first = fake.calls[0][0]
    starts = [i for i in range(len(mic) - 160) if np.array_equal(mic[i:i + 160], first)]
    assert starts, "the first frame is not a microphone frame"
    start = starts[0]
    for index, (near, _) in enumerate(fake.calls):
        assert np.array_equal(near, mic[start + index * 160:start + (index + 1) * 160])


def test_the_reference_is_resampled_block_by_block_like_one_pass():
    sound = speechlike(1.0, 5, rate=24000)
    clock = Clock()
    split = echo.Canceller(RATE, make_processor=lambda rate: FakeProcessor(), clock=clock)
    for k in range(10):
        clock.now = k / 10
        split.wrote(sound[k * 2400:(k + 1) * 2400], 24000)
    whole = echo.Canceller(RATE, make_processor=lambda rate: FakeProcessor(), clock=Clock())
    whole.wrote(sound, 24000)

    a = split._ref_clock_range(0, 16000)
    b = whole._ref_clock_range(0, 16000)

    assert split._ref_count in (whole._ref_count - 1, whole._ref_count, whole._ref_count + 1)
    m = min(split._ref_count, whole._ref_count) - 1
    assert np.allclose(a[:m], b[:m], atol=1e-5)


def test_played_at_24000_hz_is_resampled_to_the_canceller_rate():
    clock = Clock()
    c = echo.Canceller(RATE, make_processor=lambda rate: FakeProcessor(), clock=clock)
    c.wrote(np.zeros(24000, np.float32), 24000)     # one second at 24 kHz

    assert c._ref_count == RATE


def test_restarted_starts_a_new_reference_and_forgets_the_reductions_but_keeps_the_delay():
    c, clock, _, _, _ = setup_echo(make=lambda: FakeProcessor(scale=0.1))
    delay = c.delay
    assert c.delay is not None

    c.restarted()
    assert c.delay == delay
    assert c.trusted() is False

    clock.now = 5.0
    fresh = speechlike(0.1, 8)
    c.wrote(fresh, RATE)
    assert c._ref_clock_range(5 * RATE, 5 * RATE + 3)[0] == pytest.approx(fresh[0])
    assert c._ref_count == len(fresh)


def test_a_glitch_starts_a_new_warm_up_and_keeps_the_delay():
    c, clock, _, _, _ = setup_echo()
    delay = c.delay

    clock.now = 3.5
    c.wrote(np.zeros(BLOCK, np.float32), RATE, glitch=True)

    assert c.delay == delay
    assert len(c._epochs) >= 2


def test_trusted_needs_two_reductions_with_a_median_of_at_least_twelve_decibels():
    c, clock, fake, reference, mic = setup_echo(make=lambda: FakeProcessor(scale=0.1))
    tick(c, clock, reference, mic, 31, 61)
    c.sentence_done()
    assert c.trusted() is False, "one reduction is not enough"

    tick(c, clock, reference, mic, 61, 91)
    c.sentence_done()
    assert c.trusted() is True
    assert all(db >= echo.TRUST_DB for db in c.reductions)


def test_trusted_is_false_when_cancelling_only_halves_the_echo():
    c, clock, fake, reference, mic = setup_echo(make=lambda: FakeProcessor(scale=0.5))
    for first, last in ((31, 61), (61, 91), (91, 121)):
        tick(c, clock, reference, mic, first, last)
        c.sentence_done()

    assert len(c.reductions) >= 2
    assert c.trusted() is False


def test_active_ends_after_the_delay_and_the_after_window():
    c, clock, _, _, _ = setup_echo(seconds=2.5)
    # The sound ended at 2.5 s; the delay is about 0.6 s and the after window is 1.0 s.
    clock.now = 2.5 + 0.6 + echo.AFTER_SECONDS - 0.1
    assert c.active() is True
    clock.now = 2.5 + 0.6 + echo.AFTER_SECONDS + 0.1
    assert c.active() is False


def test_a_column_block_keeps_its_shape_and_dtype_while_cancelling():
    c, clock, _, _, mic = setup_echo(seconds=2.5)
    clock.now = 2.6
    column = block_at(mic, clock.now).reshape(-1, 1)

    out = c.process(column)

    assert out.shape == (BLOCK, 1)
    assert out.dtype == np.float32
    assert column.shape == (BLOCK, 1)


def test_the_processor_is_created_once_and_kept():
    made = []
    fake = FakeProcessor()

    def factory(rate):
        made.append(rate)
        return fake

    c = echo.Canceller(RATE, make_processor=factory, clock=Clock())
    c.wrote(speechlike(1.0, 4), RATE)
    c.sentence_done()
    c.restarted()
    c.wrote(speechlike(1.0, 5), RATE)
    c.sentence_done()

    assert made == [RATE]


def test_the_real_processor_removes_the_echo_while_friday_speaks():
    """WebRTC echo cancellation on speech-like sound: the echo is at least 10 dB quieter after 4 s."""
    clock = Clock()
    c = echo.Canceller(RATE, clock=clock)                    # the default processor: pywebrtc_audio
    first = speechlike(3.0, 3)
    second = speechlike(8.0, 4)
    total = 11.0
    reference = np.zeros(int(12 * RATE), np.float32)     # the ticks run to 11 s: one block past the end
    reference[:len(first)] = first
    second_start = int(3.0 * RATE)
    reference[second_start:second_start + len(second)] = second
    mic = (0.01 * np.random.default_rng(7).standard_normal(int(total * RATE))).astype(np.float32)
    mic[DELAY:DELAY + len(first)] += 0.3 * first[:len(mic) - DELAY]
    mic[second_start + DELAY:second_start + DELAY + len(second)] += 0.3 * second[:len(mic) - second_start - DELAY]

    tick(c, clock, reference, mic, 0, 31)                    # 3.0 s of the first sentence
    c.sentence_done()
    assert c.delay == pytest.approx(0.6, abs=0.02)

    outputs = tick(c, clock, reference, mic, 31, 111)        # 3.0 s to 11.0 s
    out = np.concatenate([o.reshape(-1) for o in outputs])
    start = int(3.0 * RATE) + DELAY + int(4.0 * RATE)        # 4 s into the echo of the second sentence
    end = int(11.0 * RATE)
    rms_in = np.sqrt(np.mean(np.square(mic[start:end])))
    rms_out = np.sqrt(np.mean(np.square(out[start - int(3.0 * RATE):end - int(3.0 * RATE)])))
    assert c.available is True
    assert 20 * np.log10(rms_out / rms_in) <= -10.0


# ----- the speaker slips: its callbacks stop for a while and no underflow is reported --------------------------
# Opening a microphone on Windows does this to the kept-open output stream. The samples are played later, not
# lost, so from then on the sample count is behind the clock.

STALL = 5               # ticks without an output callback: 0.5 s
STALL_AT = 35           # in the silence between the two sentences


def two_sentences():
    """A sentence at 0-3 s and another at 4-7 s of the reference."""
    reference = np.zeros(int(14 * RATE), np.float32)
    reference[:3 * RATE] = speechlike(3.0, 2)
    reference[4 * RATE:7 * RATE] = speechlike(3.0, 6)
    return reference


class Room:
    """The speaker and the microphone over time. A tick is 0.1 s: the speaker writes its next blocks, then the
    microphone delivers a block. The microphone hears what the speaker really played, DELAY later."""

    def __init__(self, reference, played=None):
        self.clock = Clock()
        self.fake = FakeProcessor()
        self.c = echo.Canceller(RATE, make_processor=lambda rate: self.fake, clock=self.clock)
        self.reference = reference
        self.mic = mic_with_echo(reference if played is None else played, 14.0, 2)
        self.written = 0
        self.tick = 0

    def run(self, until, writes=lambda k: 1):
        """Runs the ticks before `until`; writes(k) is the number of blocks the speaker writes at tick k."""
        while self.tick < until:
            self.clock.now = self.tick / 10
            for _ in range(writes(self.tick)):
                start = self.written * BLOCK
                self.c.wrote(self.reference[start:start + BLOCK], RATE)
                self.written += 1
            if self.tick >= 1:
                self.c.process(block_at(self.mic, self.clock.now))
            self.tick += 1


def stalled(k):
    return 0 if STALL_AT <= k < STALL_AT + STALL else 1


def slipped_room():
    """The first sentence measured, then a 0.5 s stall of the speaker: everything after it sounds 0.5 s late."""
    reference = two_sentences()
    cut = STALL_AT * BLOCK
    played = np.concatenate([reference[:cut], np.zeros(STALL * BLOCK, np.float32), reference[cut:]])
    room = Room(reference, played)
    room.run(31, stalled)
    room.c.sentence_done()
    assert room.c.delay == pytest.approx(0.6, abs=0.01)
    return room


def test_an_unreported_stall_of_the_speaker_does_not_change_the_measured_delay():
    room = slipped_room()

    room.run(82, stalled)                       # the second sentence and its echo
    room.c.sentence_done()

    assert room.c.delay == pytest.approx(0.6, abs=0.01)


def test_after_a_stall_the_processor_still_gets_the_reference_that_matches_the_echo():
    """Before the next measurement: the reference must lead the echo by the margin, as it did before the stall."""
    room = slipped_room()
    room.run(46, stalled)
    room.fake.calls.clear()

    room.run(72, stalled)                       # the second sentence, as the microphone hears it

    near = np.concatenate([n for n, _ in room.fake.calls]).astype(np.float64)
    far = np.concatenate([f for _, f in room.fake.calls]).astype(np.float64)
    lags = range(0, RATE)
    lead = max(lags, key=lambda lag: float(np.dot(near[lag:], far[:len(far) - lag])))
    assert lead == pytest.approx(echo.MARGIN_SECONDS * RATE, abs=0.01 * RATE)


def test_a_late_callback_that_catches_up_does_not_move_the_reference():
    """Three callbacks come late, all at once; nothing was played late, so the positions stay."""
    room = Room(two_sentences())
    room.run(31)
    room.c.sentence_done()
    k = 45 * BLOCK                                  # a sample written after the late callbacks
    before = room.c._clock_of_locked(k)

    room.run(46, lambda k: 0 if 35 <= k < 38 else 4 if k == 38 else 1)

    assert room.c._clock_of_locked(k) == before
    room.run(82)
    room.c.sentence_done()
    assert room.c.delay == pytest.approx(0.6, abs=0.01)


def test_a_slow_speaker_clock_is_followed():
    """The device takes its samples 2% slower than the clock: the error stays within the drift allowance."""
    room = Room(np.zeros(int(14 * RATE), np.float32))

    room.run(130, lambda k: 0 if k % 50 == 49 else 1)      # one block in fifty never asked for

    k = room.written * BLOCK - BLOCK                       # the last block written, at tick 129
    assert abs(room.c._clock_of_locked(k) - 129 * BLOCK) <= echo.DRIFT_SECONDS * RATE


def test_microphone_blocks_pass_through_the_process_hook_before_the_queue():
    seen = []

    def process(block):
        seen.append(len(block))
        return np.zeros_like(block)

    mic = wake.MicStream(RATE, open_stream=lambda callback: None, process=process)
    got = []
    mic._callback(np.ones(1600, np.float32), 1600, None, None)
    assert seen == [1600]
    assert np.all(mic.take() == 0)

    mic.attach(got.append)
    mic._callback(np.ones(1600, np.float32), 1600, None, None)
    assert seen == [1600, 1600]
    assert len(got) == 1 and np.all(got[0] == 0)


def test_the_microphone_position_is_re_anchored_only_when_the_clock_drifts():
    c, clock, _, _, mic = setup_echo(seconds=2.5)
    anchor = c._mic_anchor

    for k in (27, 28):                                      # on time: no change
        clock.now = k / 10
        c.process(block_at(mic, clock.now))
    assert c._mic_anchor == anchor

    clock.now = 3.2                                         # 0.1 s late and more: drifted
    c.process(block_at(mic, clock.now))
    assert c._mic_anchor != anchor


def test_a_re_anchor_starts_a_new_warm_up():
    """A reopened microphone comes back late by a gap, and its first block may be late too: the next, sooner
    block must still pull the position back."""
    c, clock, _, _, mic = setup_echo(seconds=2.5)
    clock.now = 3.2                                         # the gap: re-anchored from this block
    c.process(block_at(mic, clock.now))
    late = c._mic_anchor

    clock.now = 3.25                                        # due at 3.3: this one is 50 ms sooner
    c.process(block_at(mic, clock.now))
    assert c._mic_anchor == late - round(0.05 * RATE)
