"""
Tests for Hindi (Devanagari) speech in talk.synthesize_local, hindi.phonemes and normalizer.split_sentences.

Devanagari text becomes phonemes exactly as misaki's EspeakG2P("hi") makes them (hindi.py), and the phonemes
are passed to Kokoro with is_phonemes=True. English takes the same path as before.
The espeak backend is a fake: nothing is phonemized and no model is loaded.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hindi_speech.py
"""

import re
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import hindi        # noqa: E402
import normalizer   # noqa: E402
import settings     # noqa: E402
import talk         # noqa: E402


class FakeBackend:
    """Stands in for phonemizer's espeak backend: records the calls and returns canned phonemes."""

    def __init__(self, canned="nˈamastˈeː a^ɪ-t^ʃ", echo=False):
        self.canned = canned
        self.echo = echo
        self.calls = []

    def phonemize(self, texts):
        self.calls.append(list(texts))
        if self.echo:
            return [texts[0]]
        return [self.canned] if self.canned is not None else []


class FakeKokoro:
    """Records create calls and returns a short silent clip."""

    def __init__(self):
        self.calls = []

    def create(self, text, voice, speed=1.0, lang="en-us", is_phonemes=False, **options):
        self.calls.append({"text": text, "voice": voice, "speed": speed, "lang": lang, "is_phonemes": is_phonemes})
        return np.zeros(240, dtype=np.float32), 24000


@pytest.fixture
def backend(monkeypatch):
    fake = FakeBackend()
    monkeypatch.setattr(hindi, "_espeak_backend", lambda: fake)
    return fake


@pytest.fixture
def kokoro(monkeypatch):
    monkeypatch.setattr(settings, "local_voice", lambda: "bm_george")
    monkeypatch.setattr(settings, "speech_speed", lambda: 1.0)
    monkeypatch.setattr(settings, "voice_effect", lambda: "off")
    return FakeKokoro()


# ---------------------------------------------------------------------------
# 1. Devanagari becomes phonemes, which Kokoro speaks
# ---------------------------------------------------------------------------
def test_devanagari_is_phonemized_and_spoken_as_phonemes(kokoro, backend):
    text = "नमस्ते दुनिया"
    talk.synthesize_local(kokoro, text)

    assert backend.calls == [[normalizer.speakable(text)]]
    assert len(kokoro.calls) == 1
    call = kokoro.calls[0]
    assert call["is_phonemes"] is True
    assert call["text"] == "nˈamastˈeː Iʧ"
    assert call["voice"] == "bm_george"
    assert call["lang"] == "en-gb"
    assert call["speed"] == pytest.approx(talk.SPEED * 1.0)


def test_mixed_hindi_and_english_is_phonemized_as_hindi(kokoro, backend):
    talk.synthesize_local(kokoro, "मेरा नाम Friday है")

    assert len(backend.calls) == 1
    assert kokoro.calls[0]["is_phonemes"] is True
    assert not re.search(r"\([a-z-]+\)", kokoro.calls[0]["text"])



# ---------------------------------------------------------------------------
# 2. English takes the same path as before
# ---------------------------------------------------------------------------
def test_english_is_not_phonemized_and_is_spoken_as_text(kokoro, backend):
    text = "Good morning, the weather is fine."
    talk.synthesize_local(kokoro, text)

    assert backend.calls == []
    assert len(kokoro.calls) == 1
    call = kokoro.calls[0]
    assert call["text"] == normalizer.speakable(text)
    assert call["is_phonemes"] is False
    assert call["lang"] == talk.voice_lang("bm_george")


# ---------------------------------------------------------------------------
# 3. hindi.phonemes follows misaki's EspeakG2P("hi") (version None)
# ---------------------------------------------------------------------------
def test_tie_marks_are_mapped_then_removed(backend):
    backend.canned = "d^ʒ ə^ʊ s^s ɔ^ɪ e^ɪ o^ʊ a^ʊ"

    assert hindi.phonemes("नमस्ते", backend=backend) == "ʤ Q S Y A O W"


def test_affricates_and_hyphens(backend):
    backend.canned = "t^ʃ-d^z t^s"

    assert hindi.phonemes("नमस्ते", backend=backend) == "ʧʣ ʦ"


def test_parentheses_are_protected_then_restored(backend):
    backend.echo = True

    result = hindi.phonemes("(हाँ) ठीक", backend=backend)

    assert backend.calls == [["«हाँ» ठीक"]]
    assert result == "(हाँ) ठीक"


def test_empty_backend_output_gives_empty_phonemes(backend):
    backend.canned = None

    assert hindi.phonemes("नमस्ते", backend=backend) == ""


def test_leading_and_trailing_space_is_stripped(backend):
    backend.canned = "  nˈamaste  "

    assert hindi.phonemes("नमस्ते", backend=backend) == "nˈamaste"


def test_misaki_credit_is_in_the_module():
    source = Path(hindi.__file__).read_text(encoding="utf-8")
    assert "misaki" in source and "Apache-2.0" in source


# ---------------------------------------------------------------------------
# 4. The splitter ends a sentence after the Hindi full stop and double danda
# ---------------------------------------------------------------------------
def test_split_sentences_splits_on_hindi_full_stop():
    text = "नमस्ते। आप कैसे हैं। मैं ठीक हूँ"
    assert normalizer.split_sentences(text) == ["नमस्ते।", "आप कैसे हैं।", "मैं ठीक हूँ"]


def test_split_sentences_splits_on_double_danda():
    text = "यह पहला वाक्य है॥ यह दूसरा है"
    assert normalizer.split_sentences(text) == ["यह पहला वाक्य है॥", "यह दूसरा है"]


def test_split_sentences_still_splits_english_as_before():
    assert normalizer.split_sentences("One. Two! Three?") == ["One.", "Two!", "Three?"]
