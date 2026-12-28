"""
Hinglish hearing: Gemma, the default local model, transcribes what you say while listening is English and Hindi.

Measured on this computer, Gemma through Ollama beat the Whisper routing on Hinglish. Silence is found first
with faster-whisper's VAD, so Gemma never gets noise to invent text from. Gemma's reply is checked, and any
failure (Ollama down, model missing, too slow, a reply that repeats the prompt or is too long) falls back to
the English Whisper model (small.en), which talk.transcribe still holds.

Ollama unloads Gemma 10 minutes after its last use, and another large model can evict it. So preload() runs
when a listen starts (Talk, wake match, follow-up) and after a failed request, and only one load runs at a time.
settings.keeps_for_hearing keeps the app from unloading Gemma itself while Hinglish is on.
"""

import base64
import contextlib
import io
import logging
import re
import threading
import wave
from pathlib import Path

import numpy as np

import local_chat
import settings

SAMPLE_RATE = 16000
MAX_CLIP_SECONDS = 28        # Gemma hears at most 30 s of audio at a time
TIMEOUT_SECONDS = 8          # Gemma gets this long, then the English model hears the clip
WORDS_PER_SECOND = 8         # a longer reply cannot be a transcript of the clip
PROMPT = ("Transcribe this audio verbatim. The speaker is Indian and may mix Hindi and English, often talking about programming or study. "
          "Rules: every Hindi word MUST be in Devanagari script, never romanised. Every English or technical word stays in Latin letters. "
          "Do not translate and do not answer. If there is no clear speech, output exactly NOSPEECH. Never guess or make up words. "
          "Spell these correctly if, and only if, they are spoken: Friday, Hinglish, Hindi, English, Devanagari (देवनागरी), explain, "
          "detail, topic, technical, word, conversation, list, tuple, dictionary, function, variable, Python, sklearn, dataset, "
          "train test split, model, API, GitHub, reminder. Output only the transcript.")
WORDS_FILE = Path(__file__).parent / "data" / "hearing_words.txt"   # owner's words, one per line; data/ is git-ignored
ECHO_MARKS = ("transcribe this audio", "output only the transcript")   # the prompt, repeated back
QUOTES = "\"'“”‘’«»"
log = logging.getLogger("friday")
_warned = set()                  # failure messages already logged, so each failure is logged once
_loading_lock = threading.Lock()
_loading = False                 # True while a preload is running: only one runs at a time
_busy_lock = threading.Lock()
_busy = 0                        # Gemma text calls in progress: Ollama serves one request at a time, so a clip waits


@contextlib.contextmanager
def generating(model):
    """Wrap every Ollama chat or generate call that writes text. Only the hearing model is counted: while one runs,
    hearing.transcribe returns None at once and the English model hears the clip. The count goes back down
    even when the call raises."""
    global _busy
    counted = model == settings.DEFAULT_LOCAL_MODEL
    if counted:
        with _busy_lock:
            _busy += 1
    try:
        yield
    finally:
        if counted:
            with _busy_lock:
                _busy -= 1


def busy():
    """True while a Gemma text call is in progress."""
    with _busy_lock:
        return _busy > 0


def has_speech(audio):
    """True when the voice-activity detector (faster-whisper's VAD) finds speech in the clip."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    return bool(get_speech_timestamps(audio, VadOptions()))


def _wav_base64(audio):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SAMPLE_RATE)
        f.writeframes((audio.clip(-1, 1) * 32767).astype("<i2").tobytes())
    return base64.b64encode(buffer.getvalue()).decode()


def _clean(reply):
    """The reply's text: tool or turn markup and surrounding quotes removed."""
    return local_chat.strip_tool_markup(reply or "").strip().strip(QUOTES).strip()


def prompt():
    """PROMPT, with the owner's own words from WORDS_FILE added to the spelling list (at most 60). Without the file,
    or with no words in it, PROMPT is used as it is."""
    try:
        lines = WORDS_FILE.read_text(encoding="utf-8-sig").splitlines()     # a BOM from Notepad is dropped
    except (OSError, UnicodeError):                  # ANSI or UTF-16 saved file: PROMPT, not a failed clip
        return PROMPT
    words = [w.strip() for w in lines if w.strip() and not w.startswith("#")][:60]
    if not words:
        return PROMPT
    return PROMPT.replace("Output only the transcript.", "Also: " + ", ".join(words) + ". Output only the transcript.")


def _words(text):
    return re.findall(r"[a-z]+|[\u0900-\u0963\u0966-\u097F]+", text.lower())


def _echoes(text, run=5):
    """True when the reply holds `run` words in a row from the prompt: the model copied its instructions or word list."""
    words, source = _words(text), " " + " ".join(_words(prompt())) + " "
    return any(" " + " ".join(words[i:i + run]) + " " in source for i in range(len(words) - run + 1))


def _accepted(text, seconds):
    """False for a reply that repeats the prompt or is longer than the clip can hold."""
    lower = text.lower()
    if any(mark in lower for mark in ECHO_MARKS):
        return False
    if _echoes(text):
        return False
    return len(text.split()) <= WORDS_PER_SECOND * seconds


def _warn(failure, detail):
    """Log a failure once per distinct message, so a new kind of failure (a missing model, a timeout) is logged too."""
    if failure not in _warned:
        _warned.add(failure)
        log.warning("Gemma hearing failed, using the English model for this clip (%s): %s", failure, detail)


def _pieces(audio):
    """A long clip cut into pieces Gemma can hear, each cut at the latest quiet spot in the piece's last 8 s."""
    longest, reach, frame = MAX_CLIP_SECONDS * SAMPLE_RATE, 8 * SAMPLE_RATE, SAMPLE_RATE // 10
    start = 0
    while len(audio) - start > longest:
        window = audio[start + longest - reach:start + longest]
        levels = [float(np.abs(window[i:i + frame]).mean()) for i in range(0, len(window) - frame + 1, frame)]
        quietest = len(levels) - 1 - int(np.argmin(levels[::-1]))
        cut = start + longest - reach + quietest * frame + frame // 2
        yield audio[start:cut]
        start = cut
    yield audio[start:]


def transcribe(audio):
    """The Hinglish text of a clip, '' when it has no speech, or None when the English model must hear it.
    Only the speech check and Ollama are used here: no Whisper model is loaded. While Gemma is generating a
    reply, this returns None at once, without a warning."""
    if busy():
        return None
    if len(audio) > MAX_CLIP_SECONDS * SAMPLE_RATE:
        parts = [transcribe(piece) for piece in _pieces(audio)]
        if any(part is None for part in parts):
            return None                                # the English model hears the whole clip instead
        return " ".join(part for part in parts if part)
    try:
        if not has_speech(audio):
            return ""
        reply = local_chat.request("/api/chat", {
            "model": settings.DEFAULT_LOCAL_MODEL,
            "messages": [{"role": "user", "content": prompt(), "images": [_wav_base64(audio)]}],
            "stream": False,
            "think": False,
            "keep_alive": local_chat.KEEP_ALIVE,
            "options": {"num_ctx": local_chat.NUM_CTX, "temperature": 0},
        }, timeout=TIMEOUT_SECONDS)
    except local_chat.LocalError as error:
        _warn(str(error), str(error))
        preload()                                  # Gemma may have been evicted: load it again for the next clip
        return None
    except Exception as error:                     # a bad clip or a broken reply: never break listening
        _warn(f"{type(error).__name__}: {error}", str(error))
        preload()
        return None
    text = _clean((reply.get("message") or {}).get("content"))
    if text.upper().startswith("NOSPEECH"):           # the model found no speech in the clip
        return ""
    if not text:
        _warn("empty reply", "the reply had no text, only markup or quotes")
        return None
    if not _accepted(text, len(audio) / SAMPLE_RATE):
        _warn("rejected reply", "the reply repeats the prompt or is too long")
        return None
    return text


def _preload():
    """Load Gemma into Ollama's memory with the same context as the chat, so the first clip is not slow."""
    global _loading
    try:
        local_chat.request("/api/generate", {
            "model": settings.DEFAULT_LOCAL_MODEL,
            "keep_alive": local_chat.KEEP_ALIVE,
            "options": {"num_ctx": local_chat.NUM_CTX},
        }, timeout=120)
    except local_chat.LocalError as error:
        _warn(str(error), str(error))
    finally:
        with _loading_lock:
            _loading = False


def preload():
    """Start loading Gemma in a background thread, when listening is English and Hindi. A load already running
    is not joined by a second one."""
    global _loading
    if settings.listen_language() != "en+hi":
        return
    with _loading_lock:
        if _loading:
            return
        _loading = True
    threading.Thread(target=_preload, daemon=True).start()
