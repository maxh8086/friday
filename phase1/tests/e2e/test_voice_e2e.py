"""
End-to-end voice: real Kokoro speaks three short English requests, real Whisper (talk.py path) hears them
back, and the word error rate must be 0.34 or less for each. When llama-server answers, one clip is also
heard by Gemma (hearing.py path).

Skipped unless FRIDAY_E2E=1. Speech models come from FRIDAY_MODELS (default phase1\\models).
Nothing is written to phase1\\data: every store points at a temporary folder.

Run:   set FRIDAY_E2E=1 && set FRIDAY_MODELS=C:\\path\\to\\models && .venv\\Scripts\\python.exe -m pytest tests\\e2e -q
"""

import os
import sys
import tempfile
from pathlib import Path

import pytest

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent.parent))
sys.path.insert(0, str(HERE))

import isolation  # noqa: E402
import scoring    # noqa: E402

pytestmark = pytest.mark.skipif(os.environ.get("FRIDAY_E2E") != "1", reason="set FRIDAY_E2E=1 to run the voice e2e tests")

import local_chat  # noqa: E402

# tests/conftest.py replaces local_chat.request with a fake Ollama for every test. The e2e module needs the
# real llama-server, so it keeps the original, captured here before any fixture runs.
_REAL_REQUEST = local_chat.request


@pytest.fixture(autouse=True)
def real_llama_server(monkeypatch):
    monkeypatch.setattr(local_chat, "request", _REAL_REQUEST)
    yield


MAX_WER = 0.34
REQUESTS = [
    "what time is it",
    "remind me to call mom",
    "what is the weather today",
]
DEFAULT_MODELS = HERE.parents[1] / "models"


@pytest.fixture(scope="module")
def speech():
    """Kokoro (speaks) and Whisper (hears), both the product's own loaders. Models come from FRIDAY_MODELS."""
    models = Path(os.environ.get("FRIDAY_MODELS") or DEFAULT_MODELS)
    if not (models / "kokoro-v1.0.onnx").exists():
        pytest.fail(f"Kokoro model not found in {models}; set FRIDAY_MODELS to the models folder")
    import talk
    from kokoro_onnx import Kokoro

    isolation.isolate(Path(tempfile.mkdtemp(prefix="friday-e2e-")))
    kokoro = Kokoro(str(models / "kokoro-v1.0.onnx"), str(models / "voices-v1.0.bin"))
    whisper, device = talk.load_whisper()
    return {"talk": talk, "kokoro": kokoro, "whisper": whisper, "device": device}


def _speak(speech, text):
    """Kokoro's audio for the text, at 16 kHz as the microphone would hear it."""
    samples, rate = speech["talk"].synthesize_local(speech["kokoro"], text)
    return scoring.to_16k(samples, rate)


@pytest.mark.parametrize("request_text", REQUESTS)
def test_whisper_hears_spoken_request(speech, request_text):
    audio = _speak(speech, request_text)
    assert len(audio) >= 16000 * 0.5, "synthesized clip is too short to be heard"
    heard = speech["talk"].transcribe(speech["whisper"], audio, english=True)
    wer = scoring.word_error_rate(request_text, heard)
    print(f"\n[whisper {speech['device']}] said={request_text!r} heard={heard!r} wer={wer:.3f}")
    assert wer <= MAX_WER, f"heard {heard!r} for {request_text!r}: WER {wer:.3f} > {MAX_WER}"


def _gemma_ready():
    import local_chat
    import settings

    status = local_chat.status()
    if not status.get("running"):
        return False, "llama-server is not running"
    if settings.local_model() not in (status.get("models") or []):
        return False, f"{settings.local_model()} is not listed by llama-server"
    return True, ""


def test_gemma_hears_one_spoken_request(speech):
    ready, why = _gemma_ready()
    if not ready:
        pytest.skip(why)
    import hearing

    audio = _speak(speech, REQUESTS[0])
    heard = hearing.transcribe(audio)
    assert heard is not None, "Gemma did not hear the clip (see the log for the reason)"
    wer = scoring.word_error_rate(REQUESTS[0], heard)
    print(f"\n[gemma] said={REQUESTS[0]!r} heard={heard!r} wer={wer:.3f}")
    assert wer <= MAX_WER, f"Gemma heard {heard!r}: WER {wer:.3f} > {MAX_WER}"
