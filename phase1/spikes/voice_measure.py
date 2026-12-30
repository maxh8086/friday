"""
Voice measurement (stage 2 of the owner's voice design): can the owner's voice be told apart from other people
and the TV on this laptop?

Run by hand, from phase1:  .venv\\Scripts\\python.exe spikes\\voice_measure.py

The owner says five enrolment sentences (kept in memory only), then speaks trials in blocks. Each trial is scored
against the average of the enrolment sentences (cosine similarity). Only scores are written, to
data\\voice_measure.csv, one row as soon as each trial is scored. No audio and no voice print reaches the disk.
Nothing in Friday's running code is changed; the installed speaker model is reused through voicelock.
"""

import csv
import dataclasses
import statistics
import sys
import uuid
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import voicelock  # noqa: E402

RATE = 16000
ENROL_SECONDS = 6.0
MIN_ENROL_SPEECH = 2.0
TRIAL_SECONDS = 4.0
TRIALS_PER_BLOCK = 10
MARGIN = 0.02
PASS_OWNER_TRIES = 9
PATH = ROOT / "data" / "voice_measure.csv"
HEADER = ["run", "group", "language", "place", "seconds", "score"]

ENROL_SENTENCES = [
    "Hello Friday, this is my voice, please remember it.",
    "Friday, aaj mausam kaisa hai, mujhe batao.",
    "The quick brown fox jumps over the lazy dog near the river.",
    "Mera kaam shuru karne se pehle mujhe calendar dikhao.",
    "Please read my latest mail and tell me what needs an answer today.",
]

# (group, language, place) blocks, in the order they are run.
BLOCKS = [
    ("owner", "en", "quiet"), ("owner", "en", "noisy"),
    ("owner", "hi", "quiet"), ("owner", "hi", "noisy"),
    ("other", "en", "quiet"), ("other", "hi", "quiet"),
    ("tv", "en", "noisy"), ("tv", "hi", "noisy"),
]


def _instructions(group, language, place):
    """What the people in the room do for a block."""
    spoken = "Hindi" if language == "hi" else "English"
    if group == "tv":
        return f"Stay silent and let the TV speak {spoken}."
    who = "Another person speaks" if group == "other" else "Speak"
    noise = " First turn a TV or fan on." if place == "noisy" else " Keep the room quiet."
    return f"{who} in {spoken}, one short sentence each time, different every time.{noise}"


@dataclasses.dataclass
class Trial:
    run: str
    group: str        # owner, other or tv
    language: str     # en or hi
    place: str        # quiet or noisy
    seconds: float    # seconds of speech in the clip
    score: float | None   # None when under MIN_SECONDS of speech or no vector


def template(vectors):
    """The unit average of unit vectors: the owner's print."""
    units = [v / np.linalg.norm(v) for v in vectors]
    mean = np.mean(units, axis=0)
    return mean / np.linalg.norm(mean)


def score(print_, vector):
    if vector is None or np.linalg.norm(vector) == 0:
        return None
    return float(np.dot(print_, vector / np.linalg.norm(vector)))


def thresholds(trials):
    """(lower, upper): upper sits just above the highest non-owner score, lower just below the lowest owner
    score (never above upper). None without a scored owner trial and a scored non-owner trial."""
    owner = [t.score for t in trials if t.group == "owner" and t.score is not None]
    other = [t.score for t in trials if t.group != "owner" and t.score is not None]
    if not owner or not other:
        return None
    upper = max(other) + MARGIN
    lower = min(upper, min(owner) - MARGIN)
    return (round(lower, 4), round(upper, 4))


def passed(trials):
    """Pass: the owner is owner in at least 9 of 10 tries, nobody else and no TV clip is owner, and both other
    people and the TV were heard. Unscored trials count as not owner."""
    limits = thresholds(trials)
    if limits is None:
        return False
    upper = limits[1]
    owner = [t for t in trials if t.group == "owner"]
    owner_ok = sum(1 for t in owner if t.score is not None and t.score >= upper)
    if not owner or owner_ok * 10 < len(owner) * PASS_OWNER_TRIES:
        return False
    if any(t.score is not None and t.score >= upper for t in trials if t.group != "owner"):
        return False
    return any(t.group == "other" for t in trials) and any(t.group == "tv" for t in trials)


def _append(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    fresh = not path.exists() or path.stat().st_size == 0
    with open(path, "a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if fresh:
            writer.writerow(HEADER)
        for row in rows:
            writer.writerow(row)
        handle.flush()


def _write_trial(path, trial):
    _append(path, [[trial.run, trial.group, trial.language, trial.place, f"{trial.seconds:.2f}",
                    "" if trial.score is None else f"{trial.score:.4f}"]])


def _speech(audio):
    """The voiced part of a clip, as (samples, seconds)."""
    part = voicelock.speech_part(audio, RATE)
    return part, len(part) / RATE


def run(record, embed, say, ask, path):
    """The guided run. record(seconds) returns 16000 Hz audio; say(text) prints; ask(text) returns the typed line;
    'Enter' starts each recording and 's' skips the rest of a block. Returns this run's trials.
    KeyboardInterrupt propagates after the rows scored so far are already in the file."""
    run_id = uuid.uuid4().hex[:8]
    path = Path(path)

    vectors = []
    for number, sentence in enumerate(ENROL_SENTENCES, start=1):
        while True:
            ask(f"Enrolment sentence {number} of {len(ENROL_SENTENCES)}. Read aloud: {sentence} Enter to record.")
            say("Recording for 6 seconds...")
            samples, seconds = _speech(record(ENROL_SECONDS))
            if seconds >= MIN_ENROL_SPEECH:
                vector = embed(samples, RATE)
                if vector is not None:
                    vectors.append(vector)
                    break
                say("That sentence could not be read. Please say it again.")
            else:
                say("Not enough speech in that sentence (2 seconds needed). Please say it again.")
    print_ = template(vectors)

    trials = []
    for group, language, place in BLOCKS:
        say(f"Block: {group}, {language}, {place}. Enter starts each 4-second recording; s skips this block.")
        say(_instructions(group, language, place))
        done = 0
        while done < TRIALS_PER_BLOCK:
            answer = ask(f"{group} {language} {place}: trial {done + 1} of {TRIALS_PER_BLOCK}. Enter to record.")
            if answer.strip().lower() == "s":
                say(f"Skipped {group}, {language}, {place}.")
                break
            say("Recording...")
            samples, seconds = _speech(record(TRIAL_SECONDS))
            if seconds == 0.0:
                say("No speech heard. Please say it again.")
                continue
            vector = embed(samples, RATE) if seconds >= voicelock.MIN_SECONDS else None
            trial = Trial(run_id, group, language, place, round(seconds, 2),
                          score(print_, vector) if vector is not None else None)
            _write_trial(path, trial)
            trials.append(trial)
            done += 1
    return trials


def summary(trials):
    lines = []
    for group, language, place in BLOCKS:
        block = [t for t in trials if (t.group, t.language, t.place) == (group, language, place)]
        scores = sorted(t.score for t in block if t.score is not None)
        if not block:
            lines.append(f"{group} {language} {place}: not run")
            continue
        if not scores:
            lines.append(f"{group} {language} {place}: {len(block)} trials, none scored")
            continue
        lines.append(f"{group} {language} {place}: {len(block)} trials, lowest {scores[0]:.2f}, "
                     f"middle {statistics.median(scores):.2f}, highest {scores[-1]:.2f}")
    complete = all(
        sum(1 for t in trials if (t.group, t.language, t.place) == block) >= TRIALS_PER_BLOCK
        for block in BLOCKS)
    if not complete:
        lines.append("Result incomplete: not every block was run, so no thresholds are proposed.")
    else:
        limits = thresholds(trials)
        if limits is None:
            lines.append("No thresholds: the scores do not show both the owner and other voices.")
        else:
            lines.append(f"Proposed thresholds: lower {limits[0]:.2f}, upper {limits[1]:.2f}.")
            lines.append("Result: PASS" if passed(trials) else "Result: FAIL")
    return "\n".join(lines)


def record_seconds(seconds):
    """Opens the microphone only when called; tests never call it."""
    import sounddevice as sd
    audio = sd.rec(int(seconds * RATE), samplerate=RATE, channels=1, dtype="float32")
    sd.wait()
    return audio.reshape(-1)


def main():
    embed = voicelock.load_embedder()
    if embed is None:
        print("The speaker model is not available, so nothing was recorded. Check models/speaker and sherpa-onnx.")
        return 1
    PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        trials = run(record_seconds, embed, print, input, PATH)
    except KeyboardInterrupt:
        print(f"\nStopped. Rows scored so far are kept in {PATH}.")
        return 130
    print(summary(trials))
    return 0


if __name__ == "__main__":
    sys.exit(main())
