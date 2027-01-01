"""
Clip gain before Gemma (hearing.py): a quiet clip is raised before it goes to Gemma, never a loud one, and the
voice-activity check still hears the original clip, so noise is not amplified into speech.

Fake Gemma and fake VAD: no network, no model, no audio device.
Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hearing_gain.py
"""

import base64
import io
import logging
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import hearing      # noqa: E402
import local_chat   # noqa: E402

RATE = hearing.SAMPLE_RATE
REPLY = "मेरा Python code चल नहीं रहा है"


def tone(amplitude, seconds=1.0):
    """A 220 Hz tone with the given peak amplitude."""
    return (amplitude * np.sin(2 * np.pi * 220 * np.arange(int(RATE * seconds)) / RATE)).astype(np.float32)


def peak(audio):
    return float(np.max(np.abs(audio)))


@pytest.fixture
def ears(monkeypatch, tmp_path):
    state = SimpleNamespace(speech=True, bodies=[], vad_inputs=[])

    def fake_request(path, body=None, timeout=10):
        if path in ("/models/load", "/models/unload"):
            return {}
        state.bodies.append(body)
        return {"choices": [{"message": {"role": "assistant", "content": REPLY}}]}

    def fake_vad(audio):
        state.vad_inputs.append(audio)
        return state.speech

    monkeypatch.setattr(hearing, "has_speech", fake_vad)
    monkeypatch.setattr(local_chat, "request", fake_request)
    monkeypatch.setattr(hearing, "_warned", set())
    monkeypatch.setattr(hearing, "WORDS_FILE", tmp_path / "no_hearing_words.txt")
    return state


def sent_samples(body):
    """The 16-bit WAV that went to Gemma, as float samples in -1..1."""
    data = body["messages"][0]["content"][0]["input_audio"]["data"]
    with wave.open(io.BytesIO(base64.b64decode(data))) as f:
        raw = f.readframes(f.getnframes())
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32767


# ----- _gained: the gain rule -------------------------------------------------

def test_constants_are_the_agreed_ones():
    assert hearing.GAIN_TARGET == 0.7
    assert hearing.MAX_GAIN == 10.0


def test_a_quiet_clip_is_raised_to_the_target_peak():
    quiet = tone(0.2)

    gained, gain = hearing._gained(quiet)

    assert gain == pytest.approx(0.7 / 0.2, rel=0.02)
    assert peak(gained) == pytest.approx(0.7, rel=0.02)
    assert gained.dtype == np.float32


def test_the_gain_is_capped_at_ten():
    very_quiet = tone(0.01)

    gained, gain = hearing._gained(very_quiet)

    assert gain == 10.0
    assert peak(gained) == pytest.approx(0.1, rel=0.02)


def test_a_loud_clip_is_returned_unchanged():
    loud = tone(0.9)

    gained, gain = hearing._gained(loud)

    assert gain == 1.0
    assert gained is loud


def test_all_zeros_are_returned_unchanged():
    silent = np.zeros(RATE, dtype=np.float32)

    gained, gain = hearing._gained(silent)

    assert gain == 1.0
    assert gained is silent


def test_an_empty_clip_is_returned_unchanged():
    empty = np.zeros(0, dtype=np.float32)

    gained, gain = hearing._gained(empty)

    assert gain == 1.0
    assert gained is empty


def test_the_input_array_is_not_modified():
    quiet = tone(0.2)
    before = quiet.copy()

    hearing._gained(quiet)

    assert np.array_equal(quiet, before)


def test_gained_samples_stay_inside_minus_one_to_one():
    # a clip whose 99.9th percentile is low but which has a few loud spikes: the gained spikes are clipped
    audio = tone(0.05)
    audio[100] = 0.9

    gained, gain = hearing._gained(audio)

    assert gain > 1
    assert float(gained.max()) <= 1.0 and float(gained.min()) >= -1.0


# ----- _hear: only the clip Gemma hears is gained ------------------------------

def test_the_wav_sent_to_gemma_is_the_gained_one(ears):
    quiet = tone(0.2)
    _, gain = hearing._gained(quiet)

    assert hearing.transcribe(quiet, {}) == REPLY

    sent = sent_samples(ears.bodies[0])
    expected = (quiet * gain).clip(-1, 1)
    assert np.allclose(sent, expected, atol=2 / 32767)
    assert peak(sent) == pytest.approx(0.7, rel=0.02)


def test_has_speech_receives_the_original_clip(ears):
    quiet = tone(0.2)
    before = quiet.copy()

    hearing.transcribe(quiet, {})

    assert len(ears.vad_inputs) == 1
    assert np.array_equal(ears.vad_inputs[0], before)
    assert peak(ears.vad_inputs[0]) == pytest.approx(0.2, rel=0.02)


def test_a_clip_that_is_not_speech_is_not_gained_or_sent(ears):
    ears.speech = False

    assert hearing.transcribe(tone(0.2), {}) == ""
    assert ears.bodies == []


def test_a_loud_clip_is_sent_unchanged(ears):
    loud = tone(0.9)

    hearing.transcribe(loud, {})

    assert np.allclose(sent_samples(ears.bodies[0]), loud, atol=2 / 32767)


def test_a_gained_clip_is_logged_without_words_or_audio(ears, caplog):
    with caplog.at_level(logging.INFO, logger="friday"):
        hearing.transcribe(tone(0.2), {})

    gain_lines = [r.getMessage() for r in caplog.records if "clip gain" in r.getMessage()]
    assert gain_lines == [f"hearing: clip gain x{0.7 / 0.2:.1f}"]
    assert REPLY not in gain_lines[0]


def test_no_gain_line_for_a_loud_clip(ears, caplog):
    with caplog.at_level(logging.INFO, logger="friday"):
        hearing.transcribe(tone(0.9), {})

    assert not [r for r in caplog.records if "clip gain" in r.getMessage()]
