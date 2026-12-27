"""
Tests for the wake word (wake.py): Jarvis stays idle until it hears the single word "Jarvis".

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_wake.py
No microphone is needed: these tests only check the text and audio helpers.
"""

import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import wake   # noqa: E402


# ---------------------------------------------------------------------------
# Text: does a Whisper transcript contain the word "Jarvis"?
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("Jarvis", True),
    ("jarvis.", True),
    ("Hey Jarvis", True),
    ("Jarvis, what time is it", True),
    ("what time is it", False),
    ("Jarvisy", False),
    ("Javis", False),
    ("", False),
    ("jarvis's status", True),
])
def test_heard_wake_word(text, expected):
    assert wake.heard_wake_word(text) is expected


# ---------------------------------------------------------------------------
# Audio: is a clip loud enough to be worth a Whisper call?
# ---------------------------------------------------------------------------
def test_silence_is_not_speech():
    assert wake.has_speech(np.zeros(16000, np.float32)) is False


def test_empty_clip_is_not_speech():
    assert wake.has_speech(np.zeros(0, np.float32)) is False


def test_tone_is_speech():
    t = np.arange(16000) / 16000
    audio = (0.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    assert wake.has_speech(audio) is True


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
def test_overlap_is_shorter_than_clip():
    assert wake.OVERLAP_SECONDS < wake.CLIP_SECONDS


def test_wake_word_is_enabled_by_default():
    assert wake.ENABLED is True
