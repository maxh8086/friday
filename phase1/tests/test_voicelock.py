"""
Tests for voicelock.py: the caller voice lock. Fake embedder only: each fake clip carries its own
"voice" in its first two samples, and the fake embedder returns those two numbers. No model, no microphone.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_voicelock.py
"""

import logging
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import settings  # noqa: E402
import voicelock  # noqa: E402
from voicelock import load_embedder as real_load_embedder  # noqa: E402  (conftest fakes voicelock.load_embedder)

RATE = 16000


def clip(seconds, vx, vy):
    """A fake clip of the given length whose 'voice' is the vector (vx, vy). The whole clip is voiced (a steady
    tone), so none of it is trimmed as silence."""
    audio = np.full(int(seconds * RATE), 0.3, np.float32)
    audio[0], audio[1] = vx, vy
    return audio


def padded(speech_seconds, vx, vy, lead=1.5, tail=1.5):
    """A clip like a real capture: silence, then the speech with its voice marker, then silence. The lead and tail
    are whole 20 ms blocks, so the speech starts exactly at the marker."""
    audio = np.zeros(int((lead + speech_seconds + tail) * RATE), np.float32)
    start = int(lead * RATE)
    audio[start:start + int(speech_seconds * RATE)] = 0.3
    audio[start], audio[start + 1] = vx, vy
    return audio


def fake_embed(audio, rate):
    return np.array([audio[0], audio[1]], np.float64)


def lock():
    return voicelock.VoiceLock(fake_embed)


def unit(angle):
    return math.cos(angle), math.sin(angle)


def test_not_locked_accepts_anyone():
    voice_lock = lock()
    assert voice_lock.accepts(clip(2.0, 0, 1), RATE) is True


def test_no_embedder_never_locks():
    voice_lock = voicelock.VoiceLock(None)
    assert voice_lock.available is False
    assert voice_lock.start(clip(1.5, 1, 0), RATE) is False
    assert voice_lock.locked is False


def test_wake_clip_locks_same_voice_passes_other_voice_fails():
    voice_lock = lock()
    assert voice_lock.start(clip(1.2, 1, 0), RATE) is True
    assert voice_lock.locked is True
    assert voice_lock.accepts(clip(1.5, 1, 0), RATE) is True
    assert voice_lock.accepts(clip(1.5, 0, 1), RATE) is False


def test_wake_only_threshold_is_0_30_and_command_raises_it_to_0_50():
    voice_lock = lock()
    voice_lock.start(clip(1.2, 1, 0), RATE)
    cosine_04 = unit(math.acos(0.4))                 # cosine 0.4 against the wake voice
    assert voice_lock.accepts(clip(1.5, *cosine_04), RATE) is True     # 0.4 >= 0.30
    assert voice_lock.add_command(clip(1.5, 1, 0), RATE) is True       # same voice as the wake clip
    assert voice_lock.accepts(clip(1.5, *cosine_04), RATE) is False    # 0.4 < 0.50


def test_only_the_first_command_of_at_least_one_second_is_averaged_in():
    voice_lock = lock()
    voice_lock.start(clip(1.2, 1, 0), RATE)
    assert voice_lock.add_command(clip(0.5, 0, 1), RATE) is False      # under 1 s: not used
    assert voice_lock.add_command(clip(1.4, 1, 0), RATE) is True
    assert voice_lock.add_command(clip(1.4, 0, 1), RATE) is False      # only the first one counts


def test_short_clip_is_not_checked_for_voice():
    voice_lock = lock()
    voice_lock.start(clip(1.2, 1, 0), RATE)
    assert voice_lock.accepts(clip(0.6, 0, 1), RATE) is True


def test_short_clip_that_says_the_name_is_checked_for_voice():
    voice_lock = lock()
    voice_lock.start(clip(1.2, 1, 0), RATE)
    assert voice_lock.accepts(clip(0.6, 0, 1), RATE, names_friday=True) is False
    assert voice_lock.accepts(clip(0.6, 1, 0), RATE, names_friday=True) is True


def test_end_releases_the_lock_and_forgets_the_voice():
    voice_lock = lock()
    voice_lock.start(clip(1.2, 1, 0), RATE)
    voice_lock.add_command(clip(1.4, 1, 0), RATE)
    voice_lock.end()
    assert voice_lock.locked is False
    assert voice_lock.accepts(clip(1.5, 0, 1), RATE) is True
    assert voice_lock.add_command(clip(1.4, 1, 0), RATE) is False      # not locked: nothing to add to


def test_a_failed_embedding_rejects_a_name_and_passes_other_clips():
    voice_lock = voicelock.VoiceLock(lambda audio, rate: None)
    voice_lock.locked = True                            # locked, but every embedding fails
    assert voice_lock.accepts(clip(1.5, 1, 0), RATE) is False
    assert voice_lock.accepts(clip(0.6, 1, 0), RATE, names_friday=False) is True


def test_missing_model_gives_no_embedder_and_one_warning(tmp_path, caplog, monkeypatch):
    monkeypatch.setattr(voicelock, "_warned", set())
    with caplog.at_level(logging.WARNING, logger="friday"):
        embed = real_load_embedder(tmp_path / "missing.onnx")
    assert embed is None
    assert any("Voice lock off" in record.getMessage() for record in caplog.records)


def test_padded_short_command_is_not_counted_as_a_command():
    voice_lock = lock()
    voice_lock.start(padded(1.2, 1, 0), RATE)
    assert voice_lock.add_command(padded(0.4, 1, 0), RATE) is False     # 0.4 s of speech, the silence does not count
    assert voice_lock.add_command(padded(1.4, 1, 0), RATE) is True      # 1.4 s of speech, same voice


def test_padded_clip_is_judged_on_its_speech_not_its_silence():
    voice_lock = lock()
    voice_lock.start(padded(1.2, 1, 0), RATE)
    assert voice_lock.accepts(padded(1.2, 0, 1), RATE) is False         # another voice, padded with silence
    assert voice_lock.accepts(padded(1.2, 1, 0), RATE) is True          # the caller, padded with silence
    assert voice_lock.accepts(padded(0.4, 0, 1), RATE) is True          # 0.4 s of speech: not checked


def test_barge_capture_echo_at_the_start_is_skipped_before_the_voice_check():
    voice_lock = lock()
    voice_lock.start(padded(1.2, 1, 0), RATE)
    # a barge capture: 0.8 s of Friday's own echo (a voice that is not the caller), then the caller's speech
    echo_then_caller = barge_clip(echo=(0, 1), caller=(0, 1))
    assert voice_lock.accepts(echo_then_caller, RATE, skip_head=0.8) is False   # the caller is not the lock's voice
    assert voice_lock.accepts(barge_clip(echo=(0, 1), caller=(1, 0)), RATE, skip_head=0.8) is True
    assert voice_lock.accepts(barge_clip(echo=(0, 1), caller=(1, 0)), RATE) is False   # without the skip, the echo counts


def barge_clip(echo, caller):
    audio = np.zeros(int(2.3 * RATE), np.float32)
    start = int(0.8 * RATE)
    audio[:start] = 0.3
    audio[0], audio[1] = echo
    audio[start:] = 0.3
    audio[start], audio[start + 1] = caller
    return audio


def test_a_nan_embedding_is_treated_as_no_voice():
    voice_lock = voicelock.VoiceLock(lambda audio, rate: np.array([np.nan, 1.0]))
    voice_lock.locked = True
    assert voice_lock.accepts(clip(1.5, 1, 0), RATE) is False
    assert voice_lock.start(clip(1.2, 1, 0), RATE) is False


def test_a_bad_model_file_gives_no_embedder_and_does_not_raise(tmp_path, caplog, monkeypatch):
    import types
    monkeypatch.setattr(voicelock, "_warned", set())

    class BadConfig:
        def __init__(self, **kwargs):
            raise RuntimeError("partial file")

    fake = types.SimpleNamespace(SpeakerEmbeddingExtractorConfig=BadConfig)
    model = tmp_path / "partial.onnx"
    model.write_bytes(b"x")
    monkeypatch.setitem(sys.modules, "sherpa_onnx", fake)
    with caplog.at_level(logging.WARNING, logger="friday"):
        assert real_load_embedder(model) is None
    assert any("Voice lock off" in record.getMessage() for record in caplog.records)


def test_voice_lock_setting_is_on_by_default(monkeypatch):
    monkeypatch.setattr(settings, "_read_preferences", lambda: {})
    assert settings.voice_lock() is True
    monkeypatch.setattr(settings, "_read_preferences", lambda: {"voice_lock": False})
    assert settings.voice_lock() is False
