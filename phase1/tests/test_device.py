"""
Tests for the Whisper device choice (talk.load_whisper): the GPU when it really works, else the CPU.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_device.py
No model is downloaded and no GPU is used: talk.WhisperModel is replaced by a fake.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import talk   # noqa: E402


class FakeModel:
    def __init__(self, device, compute_type, fail_transcribe=False):
        self.device = device
        self.compute_type = compute_type
        self.fail_transcribe = fail_transcribe
        self.transcribe_calls = []

    def transcribe(self, audio, **kwargs):
        self.transcribe_calls.append((len(audio), kwargs))
        if self.fail_transcribe:
            raise RuntimeError("cuda kernel failed")
        return iter([]), None           # like faster-whisper: (segments, info)


@pytest.fixture
def fake_whisper(monkeypatch):
    """Records every construction attempt. Set the options on the returned dict before calling load_whisper."""
    options = {"cuda_ok": True, "cuda_transcribe_fails": False, "attempts": [], "models": []}

    def factory(name, device="cpu", compute_type="default", **kwargs):
        options["attempts"].append((device, compute_type))
        if device == "cuda" and not options["cuda_ok"]:
            raise RuntimeError("Library cublas64_12.dll is not found")
        model = FakeModel(device, compute_type,
                          fail_transcribe=(device == "cuda" and options["cuda_transcribe_fails"]))
        options["models"].append(model)
        return model

    monkeypatch.setattr(talk, "WhisperModel", factory)
    monkeypatch.delenv("FRIDAY_DEVICE", raising=False)
    return options


def test_gpu_is_used_when_it_works(fake_whisper):
    model, device = talk.load_whisper()

    assert device == "GPU"
    assert model.device == "cuda"
    assert fake_whisper["attempts"][0] == ("cuda", "int8_float16")
    gpu = fake_whisper["models"][0]
    assert gpu.transcribe_calls, "the GPU warm-up must really run the model, not only load it"
    assert gpu.transcribe_calls[0][1].get("vad_filter") is False


def test_cpu_when_the_gpu_model_will_not_load(fake_whisper):
    fake_whisper["cuda_ok"] = False

    model, device = talk.load_whisper()

    assert device == "CPU"
    assert model.device == "cpu"
    assert fake_whisper["attempts"][-1] == ("cpu", "int8")


def test_cpu_when_the_gpu_fails_on_its_first_run(fake_whisper):
    fake_whisper["cuda_transcribe_fails"] = True

    model, device = talk.load_whisper()

    assert device == "CPU"
    assert model.device == "cpu"
    assert ("cuda", "int8_float16") in fake_whisper["attempts"]


def test_friday_device_cpu_skips_the_gpu(fake_whisper, monkeypatch):
    monkeypatch.setenv("FRIDAY_DEVICE", "cpu")

    model, device = talk.load_whisper()

    assert device == "CPU"
    assert all(dev != "cuda" for dev, _ in fake_whisper["attempts"])
