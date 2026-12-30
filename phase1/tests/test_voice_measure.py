"""
Tests for the voice measurement spike (phase1/spikes/voice_measure.py). No microphone, speaker model or data
folder is used: the recorder and the embedder are fakes, and the CSV goes to a temporary folder.
"""

import csv
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "spikes"))
import voice_measure  # noqa: E402
import voicelock      # noqa: E402

RATE = 16000
HEADER = "run,group,language,place,seconds,score"


def t(group, score):
    return voice_measure.Trial("r", group, "en", "quiet", 3.0, score)


def clip(value, seconds):
    return np.full(int(seconds * RATE), value, dtype=np.float32)


def fake_embed(audio, rate):
    """A vector that depends on the clip's first sample, so each clip has its own voice."""
    return np.array([float(audio[0]), 1.0], dtype=np.float64)


class FakeRecorder:
    """Returns good 6 s clips for enrolment and good 4 s clips for trials, unless `queue` says otherwise.
    Raises KeyboardInterrupt on call number `interrupt_on` (1-based) when given."""

    def __init__(self, queue=(), interrupt_on=None):
        self.queue = list(queue)
        self.interrupt_on = interrupt_on
        self.seconds_seen = []

    def __call__(self, seconds):
        self.seconds_seen.append(seconds)
        if self.interrupt_on == len(self.seconds_seen):
            raise KeyboardInterrupt
        if self.queue:
            return self.queue.pop(0)
        return clip(0.5, seconds)


def skip_others(text):
    """Answers 's' to every block that is not the owner's, so only owner blocks are run."""
    return "s" if text.startswith(("other", "tv")) else ""


def quiet(text):
    return ""


# ---------- Task 1: scoring and thresholds ----------

def test_score_is_cosine_against_the_average():
    print_ = voice_measure.template([np.array([2.0, 0.0]), np.array([0.0, 3.0])])
    assert voice_measure.score(print_, np.array([1.0, 1.0])) == pytest.approx(1.0)
    assert voice_measure.score(print_, None) is None


def test_thresholds_sit_above_every_non_owner():
    trials = [t("owner", 0.70), t("owner", 0.60), t("other", 0.30), t("tv", 0.20)]
    assert voice_measure.thresholds(trials) == pytest.approx((0.32, 0.32))


def test_overlap_gives_an_unsure_band():
    trials = [t("owner", 0.70), t("owner", 0.40), t("other", 0.50)]
    assert voice_measure.thresholds(trials) == pytest.approx((0.38, 0.52))


def test_no_thresholds_without_both_sides():
    assert voice_measure.thresholds([t("owner", 0.7)]) is None


def test_pass_needs_nine_in_ten_owner_tries():
    others = [t("other", 0.30), t("tv", 0.20)]
    assert voice_measure.passed([t("owner", 0.7)] * 9 + [t("owner", None)] + others)
    assert not voice_measure.passed([t("owner", 0.7)] * 8 + [t("owner", None)] * 2 + others)


def test_pass_needs_other_people_and_the_tv():
    assert not voice_measure.passed([t("owner", 0.7)] * 10 + [t("other", 0.3)])


# ---------- Task 2: the guided run ----------

def test_short_enrolment_sentence_is_asked_again(tmp_path):
    recorder = FakeRecorder(queue=[clip(0.5, 1.0)])   # first sentence has only 1 s of speech
    voice_measure.run(recorder, fake_embed, lambda text: None, quiet, tmp_path / "m.csv")
    assert recorder.seconds_seen[:6] == [6.0] * 6


def test_silent_trial_is_repeated_not_scored(tmp_path):
    silent = np.zeros(4 * RATE, dtype=np.float32)
    recorder = FakeRecorder(queue=[clip(0.5, 6.0)] * 5 + [silent])   # enrolment, then one silent trial
    path = tmp_path / "m.csv"
    voice_measure.run(recorder, fake_embed, lambda text: None, skip_others, path)
    # 5 enrolment + 4 owner blocks of 10 trials + 1 repeat of the silent trial
    assert len(recorder.seconds_seen) == 5 + 40 + 1
    with open(path, newline="", encoding="utf-8") as handle:
        assert len(list(csv.DictReader(handle))) == 40


def test_only_scores_are_written(tmp_path):
    path = tmp_path / "m.csv"
    voice_measure.run(FakeRecorder(), fake_embed, lambda text: None, skip_others, path)
    with open(path, encoding="utf-8") as handle:
        assert handle.readline().strip() == HEADER
    assert list(tmp_path.iterdir()) == [path]


def test_rows_survive_an_interrupt(tmp_path):
    path = tmp_path / "m.csv"
    recorder = FakeRecorder(interrupt_on=5 + 3)       # enrolment, then the third trial is interrupted
    with pytest.raises(KeyboardInterrupt):
        voice_measure.run(recorder, fake_embed, lambda text: None, skip_others, path)
    with open(path, newline="", encoding="utf-8") as handle:
        assert len(list(csv.DictReader(handle))) == 2


def test_skipped_blocks_make_the_summary_incomplete(tmp_path):
    trials = voice_measure.run(FakeRecorder(), fake_embed, lambda text: None, skip_others,
                               tmp_path / "m.csv")
    text = voice_measure.summary(trials)
    assert "incomplete" in text
    assert "Proposed thresholds" not in text


def test_each_run_has_its_own_id(tmp_path):
    path = tmp_path / "m.csv"
    first = voice_measure.run(FakeRecorder(), fake_embed, lambda text: None, skip_others, path)
    second = voice_measure.run(FakeRecorder(), fake_embed, lambda text: None, skip_others, path)
    assert first[0].run != second[0].run
    with open(path, newline="", encoding="utf-8") as handle:
        assert len({row["run"] for row in csv.DictReader(handle)}) == 2


def test_missing_model_stops_before_recording(monkeypatch):
    def no_recording(seconds):
        raise AssertionError("the microphone must not be opened")

    monkeypatch.setattr(voicelock, "load_embedder", lambda *args, **kwargs: None)
    monkeypatch.setattr(voice_measure, "record_seconds", no_recording)
    monkeypatch.setattr("builtins.input", lambda *args: pytest.fail("no prompt before the model loads"))
    assert voice_measure.main() == 1


def test_the_run_says_what_to_do_and_when_it_is_recording(tmp_path):
    said = []
    voice_measure.run(FakeRecorder(), fake_embed, said.append, quiet, tmp_path / "m.csv")
    text = "\n".join(said)
    for wanted in ("turn a TV or fan on", "Another person speaks", "Stay silent and let the TV speak",
                   "Speak in Hindi", "Recording"):
        assert wanted in text, wanted
