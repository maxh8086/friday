"""
Tests for phase1/speakers.py (the owner's voice print, scores and thresholds). No microphone, speaker model,
Windows Hello or data folder is used: the print and score log go to a temporary folder, and DPAPI is replaced by a
reversible fake.
"""

import numpy as np
import pytest

import google_auth
import speakers


def _fake_protect(data):
    return bytes(b ^ 0x5A for b in data)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(speakers, "FILE", tmp_path / "voice_owner.bin")
    monkeypatch.setattr(speakers, "SCORES", tmp_path / "voice_scores.csv")
    monkeypatch.setattr(google_auth, "protect", _fake_protect)
    monkeypatch.setattr(google_auth, "unprotect", _fake_protect)
    monkeypatch.setattr(speakers, "LOWER", None)
    monkeypatch.setattr(speakers, "UPPER", None)
    yield tmp_path


def test_saved_print_is_protected_and_loads_back(store):
    speakers.save([np.array([2.0, 0.0]), np.array([0.0, 3.0])], "m.onnx")
    assert speakers.enrolled() and b"m.onnx" not in speakers.FILE.read_bytes()
    assert speakers.load("m.onnx") == pytest.approx(np.array([1.0, 1.0]) / np.sqrt(2))


def test_another_models_print_is_not_used(store):
    speakers.save([np.array([1.0, 0.0])], "old.onnx")
    assert speakers.load("new.onnx") is None and speakers.enrolled()


def test_verdict_without_thresholds_is_unsure(store):
    assert speakers.verdict(0.99) == "unsure"


def test_scores_file_has_no_vectors(store):
    speakers.log("owner", 0.71)
    assert speakers.SCORES.read_text().splitlines()[0] == "time,kind,score"
    assert speakers.SCORES.read_text().splitlines()[1].endswith(",owner,0.7100")


def test_thresholds_sit_above_every_non_owner(store):
    assert speakers.thresholds([0.70, 0.60], [0.30, 0.20]) == pytest.approx((0.32, 0.32))


def test_overlap_gives_an_unsure_band(store):
    assert speakers.thresholds([0.70, 0.40], [0.50]) == pytest.approx((0.38, 0.52))


def test_no_thresholds_without_both_sides(store):
    assert speakers.thresholds([0.7], []) is None


def test_verdict_uses_the_thresholds_when_set(store, monkeypatch):
    monkeypatch.setattr(speakers, "LOWER", 0.3)
    monkeypatch.setattr(speakers, "UPPER", 0.5)
    assert speakers.verdict(0.6) == "owner"
    assert speakers.verdict(0.2) == "other"
    assert speakers.verdict(0.4) == "unsure"
    assert speakers.verdict(None) == "unsure"


def test_corrupt_print_loads_as_none_and_stays_enrolled(store):
    speakers.FILE.parent.mkdir(parents=True, exist_ok=True)
    for blob in (b"not json at all", b"\xff\xfe\x00", b'{"model": "m.onnx"}', b'{"model": "m.onnx", "print": "x"}'):
        speakers.FILE.write_bytes(_fake_protect(blob))
        assert speakers.load("m.onnx") is None, blob
        assert speakers.enrolled()
    speakers.FILE.write_bytes(b"\x00\x01 not protected at all")
    assert speakers.load("m.onnx") is None and speakers.enrolled()


def test_unreadable_print_loads_as_none(store, monkeypatch):
    speakers.save([np.array([1.0, 0.0])], "m.onnx")

    def refuse(blob):
        raise google_auth.GoogleError("cannot read")

    monkeypatch.setattr(google_auth, "unprotect", refuse)
    assert speakers.load("m.onnx") is None and speakers.enrolled()


def test_failed_save_keeps_the_old_print(store, monkeypatch):
    speakers.save([np.array([1.0, 0.0])], "m.onnx")

    def broken(data):
        raise RuntimeError("protect failed")

    monkeypatch.setattr(google_auth, "protect", broken)
    with pytest.raises(RuntimeError):
        speakers.save([np.array([0.0, 1.0])], "m.onnx")
    monkeypatch.setattr(google_auth, "protect", _fake_protect)
    assert speakers.load("m.onnx") == pytest.approx(np.array([1.0, 0.0]))
    assert not (store / "voice_owner.bin.tmp").exists()


def test_the_command_language_picks_the_prompts():
    assert speakers.phrase_language("मेरी आवाज़ याद रखो") == "hi"
    assert speakers.phrase_language("enrol my voice") == "en"
    assert speakers.prompt("repeat", "hi") == "मेरे बाद दोहराइए:"
    assert speakers.prompt("repeat", "en") == "Repeat after me:"
    assert all(lang in ("en", "hi") for _, lang in speakers.SENTENCES)
