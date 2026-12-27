"""
Tests for the autotune effect on Kokoro's voice (voice_fx.py).

A harmonic tone at 225 Hz must come out at the nearest note of the C major pentatonic scale (A3, 220 Hz).
Silence and noise stay unchanged, length and dtype are kept, empty and bad input never raise.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_voice_fx.py
"""

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
import voice_fx  # noqa: E402

RATE = 24000


def harmonic(freq, seconds=1.0, rate=RATE):
    t = np.arange(int(seconds * rate)) / rate
    tone = sum(np.sin(2 * np.pi * freq * k * t) / k for k in range(1, 6))
    return (0.3 * tone).astype(np.float32)


def peak_hz(samples, rate=RATE):
    window = samples * np.hanning(len(samples))
    spectrum = np.abs(np.fft.rfft(window, 4 * len(samples)))
    freqs = np.fft.rfftfreq(4 * len(samples), 1.0 / rate)
    spectrum[freqs < 50] = 0.0
    return float(freqs[np.argmax(spectrum)])


def test_225_hz_tone_comes_out_at_the_nearest_pentatonic_note():
    out = voice_fx.autotune(harmonic(225.0), RATE)

    middle = out[int(0.2 * RATE):int(0.8 * RATE)]
    assert abs(peak_hz(middle) - 220.0) / 220.0 < 0.015


def test_nearest_pentatonic_note_helper():
    assert abs(voice_fx.nearest_pentatonic_hz(225.0) - 220.0) < 0.5
    assert abs(voice_fx.nearest_pentatonic_hz(261.63) - 261.63) < 0.5   # C4 stays C4


def test_length_and_dtype_are_kept():
    tone = harmonic(225.0, seconds=0.5)

    out = voice_fx.autotune(tone, RATE)

    assert out.shape == tone.shape
    assert out.dtype == np.float32


def test_silence_stays_silent():
    silence = np.zeros(RATE, np.float32)

    out = voice_fx.autotune(silence, RATE)

    np.testing.assert_allclose(out, silence, atol=1e-6)


def test_noise_stays_essentially_unchanged():
    rng = np.random.default_rng(1)
    noise = (0.1 * rng.standard_normal(RATE)).astype(np.float32)

    out = voice_fx.autotune(noise, RATE)

    np.testing.assert_allclose(out, noise, atol=1e-6)


def test_empty_input_comes_back_empty():
    empty = np.zeros(0, np.float32)

    out = voice_fx.autotune(empty, RATE)

    assert out.size == 0 and out.dtype == np.float32


def test_bad_input_never_raises_and_returns_the_input():
    tone = harmonic(225.0, seconds=0.2)

    assert voice_fx.autotune(None, RATE) is None
    assert np.array_equal(voice_fx.autotune(tone, 0), tone)


def test_ten_seconds_is_fast_enough():
    tone = harmonic(225.0, seconds=10.0)

    started = time.perf_counter()
    voice_fx.autotune(tone, RATE)

    assert time.perf_counter() - started < 1.0
