"""The English Whisper model gets the wake name as a hotword for wake checks only (v0.2.71)."""
from types import SimpleNamespace

import pytest

import settings
import talk
import usage_log

SAMPLE_RATE = talk.SAMPLE_RATE


class RecordingWhisper:
    """A fake Whisper model: records the keyword arguments of each transcribe call."""

    def __init__(self, text="hello there"):
        self.text = text
        self.calls = []

    def transcribe(self, audio, **kwargs):
        self.calls.append(kwargs)
        return [SimpleNamespace(text=self.text)], None


@pytest.fixture
def clip():
    return [0.1] * (SAMPLE_RATE * 2)


@pytest.fixture(autouse=True)
def quiet_usage_log(monkeypatch):
    monkeypatch.setattr(usage_log, "record", lambda *args, **kwargs: None)


def test_wake_check_passes_the_wake_name_as_a_hotword(clip):
    whisper = RecordingWhisper()
    assert talk.transcribe(whisper, clip, "wake") == "hello there"
    assert len(whisper.calls) == 1
    assert whisper.calls[0].get("hotwords") == "Friday"


def test_request_in_english_only_passes_no_hotwords(clip, monkeypatch):
    monkeypatch.setattr(settings, "listen_language", lambda: "en")
    whisper = RecordingWhisper()
    talk.transcribe(whisper, clip, "hear", english=True)
    assert len(whisper.calls) == 1
    assert "hotwords" not in whisper.calls[0]
