"""
The owner's voice print, the scores against it and the score log (stage 3a of the owner's voice design).

Only the averaged print is kept, protected with Windows DPAPI in data\\voice_owner.bin. Scores go to
data\\voice_scores.csv as time, kind and score only. No audio and no vector is written anywhere else.
Nothing here refuses anyone yet; `verdict` returns "unsure" until LOWER and UPPER are set.
"""

import csv
import datetime
import json
import re
import statistics
from pathlib import Path

import numpy as np

import google_auth
import voicelock

ROOT = Path(__file__).resolve().parent
FILE = ROOT / "data" / "voice_owner.bin"
SCORES = ROOT / "data" / "voice_scores.csv"
SCORE_HEADER = ["time", "kind", "score"]
MARGIN = 0.02
MIN_PER_SIDE = 20
LOWER: float | None = None
UPPER: float | None = None


SESSION_COUNT = 5     # sentences to learn the voice, and clips per test
MAX_TRIES = 12        # rounds that do not count (silent, too short, her own voice) before a session gives up
# The five sentences Friday says and the owner repeats: (text, language). Each is spoken in its own language.
SENTENCES = [
    ("Hello, this is my voice, please remember it.", "en"),
    ("आज मौसम कैसा है, मुझे बताओ।", "hi"),
    ("The quick brown fox jumps over the lazy dog near the river.", "en"),
    ("मेरा काम शुरू करने से पहले मुझे कैलेंडर दिखाओ।", "hi"),
    ("Please read my latest mail and tell me what needs an answer today.", "en"),
]
ENROL_PHRASES = {"enrol my voice", "enroll my voice", "remember my voice", "meri awaaz yaad rakho",
                 "मेरी आवाज़ याद रखो"}
TEST_OWNER_PHRASES = {"test my voice", "meri awaaz test karo", "मेरी आवाज़ test करो"}
TEST_OTHER_PHRASES = {"test this voice", "yeh awaaz test karo", "यह आवाज़ test करो"}
HINDI_PHRASES = {"meri awaaz yaad rakho", "मेरी आवाज़ याद रखो", "meri awaaz test karo", "मेरी आवाज़ test करो",
                 "yeh awaaz test karo", "यह आवाज़ test करो"}
STOP_WORDS = {"stop", "cancel", "band karo", "बंद करो"}

# Friday's prompts, in English and in Hindi (her feminine forms). Chosen by the language of the command.
PROMPTS = {
    "repeat": {"en": "Repeat after me:", "hi": "मेरे बाद दोहराइए:"},
    "sentence": {"en": "Sentence {n} of {total}.", "hi": "वाक्य {n} में से {total}।"},
    "clip": {"en": "Clip {n} of {total}. Say anything.", "hi": "क्लिप {n} में से {total}। कुछ भी बोलिए।"},
    "got_it": {"en": "Got it.", "hi": "ठीक है।"},
    "noted": {"en": "Noted.", "hi": "नोट कर लिया।"},
    "tests_done": {"en": "Noted. That is five clips.", "hi": "नोट कर लिया। पाँच क्लिप हो गईं।"},
    "too_short": {"en": "That was too short. Please say it again.", "hi": "वह बहुत छोटा था, फिर से बोलिए।"},
    "too_short_score": {"en": "That was too short to score.", "hi": "वह स्कोर के लिए बहुत छोटा था।"},
    "not_heard": {"en": "I did not hear you.", "hi": "मुझे सुनाई नहीं दिया।"},
    "silence_end": {"en": "I did not hear anything, so nothing was saved.",
                    "hi": "मुझे कुछ सुनाई नहीं दिया, इसलिए कुछ सेव नहीं हुआ।"},
    "stopped": {"en": "Stopped. Nothing was saved.", "hi": "रुक गई। कुछ सेव नहीं हुआ।"},
    "saved": {"en": "Saved. I know your voice now.", "hi": "सेव कर लिया। अब मैं आपकी आवाज़ पहचानती हूँ।"},
    "too_many": {"en": "I could not hear enough good sentences, so nothing was saved.",
                 "hi": "मुझे काफ़ी अच्छे वाक्य नहीं सुनाई दिए, इसलिए कुछ सेव नहीं हुआ।"},
    "hello_failed": {"en": "Hello was not passed, so nothing has changed.",
                     "hi": "हैलो जाँच पास नहीं हुई, इसलिए कुछ नहीं बदला।"},
    "no_model": {"en": "I cannot learn voices on this computer, because the speaker model is not here.",
                 "hi": "इस कंप्यूटर पर मैं आवाज़ नहीं सीख सकती, स्पीकर मॉडल यहाँ नहीं है।"},
    "offer": {"en": "I don't know your voice yet. Shall I learn it?",
              "hi": "मुझे अभी आपकी आवाज़ नहीं पता। क्या मैं इसे सीख लूँ?"},
    "offer_yes": {"en": "Okay, let's start.", "hi": "ठीक है, शुरू करते हैं।"},
    "offer_no": {"en": "Okay, I will not ask again until I start next time.",
                 "hi": "ठीक है, अगली बार शुरू होने तक नहीं पूछूँगी।"},
    "deleted": {"en": "Your voice is deleted.", "hi": "आपकी आवाज़ मिटा दी गई।"},
    "not_deleted": {"en": "Nothing was deleted.", "hi": "कुछ मिटाया नहीं गया।"},
    "learn_first": {"en": "Learn your voice first, by saying enrol my voice.",
                    "hi": "पहले आवाज़ सीखने दीजिए, कहिए मेरी आवाज़ याद रखो।"},
}


def prompt(key, lang, **values):
    """Friday's words for a prompt, in 'hi' or 'en'."""
    return PROMPTS[key]["hi" if lang == "hi" else "en"].format(**values)


def phrase_language(text):
    """'hi' when the command is one of the Hindi phrases, else 'en'."""
    return "hi" if _words(text) in {_words(p) for p in HINDI_PHRASES} else "en"


def _words(text):
    """Lower-case words with punctuation removed; Devanagari letters and marks are kept."""
    return " ".join(re.sub(r"[^\w\u0900-\u097F\s]", " ", (text or "").lower()).split())


def phrase(text):
    """'enrol', 'test_owner', 'test_other' or None. Only a whole sentence matches, never a phrase inside one."""
    words = _words(text)
    if words in {_words(p) for p in ENROL_PHRASES}:
        return "enrol"
    if words in {_words(p) for p in TEST_OWNER_PHRASES}:
        return "test_owner"
    if words in {_words(p) for p in TEST_OTHER_PHRASES}:
        return "test_other"
    return None


def is_stop(text):
    """True when the whole sentence is 'stop', 'cancel' or their Hindi forms."""
    return _words(text) in {_words(w) for w in STOP_WORDS}


def template(vectors):
    """The unit average of unit vectors: the owner's print."""
    units = [v / np.linalg.norm(v) for v in vectors]
    mean = np.mean(units, axis=0)
    return mean / np.linalg.norm(mean)


def score(print_, vector):
    """Cosine similarity between the print and a vector; None when there is no vector."""
    if vector is None or np.linalg.norm(vector) == 0:
        return None
    return float(np.dot(print_, vector / np.linalg.norm(vector)))


def thresholds(owner, other):
    """(lower, upper): upper sits just above the highest non-owner score, lower just below the lowest owner
    score (never above upper). None without a score on both sides."""
    if not owner or not other:
        return None
    upper = max(other) + MARGIN
    lower = min(upper, min(owner) - MARGIN)
    return (round(lower, 4), round(upper, 4))


def save(vectors, model):
    """Protects and stores the print of these enrolment vectors, tied to the speaker model's name. Written to a
    temporary file and then moved over the old print, so a failed save leaves the old print in place."""
    blob = json.dumps({"model": model, "print": template(vectors).tolist()}).encode("utf-8")
    google_auth._write_protected(FILE, blob)


def load(model):
    """The stored print, or None when nothing is enrolled, it was made with another speaker model, or the file
    cannot be read or is corrupt. Never raises; a corrupt file is left in place (enrolled() stays True)."""
    if not FILE.exists():
        return None
    try:
        data = google_auth._read_protected(FILE)
        if data is None:
            return None
        stored = json.loads(data.decode("utf-8"))
        if not isinstance(stored, dict) or stored.get("model") != model:
            return None
        print_ = np.array(stored["print"], dtype=np.float64)
        if print_.ndim != 1 or print_.size == 0 or not np.all(np.isfinite(print_)):
            return None
        return print_
    except (ValueError, KeyError, TypeError, OSError):
        return None


def delete():
    if FILE.exists():
        FILE.unlink()


def enrolled():
    return FILE.exists()


def clip_score(embed, audio, rate, print_):
    """Score of one clip against the print; None under 1 second of speech or when the clip has no voice."""
    part = voicelock.speech_part(audio, rate)
    if len(part) / rate < voicelock.MIN_SECONDS:
        return None
    return score(print_, embed(part, rate))


def verdict(value):
    """'owner', 'other' or 'unsure'. Always 'unsure' while a threshold is not set."""
    if value is None or LOWER is None or UPPER is None:
        return "unsure"
    if value >= UPPER:
        return "owner"
    if value < LOWER:
        return "other"
    return "unsure"


def log(kind, value):
    """Appends one score row. `kind` is request, owner or other; the score is blank when there is none."""
    SCORES.parent.mkdir(parents=True, exist_ok=True)
    fresh = not SCORES.exists() or SCORES.stat().st_size == 0
    with open(SCORES, "a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if fresh:
            writer.writerow(SCORE_HEADER)
        now = datetime.datetime.now().isoformat(timespec="seconds")
        writer.writerow([now, kind, "" if value is None else f"{value:.4f}"])


def _read_scores():
    if not SCORES.exists():
        return []
    with open(SCORES, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def report():
    """Per kind: count, lowest, middle and highest score; then the proposed thresholds, or how many more scores
    are needed before they can be proposed."""
    rows = _read_scores()
    by_kind = {}
    for row in rows:
        if row["score"]:
            by_kind.setdefault(row["kind"], []).append(float(row["score"]))
    lines = []
    for kind in ("request", "owner", "other"):
        values = by_kind.get(kind, [])
        count = sum(1 for row in rows if row["kind"] == kind)
        if not values:
            lines.append(f"{kind}: {count} rows, no scores")
            continue
        lines.append(f"{kind}: {count} rows, low {min(values):.2f}, middle {statistics.median(values):.2f}, "
                     f"high {max(values):.2f}")
    owner = by_kind.get("owner", [])
    other = by_kind.get("other", [])
    if len(owner) >= MIN_PER_SIDE and len(other) >= MIN_PER_SIDE:
        limits = thresholds(owner, other)
        lines.append(f"Proposed thresholds: lower {limits[0]:.2f}, upper {limits[1]:.2f}.")
    else:
        lines.append(f"Need {max(0, MIN_PER_SIDE - len(owner))} more owner and "
                     f"{max(0, MIN_PER_SIDE - len(other))} more other scores before thresholds are proposed.")
    return "\n".join(lines)


if __name__ == "__main__":
    print(report())
