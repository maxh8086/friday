"""
Hinglish hearing: Gemma, the default local model, transcribes what you say while listening is English and Hindi.

Measured on this computer, Gemma through llama-server beat the Whisper routing on Hinglish. Silence is found first
with faster-whisper's VAD, so Gemma never gets noise to invent text from. Gemma's reply is checked, and any
failure (llama-server down, model missing, too slow, a reply that repeats the prompt or is too long) falls back to
the English Whisper model (small.en), which talk.transcribe still holds.

llama-server unloads Gemma 10 minutes after its last use, and another large model can evict it. So preload() runs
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

import llama
import local_chat
import portfolio_store
import settings

SAMPLE_RATE = 16000
MAX_CLIP_SECONDS = 28        # Gemma hears at most 30 s of audio at a time
TIMEOUT_SECONDS = 8          # Gemma gets this long, then the English model hears the clip
WORDS_PER_SECOND = 8         # a longer reply cannot be a transcript of the clip
GAIN_TARGET = 0.7            # a quiet clip is raised so its loud part (99.9th percentile) reaches this level for Gemma
MAX_GAIN = 5.0               # never raised more than this, so background hiss is not made loud
MIN_SPEECH_SAMPLES = int(0.25 * SAMPLE_RATE)   # at least 0.25 s of speech
MIN_SPEECH_REF = 0.08        # 99.9th percentile below this is treated as quiet room/fan noise

PROMPT = ("Transcribe this audio verbatim. The speaker is Indian and may mix Hindi and English. "
          "Rules: every Hindi word MUST be in Devanagari script, never romanised. Every English or technical word stays in Latin letters. "
          "Do not translate and do not answer. If there is no clear speech, output exactly NOSPEECH. Never guess or make up words. "
          "Spell these correctly if, and only if, they are spoken: Friday, Hinglish, Hindi, English, Devanagari (देवनागरी), Sensex, Nifty, explain, "
          "detail, topic, technical, word, conversation, list, tuple, dictionary, function, variable, Python, sklearn, dataset, "
          "train test split, model, API, GitHub, reminder. Output only the transcript.")
WORDS_FILE = Path(__file__).parent / "data" / "hearing_words.txt"   # owner's words, one per line; data/ is git-ignored
ECHO_MARKS = ("transcribe this audio", "output only the transcript")   # the prompt, repeated back
QUOTES = "\"'“”‘’«»"
log = logging.getLogger("friday")
_state = threading.local()   # the last clip's fallback and engine, per thread (take_fallback, take_engine)
_warned = set()                  # failure messages already logged, so each failure is logged once
_loading_lock = threading.Lock()
_loading = False                 # True while a preload is running: only one runs at a time
_busy_lock = threading.Lock()
_busy = 0                        # Gemma text calls in progress: llama-server serves one request at a time, so a clip waits


@contextlib.contextmanager
def generating(model):
    """Wrap every llama-server chat or generate call that writes text. Only the hearing model is counted: while one runs,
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


# def has_speech(audio):
# """True when the voice-activity detector (faster-whisper's VAD) finds at least 0.25 s of speech."""
#     from faster_whisper.vad import VadOptions, get_speech_timestamps
#     stamps = get_speech_timestamps(audio, VadOptions())
#     return sum(s["end"] - s["start"] for s in stamps) >= MIN_SPEECH_SAMPLES

# # """True when the voice-activity detector (faster-whisper's VAD) finds speech in the clip."""
# #     from faster_whisper.vad import VadOptions, get_speech_timestamps
# #     return bool(get_speech_timestamps(audio, VadOptions()))


# def _gained(audio):
#     """(audio, gain): the clip raised for Gemma. The reference is the 99.9th percentile of the absolute level; the gain
#     is GAIN_TARGET / reference, at most MAX_GAIN. A clip that is empty, silent, or needs no more than gain 1 comes back
#     as it is (never quieter). The input array is not changed."""
#     if len(audio) == 0:
#         return "", ...
#     reference = float(np.percentile(np.abs(audio), 99.9))
#     if reference <= MIN_SPEECH_REF:
#         info["engine"] = "gemma"
#         return ""
#     gain = min(GAIN_TARGET / reference, MAX_GAIN)
#     if gain <= 1:
#         return audio, 1.0
#     return (audio * gain).clip(-1, 1).astype(np.float32), gain


def has_speech(audio):
    """True when the voice-activity detector (faster-whisper's VAD) finds at least 0.25 s of speech."""
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    opts = VadOptions(
        threshold=0.65,              # higher than default 0.5 to reject steady fan hum
        min_speech_duration_ms=250,
    )
    stamps = get_speech_timestamps(audio, opts)
    return sum(s["end"] - s["start"] for s in stamps) >= MIN_SPEECH_SAMPLES


def _gained(audio):
    """(audio, gain): the clip raised for Gemma. The reference is the 99.9th percentile of the absolute level; the gain
    is GAIN_TARGET / reference, at most MAX_GAIN. A clip that is empty, silent, or needs no more than gain 1 comes back
    as it is (never quieter). The input array is not changed."""
    if len(audio) == 0:
        return audio, 1.0
    reference = float(np.percentile(np.abs(audio), 99.9))
    if reference <= 0:
        return audio, 1.0
    gain = min(GAIN_TARGET / reference, MAX_GAIN)
    if gain <= 1:
        return audio, 1.0
    return (audio * gain).clip(-1, 1).astype(np.float32), gain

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


def _owner_words():
    """The owner's words from WORDS_FILE (at most 60). None of them when the file cannot be read (ANSI or UTF-16)."""
    try:
        lines = WORDS_FILE.read_text(encoding="utf-8-sig").splitlines()     # a BOM from Notepad is dropped
    except (OSError, UnicodeError):
        return []
    return [w.strip() for w in lines if w.strip() and not w.startswith("#")][:60]


def _company_names():
    """The confirmed companies' names for the spelling list (Limited and Ltd removed, at most 30). Only on a personal
    computer; any error reading the store gives no names, so a clip is never failed by it (v0.2.74)."""
    if not settings.is_personal():
        return []
    try:
        known = portfolio_store.known()
    except Exception:
        return []
    names = []
    for item in known:
        words = [w for w in item.name.split() if w.strip(".,").lower() not in ("limited", "ltd")]
        name = " ".join(words)
        if name and name not in names:
            names.append(name)
    return names[:30]


def prompt():
    """PROMPT, with the owner's own words from WORDS_FILE and, on a personal computer, the confirmed company names added
    to the spelling list. Without either, PROMPT is used as it is."""
    extra = _owner_words()
    extra += [name for name in _company_names() if name not in extra]
    if not extra:
        return PROMPT
    return PROMPT.replace("Output only the transcript.", "Also: " + ", ".join(extra) + ". Output only the transcript.")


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


def take_fallback():
    """Why Gemma did not hear the last clip on this thread ('' when it did), taken once."""
    value = getattr(_state, "fallback", "")
    _state.fallback = ""
    return value


def take_engine():
    """Which model heard the last clip on this thread: 'gemma' or 'whisper' (the default), taken once."""
    value = getattr(_state, "engine", "whisper")
    _state.engine = "whisper"
    return value


def _timed_out(error):
    return isinstance(error, TimeoutError) or "timed out" in str(error).lower() or "timeout" in str(error).lower() or "too long" in str(error).lower()


def transcribe(audio, info=None):
    """The Hinglish text of a clip, '' when it has no speech, or None when the English model must hear it.
    Only the speech check and llama-server are used here: no Whisper model is loaded. While Gemma is generating a
    reply, this returns None at once, without a warning.
    info, when given, gets info['fallback'] when Gemma did not answer: busy, down, timeout, error, empty or
    rejected. The same reason is kept on this thread for take_fallback(), so callers that pass no info still get it.
    The return value is the same as before."""
    info = {} if info is None else info
    _state.fallback = ""
    _state.engine = "whisper"
    text = _hear(audio, info)
    _state.fallback = info.get("fallback", "")
    _state.engine = info.get("engine", "whisper")
    return text


def _hear(audio, info):
    if busy():
        info["fallback"] = "busy"
        return None
    if len(audio) > MAX_CLIP_SECONDS * SAMPLE_RATE:
        parts = []
        for piece in _pieces(audio):
            piece_info = {}
            part = transcribe(piece, piece_info)
            if part is None:
                info["fallback"] = piece_info.get("fallback", "error")
                return None                            # the English model hears the whole clip instead
            parts.append(part)
        info["engine"] = "gemma"
        return " ".join(part for part in parts if part)
    try:
        if not has_speech(audio):                  # the original clip: noise must not be made loud into speech
        #     info["engine"] = "gemma"
        #     return ""
        # gained, gain = _gained(audio)
        # if gain > 1:
        #     log.info("hearing: clip gain x%.1f", gain)
        try:
            if len(audio) == 0 or float(np.percentile(np.abs(audio), 99.9)) < MIN_SPEECH_REF:
                info["engine"] = "gemma"
                return ""
            if not has_speech(audio):                  # the original clip: noise must not be made loud into speech
                info["engine"] = "gemma"
                return ""
            gained, gain = _gained(audio)
            if gain > 1:
                log.info("hearing: clip gain x%.1f", gain)
        raw = local_chat.request("/v1/chat/completions", {
            "model": settings.DEFAULT_LOCAL_MODEL,
            "messages": [{"role": "user", "content": llama.user_content(prompt(), [_wav_base64(gained)])}],
            "stream": False,
            "chat_template_kwargs": {"enable_thinking": False},
            "temperature": 0,
        }, timeout=TIMEOUT_SECONDS)
    except local_chat.LocalError as error:
        info["fallback"] = "timeout" if _timed_out(error) else "down"
        _warn(str(error), str(error))
        preload()                                  # Gemma may have been evicted: load it again for the next clip
        return None
    except Exception as error:                     # a bad clip or a broken reply: never break listening
        info["fallback"] = "timeout" if _timed_out(error) else "error"
        _warn(f"{type(error).__name__}: {error}", str(error))
        preload()
        return None
    text = _clean(llama.reply(raw)["content"])
    if text.upper().startswith("NOSPEECH"):           # the model found no speech in the clip
        info["engine"] = "gemma"
        return ""
    if not text:
        info["fallback"] = "empty"
        _warn("empty reply", "the reply had no text, only markup or quotes")
        return None
    if not _accepted(text, len(audio) / SAMPLE_RATE):
        info["fallback"] = "rejected"
        _warn("rejected reply", "the reply repeats the prompt or is too long")
        return None
    info["engine"] = "gemma"
    return text


def _preload():
    """Load Gemma into llama-server's memory, so the first clip is not slow."""
    global _loading
    try:
        local_chat.request("/models/load", {"model": settings.DEFAULT_LOCAL_MODEL}, timeout=120)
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
