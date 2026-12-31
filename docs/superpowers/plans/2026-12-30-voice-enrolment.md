# Voice-guided Enrolment and Voice Testing (Stage 3a) Implementation Plan

**Status:** built in v0.2.95. Checked against the code on 31 December 2026. Ticked boxes mean the deliverable is in the merged code; on 31 December 2026 the new test file was run against the code from just before its feature, and failed there (whether it was seen to fail at the time is not recorded). The boxes left open need the owner (plan item V.2): the owner enrolled on 31 December 2026; the voice tests and the thresholds are still to do.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner saves their voice by talking to Friday, and collects the scores needed to set the thresholds.
Nothing is refused yet.

**Architecture:** A new `phase1/speakers.py` holds the voice print, the scoring and the score log. `server.py` gains
one "voice session": while it is open, each listen round's clip goes to the session instead of `handle()`.

**Tech Stack:** Python, numpy, the installed sherpa-onnx speaker model, Windows DPAPI, Windows Hello.

**Spec:** `docs/design/2026-12-30-owner-voice-design.md` (Enrolment, Storage, stage 3a)

**Out of scope:** refusing anyone (stage 3b), guests, the first-meeting questions.

## Global Constraints

- No audio is written to disk. The only voice vectors on disk are in `phase1/data/voice_owner.bin`, protected with
  `google_auth.protect`.
- Vectors never go to a model or a log. `phase1/data/voice_scores.csv` holds `time,kind,score` only; `kind` is
  `request`, `owner` or `other`.
- Enrolling, deleting and testing the owner's voice call `winhello.verify()` directly, never `private_items.GATE`.
- Five sentences; each needs at least 2 seconds of speech (`voicelock.speech_part`) and is asked again if not.
- The score is the cosine similarity between a clip and the average of the enrolment sentences. Under 1 second of
  speech there is no score.
- Friday speaks as a woman in Hindi ("sakti hoon"), and listens only after she has finished speaking.
- The voice lock's behaviour does not change.
- Tests use a fake embedder, a fake Hello check and `tmp_path`; from `phase1`:
  `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`.

## Review Focus

- Friday hearing her own prompt as the answer: a clip that is mostly her sentence is asked again, not saved.
- A request from someone else arriving mid-enrolment: it is treated as a sentence answer, never run as a request, and
  the owner can end the session by saying "stop" or "cancel".
- The computer sleeping or the HUD closing mid-session: the session ends and nothing partial is saved.
- A second "enrol my voice" while enrolled: Hello first; a cancelled or short second run leaves the old print intact.
- The speaker model missing: Friday says she cannot learn voices here, before asking for Hello.

---

### Task 1: The voice print, scores and thresholds

**Files:** Create `phase1/speakers.py`; Test `phase1/tests/test_speakers.py`; Modify
`phase1/spikes/voice_measure.py` (import the three functions below in place of its own).

**Interfaces — Produces:**
- `template(vectors: list[np.ndarray]) -> np.ndarray`, `score(print_, vector) -> float | None`,
  `thresholds(owner: list[float], other: list[float]) -> tuple[float, float] | None`
- `FILE: Path`, `SCORES: Path`, `LOWER: float | None = None`, `UPPER: float | None = None`
- `save(vectors, model: str)`, `load(model: str) -> np.ndarray | None`, `delete()`, `enrolled() -> bool`
- `clip_score(embed, audio, rate) -> float | None`, `verdict(value: float | None) -> str` (`owner`, `other`,
  `unsure`; `unsure` whenever a threshold is `None`)
- `log(kind: str, value: float | None)`, `report() -> str`; `python speakers.py` prints `report()`

- [x] **Step 1: Write the failing tests**

```python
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
```

`store` points `FILE` and `SCORES` at `tmp_path` and replaces `google_auth.protect`/`unprotect` with a reversible
fake.

- [x] **Step 2: Run them**; expected: module not found. **Step 3: Implement.** **Step 4: Run**; expected: pass.
- [x] **Step 5: Commit** `feat: owner voice print and score log`

### Task 2: Enrolment by voice

**Files:** Modify `phase1/speakers.py` (phrases and sentences), `phase1/server.py`; Test
`phase1/tests/test_enrol_server.py`.

**Interfaces — Consumes:** Task 1. **Produces:**
- `speakers.phrase(text) -> "enrol" | "test_owner" | "test_other" | None`, whole sentence only
- `speakers.SENTENCES: list[str]` (five, English and Hindi, Hindi in Devanagari)
- `Friday.voice_session: dict | None`; `Friday.start_voice_session(kind: str)`;
  `Friday._voice_session_heard(text: str, audio: np.ndarray)`

Phrases, after `wake.strip_name`: enrol = "enrol my voice", "enroll my voice", "remember my voice",
"meri awaaz yaad rakho", "मेरी आवाज़ याद रखो"; test_owner = "test my voice", "meri awaaz test karo",
"मेरी आवाज़ test करो"; test_other = "test this voice", "yeh awaaz test karo", "यह आवाज़ test करो".

Flow: check the model, then `winhello.verify`, then speak a sentence, `_start_listening_soon()`, and in
`stop_listening`, right after transcription and before the follow-up branch, hand `text, audio` to the open session.
"stop", "cancel", "band karo", or two silent rounds end it with nothing saved. Save only after the fifth sentence.
The session's turns are not stored in the conversation or the request log.

- [x] **Step 1: Write the failing tests** (in the style of `test_listening.env`):
  `test_the_phrase_starts_enrolment_only_after_hello`, `test_a_cancelled_hello_saves_nothing`,
  `test_five_good_sentences_save_one_print`, `test_a_short_sentence_is_asked_again`,
  `test_stop_ends_the_session_and_keeps_the_old_print`, `test_a_session_answer_never_reaches_a_model_or_the_log`,
  `test_her_own_sentence_heard_back_is_asked_again`, `test_no_model_says_so_without_asking_hello`.
- [x] **Step 2: Run**; expected: fail. **Step 3: Implement.** **Step 4: Run**; expected: pass.
- [x] **Step 5: Commit** `feat: enrol the owner's voice by talking`

### Task 3: Testing voices and logging requests

**Files:** Modify `phase1/server.py`, `phase1/speakers.py`; Test `phase1/tests/test_enrol_server.py`,
`phase1/tests/test_speakers.py`.

**Interfaces — Consumes:** Task 2.

"test my voice" (after Hello) and "test this voice" (no Hello) each take five clips, any words, log `owner` or
`other`, and say each time only that it was noted. Both need an enrolled print. Every other spoken listen round of an
enrolled owner logs `request`; a round started by the Talk button does not. Talk-over clips are not logged.

`report()` gives, per kind, the count, lowest, middle and highest score, and the proposed thresholds once there are at
least 20 `owner` and 20 `other` scores, else how many more are needed.

- [x] **Step 1: Write the failing tests:** `test_testing_another_voice_logs_other_and_needs_no_hello`,
  `test_testing_my_voice_needs_hello`, `test_a_spoken_request_logs_its_score_and_still_runs`,
  `test_a_talk_button_round_logs_nothing`, `test_report_says_how_many_more_scores_are_needed`.
- [x] **Steps 2 to 4** as above. **Step 5: Commit** `feat: collect voice test scores`

### Task 4: The offer, the Settings buttons and the release

**Files:** Modify `phase1/server.py`, `phase1/hud/index.html`, `phase1/voicelock.py` (docstring and "Voice lock off"
log lines), `phase1/README.md`, `CHANGELOG.md`, `phase1/turnlog.py` and its three version tests.

- After the first spoken request since Friday started, when nobody is enrolled and the model loads, Friday asks once:
  "I don't know your voice yet. Shall I learn it?" (Hindi for a Hindi request), an open yes-or-no question of kind
  `enrol_offer`. Yes starts enrolment, Hello included. No, or no answer: not asked again until the next start.
- Settings gets **Enrol my voice** and **Delete my voice** (HUD messages `voice_enrol`, `voice_delete`). Delete needs
  Hello.

- [x] **Step 1: Write the failing tests:** `test_the_offer_is_made_once`, `test_no_offer_when_enrolled`,
  `test_delete_needs_hello`, and a HUD text test for the two buttons in the style of `tests/test_hud_mail.py`.
- [x] **Steps 2 to 4** as above, then the whole suite. **Step 5: Commit** `feat: offer to learn the owner's voice`

## After the build (with the owner)

- [ ] Enrol by voice; run "test my voice" four times and "test this voice" four times, with another person and the TV.
- [ ] Run `.venv\Scripts\python.exe speakers.py`, put the proposed thresholds to the owner, and on approval set
  `LOWER` and `UPPER` and write them into the design. Stage 3b is planned only after that.
