# Voice Measurement (Stage 2) Implementation Plan

**Status:** Tasks 1 and 2 built (v0.2.82). Task 3 is partly done: one run scored the owner only; another person and the TV are not scored, and no thresholds are set (plan item V.2). Checked against the code on 31 December 2026. Ticked boxes mean the deliverable is in the merged code; on 31 December 2026 the new test file was run against the code from just before its feature, and failed there (whether it was seen to fail at the time is not recorded).

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Find out whether the owner's voice can be told apart from other people and the TV on this laptop, and
propose the two thresholds.

**Architecture:** One hand-run script, `phase1/spikes/voice_measure.py`, enrols the owner in memory from five
sentences, then scores labelled trials against that print and writes scores only. It reuses the installed speaker
model and changes nothing in Friday's running code.

**Tech Stack:** Python, numpy, sounddevice, sherpa-onnx (all already installed).

**Spec:** `docs/design/2026-12-30-owner-voice-design.md` (stage 2)

## Global Constraints

- No audio and no voice vector is written to disk. Scores only.
- Output goes to `phase1/data/voice_measure.csv` (git-ignored), appended across runs.
- The score is the cosine similarity between the trial clip and the average of the enrolment sentences.
- Under 1 second of speech (`voicelock.MIN_SECONDS`) a trial has no score and is **unsure**.
- Each enrolment sentence needs at least 2 seconds of speech, and is asked again if not.
- Pass: the owner is **owner** in at least 9 of 10 tries, and nobody else and no TV clip is **owner**.
- Nothing under `phase1/` outside `spikes/` and `tests/` changes.
- Tests: from `phase1`, `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`. No microphone, model or
  data folder in tests.

## Review Focus

- A silent or muted microphone: the trial is reported as "no speech heard" and repeated, not scored as another voice.
- Only the owner is available in a run: the summary says the result is incomplete and proposes no thresholds.
- The speaker model is missing: the script says so and stops before asking anyone to speak.
- Ctrl+C part way: the rows already scored stay in the file.
- A second run with a different speaker's enrolment (someone else reads the sentences): rows carry a run id, so runs
  are never mixed in one summary.

---

### Task 1: Scoring and thresholds

**Files:**
- Create: `phase1/spikes/voice_measure.py`
- Test: `phase1/tests/test_voice_measure.py`

**Interfaces:**
- Produces:
  - `template(vectors: list[np.ndarray]) -> np.ndarray` (unit average of unit vectors)
  - `score(print_: np.ndarray, vector: np.ndarray | None) -> float | None`
  - `Trial(run: str, group: str, language: str, place: str, seconds: float, score: float | None)`, a dataclass;
    `group` is `owner`, `other` or `tv`; `language` is `en` or `hi`; `place` is `quiet` or `noisy`
  - `thresholds(trials: list[Trial]) -> tuple[float, float] | None` (lower, upper)
  - `passed(trials: list[Trial]) -> bool`

- [x] **Step 1: Write the failing tests**

```python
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
```

`t(group, score)` builds a `Trial("r", group, "en", "quiet", 3.0, score)`.

- [x] **Step 2: Run** `.venv\Scripts\python.exe -m pytest tests\test_voice_measure.py -q -p no:cacheprovider`.
  Expected: FAIL, module not found.

- [x] **Step 3: Implement the functions.** `upper` = highest non-owner score + 0.02; `lower` = the smaller of
  `upper` and (lowest owner score - 0.02). Unscored trials are ignored by `thresholds` and count as not-owner tries
  in `passed`. `passed` also needs at least one `other` and one `tv` trial.

- [x] **Step 4: Run the tests.** Expected: PASS.

- [x] **Step 5: Commit** `feat: score voice trials and propose thresholds`

### Task 2: The guided run

**Files:**
- Modify: `phase1/spikes/voice_measure.py`
- Test: `phase1/tests/test_voice_measure.py`
- Modify: `CHANGELOG.md`, `phase1/turnlog.py` (next free version, with its three version tests)

**Interfaces:**
- Consumes: Task 1, `voicelock.load_embedder()`, `voicelock.speech_part(audio, rate)`, `voicelock.MIN_SECONDS`
- Produces:
  - `run(record, embed, say, ask, path) -> list[Trial]`, where `record(seconds: float) -> np.ndarray` at 16000 Hz,
    `say(text: str)` prints, `ask(text: str) -> str` reads a line, `path` is the CSV
  - `summary(trials: list[Trial]) -> str`
  - `main() -> int` (returns 1 with a plain message when the model cannot load)

The run: five enrolment sentences (mixed English and Hindi, 6 s each); then these blocks, each of 10 trials of 4 s,
each block skippable with `s`: owner × {en, hi} × {quiet, noisy}, other person, TV. Enter starts each recording.

- [x] **Step 1: Write the failing tests**, with a fake `record` returning queued arrays and a fake `embed` returning a
  vector by the array's first value:
  - `test_short_enrolment_sentence_is_asked_again`: a 1 s first clip, then five good ones: `record` is called 6 times
    for enrolment.
  - `test_silent_trial_is_repeated_not_scored`: an all-zero clip writes no row and the same trial is asked again.
  - `test_only_scores_are_written`: the CSV header is exactly `run,group,language,place,seconds,score`, and `tmp_path`
    holds only that file.
  - `test_rows_survive_an_interrupt`: `record` raises `KeyboardInterrupt` on the third trial; the file has two rows.
  - `test_skipped_blocks_make_the_summary_incomplete`: all but owner skipped: `summary` contains "incomplete" and no
    threshold.
  - `test_each_run_has_its_own_id`: two runs into one file give two different `run` values.
  - `test_missing_model_stops_before_recording`: `load_embedder` returns None: `main()` returns 1.

- [x] **Step 2: Run the tests.** Expected: FAIL, `run` not defined.
- [x] **Step 3: Implement `run`, `summary`, `main`.** Append each row as soon as it is scored. The summary shows, per
  block, the count, lowest, middle and highest score, then the thresholds and pass or fail, for this run only.
- [x] **Step 4: Run the whole suite.** Expected: all pass.
- [x] **Step 5: Commit** `feat: guided voice measurement spike`

### Task 3: Measure (by hand, with the owner)

- [ ] The owner stops Friday (`phase1\stop_friday.ps1`) so it does not answer the trial speech.
- [ ] From `phase1`: `.venv\Scripts\python.exe spikes\voice_measure.py`, with a second person and the TV available.
- [ ] Start Friday again.
- [ ] Put the proposed thresholds to the owner. On approval, write them into the design's stage 2 row. On a fail,
  stop: the design says to rethink before enrolment is built.
