"""
Tests for the wake word (wake.py): the assistant stays idle until it hears its active name.
The name is always Friday.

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
# Name: Friday only
# ---------------------------------------------------------------------------
def test_name_is_friday():
    assert wake.WAKE_NAME == "Friday"
    assert wake.name() == "Friday"


def test_a_saved_wake_name_preference_is_ignored(monkeypatch):
    import settings
    monkeypatch.setattr(settings, "_read_preferences", lambda: {"wake_name": "Casper"})
    assert settings.wake_name() == "Friday"


# ---------------------------------------------------------------------------
# Text: does a Whisper transcript contain the active name as a whole word?
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("Friday", True),
    ("friday.", True),
    ("FRIDAY", True),
    ("Hey Friday", True),
    ("Friday, what time is it", True),
    ("Fridays are busy", False),
    ("what time is it", False),
    ("Atlas", False),
    ("", False),
])
def test_heard_wake_word_matches_the_active_name(text, expected):
    assert wake.heard_wake_word(text) is expected


@pytest.mark.parametrize("text", ["Hey Atlas", "Javis", "Phoenix"])
def test_other_words_do_not_wake_friday(text):
    assert wake.heard_wake_word(text) is False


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
# ---------------------------------------------------------------------------
# The wake name as an address: stripped from voice input, kept when it is a word in a sentence
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, expected", [
    ("Friday, what time is it", "what time is it"),
    ("Hey Friday.", ""),
    ("Friday.", ""),
    ("Hi Friday what is the time", "what is the time"),
    ("what happened on Friday", "what happened on Friday"),
    ("Friday is busy, plan it", "Friday is busy, plan it"),
    ("Fridays are busy", "Fridays are busy"),
])
def test_strip_name_removes_only_an_address(text, expected):
    assert wake.strip_name(text) == expected


def test_cut_carry_is_shorter_than_the_longest_utterance():
    assert wake.CARRY_SECONDS < wake.MAX_UTTERANCE_SECONDS


def test_wake_word_is_enabled_by_default():
    assert wake.ENABLED is True


# ---------------------------------------------------------------------------
# Continuous listening: UtteranceDetector turns a stream of 100 ms blocks into utterances
# ---------------------------------------------------------------------------
RATE = 16000
BLOCK = np.zeros(1600, np.float32)          # 0.1 s at 16 kHz


def tone_block(amplitude=0.2):
    t = np.arange(1600) / RATE
    return (amplitude * np.sin(2 * np.pi * 440 * t)).astype(np.float32)


def quiet_block():
    return BLOCK.copy()


def feed_all(detector, blocks):
    """Feed blocks, return the utterances that finished, in order."""
    done = []
    for block in blocks:
        utterance = detector.feed(block)
        if utterance is not None:
            done.append(utterance)
    return done


def test_silence_returns_nothing():
    detector = wake.UtteranceDetector(RATE)
    assert feed_all(detector, [quiet_block() for _ in range(50)]) == []


def test_a_spoken_name_across_an_old_clip_boundary_is_returned_whole():
    detector = wake.UtteranceDetector(RATE)
    blocks = ([quiet_block() for _ in range(10)]        # 1 s of quiet
              + [tone_block() for _ in range(6)]        # 0.6 s of speech, straddling where a 2 s clip used to end
              + [quiet_block() for _ in range(4)])      # 0.4 s quiet ends the utterance
    done = feed_all(detector, blocks)
    assert len(done) == 1
    # 0.3 s pre-roll + 0.6 s speech + 0.4 s quiet
    assert 1.2 * RATE <= len(done[0]) <= 1.5 * RATE


def test_long_talk_is_cut_at_the_limit_and_the_next_one_keeps_the_carry():
    detector = wake.UtteranceDetector(RATE)
    blocks = [tone_block() for _ in range(40)]           # 4 s of talk, cut at 3 s
    blocks += [quiet_block() for _ in range(4)]          # quiet ends the second one
    done = feed_all(detector, blocks)
    assert len(done) == 2
    assert len(done[0]) == int(wake.MAX_UTTERANCE_SECONDS * RATE)
    # the carry (0.5 s of the cut) + the last 1.0 s of talk + 0.4 s quiet
    assert 1.7 * RATE <= len(done[1]) <= 2.1 * RATE


def test_a_click_is_dropped():
    detector = wake.UtteranceDetector(RATE)
    blocks = [tone_block()] + [quiet_block() for _ in range(4)]   # 0.1 s of sound
    assert feed_all(detector, blocks) == []


# ---------------------------------------------------------------------------
# listen_for_utterance: its own input stream, returns None when stopped
# ---------------------------------------------------------------------------
class FakeInput:
    """Replaces sounddevice: one InputStream that serves the given blocks, then silence."""

    opened = 0
    blocks = []

    class InputStream:
        """Callback style, as wake.MicStream opens it: start() delivers the given blocks, then silence on stop()."""
        def __init__(self, *args, **kwargs):
            FakeInput.opened += 1
            self.callback = kwargs["callback"]
            self.pending = list(FakeInput.blocks)

        def start(self):
            for block in self.pending:
                self.callback(block.reshape(-1, 1), len(block), None, None)
            self.pending = []

        def stop(self):
            pass

        def close(self):
            pass

    @staticmethod
    def rec(*args, **kwargs):
        raise AssertionError("listen_for_utterance must not call sd.rec")

    @staticmethod
    def play(*args, **kwargs):
        raise AssertionError("listen_for_utterance must not call sd.play")


@pytest.fixture
def fake_input(monkeypatch):
    FakeInput.opened = 0
    FakeInput.blocks = []
    monkeypatch.setattr(wake, "sd", FakeInput)
    return FakeInput


def test_listen_for_utterance_uses_one_own_stream_and_returns_the_utterance(fake_input):
    fake_input.blocks = [tone_block() for _ in range(5)] + [quiet_block() for _ in range(5)]
    detector = wake.UtteranceDetector(RATE)
    utterance = wake.listen_for_utterance(RATE, lambda: False, detector)
    assert utterance is not None and len(utterance) > 0
    assert fake_input.opened == 1


def test_listen_for_utterance_returns_none_when_stopped(fake_input):
    calls = []

    def stop():
        calls.append(1)
        return len(calls) > 3                 # Talk was pressed after a few blocks

    detector = wake.UtteranceDetector(RATE)
    assert wake.listen_for_utterance(RATE, stop, detector) is None
    assert fake_input.opened == 1
