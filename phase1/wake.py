"""
Wake word: while the assistant is idle, it listens in short clips and waits for its active name.

The name is always Friday. It uses the Whisper model that is already loaded for talking, so no extra model is needed.
No speaker check is done: anyone who says the name wakes the assistant. "Hey Friday" also counts.
"""

import re

import numpy as np
import sounddevice as sd

ENABLED = True            # set to False to turn the wake word off
WAKE_NAME = "Friday"      # the only name the listener waits for
SPEECH_RMS = 0.01         # blocks quieter than this are silence
CHUNK_SECONDS = 0.1       # the microphone is read in blocks this long
PRE_ROLL_SECONDS = 0.3    # quiet audio kept before a sound starts, so its first word is whole
END_QUIET_SECONDS = 0.4   # this much quiet ends an utterance
MAX_UTTERANCE_SECONDS = 3.0   # a longer utterance is cut here
CARRY_SECONDS = 0.5       # after a cut, the next utterance starts with this much of the cut audio
MIN_SPEECH_SECONDS = 0.2  # an utterance with less sound than this (a click) is dropped


def name() -> str:
    return WAKE_NAME


# The name as the multilingual model writes it in Devanagari: "फ्राइडे" and "फ़्राइडे" (with the nukta).
# A final vowel sign is not a word character, so no \b follows these forms.
HINDI_NAMES = ("\u092b\u094d\u0930\u093e\u0907\u0921\u0947", "\u092b\u093c\u094d\u0930\u093e\u0907\u0921\u0947")
_HINDI_NAME_RE = "(?:" + "|".join(HINDI_NAMES) + ")"


def heard_wake_word(text: str) -> bool:
    pattern = r"\b" + re.escape(WAKE_NAME) + r"\b|" + _HINDI_NAME_RE
    return re.search(pattern, text or "", re.IGNORECASE) is not None


def strip_name(text: str) -> str:
    """Remove the active name when it is used to address the assistant: "Friday, what time is it"
    becomes "what time is it"; "Hey Friday." becomes "". A name that is just a word in a sentence
    ("what happened on Friday", "Friday is busy, plan it") is left alone. A leading Devanagari name
    ("फ्राइडे रुको") is always an address."""
    text = text or ""
    hindi = re.match(
        r"^\s*(?:(?:hey|ok|okay|hi)\b[\s,]*)?" + _HINDI_NAME_RE + r"(?![\u0900-\u097F])[\s,.!?:;\u0964]*(?P<rest>.*)$",
        text, re.IGNORECASE | re.DOTALL)
    if hindi:
        return hindi.group("rest").strip()
    match = re.match(
        r"^\s*(?P<greet>(?:hey|ok|okay|hi)\b[\s,]*)?(?P<name>" + re.escape(WAKE_NAME) + r")\b(?P<punct>\s*[,.!?:;]+)?(?P<rest>.*)$",
        text, re.IGNORECASE | re.DOTALL)
    if not match:
        return text.strip()
    rest = match.group("rest")
    if match.group("greet") or match.group("punct") or not rest.strip():
        return rest.lstrip(" \t,.!?:;").strip()
    return text.strip()


def has_speech(audio) -> bool:
    if audio is None or len(audio) == 0:
        return False
    return float(np.sqrt(np.mean(np.square(audio)))) > SPEECH_RMS


def _rms(block) -> float:
    return float(np.sqrt(np.mean(np.square(block)))) if len(block) else 0.0


class UtteranceDetector:
    """Turns a stream of blocks into utterances: each returned one is a finished stretch of sound.

    Feed it blocks in order. It returns None until an utterance is finished, then the audio of that
    utterance. Sound starts an utterance (with a little quiet before it); quiet ends it; a very long
    one is cut, and the next one starts with the last part of the cut, so a name at the cut survives.
    """

    def __init__(self, samplerate: int):
        self.rate = samplerate
        self._pre = []           # quiet blocks (or the carry) waiting before a sound
        self._pre_len = 0
        self._active = None      # blocks of the utterance in progress, or None while idle
        self._active_len = 0
        self._speech_len = 0     # samples that were loud
        self._quiet_len = 0      # samples of quiet in a row at the end

    def _samples(self, seconds: float) -> int:
        return int(seconds * self.rate)

    def feed(self, block):
        block = np.asarray(block, np.float32)
        loud = _rms(block) > SPEECH_RMS
        if self._active is None:
            if not loud:
                self._pre.append(block)
                self._pre_len += len(block)
                limit = self._samples(PRE_ROLL_SECONDS)
                while self._pre and self._pre_len > limit:
                    self._pre_len -= len(self._pre.pop(0))
                return None
            self._active = self._pre + [block]
            self._active_len = self._pre_len + len(block)
            self._speech_len = len(block)
            self._quiet_len = 0
            self._pre, self._pre_len = [], 0
            return None
        self._active.append(block)
        self._active_len += len(block)
        if loud:
            self._speech_len += len(block)
            self._quiet_len = 0
        else:
            self._quiet_len += len(block)
        if self._quiet_len >= self._samples(END_QUIET_SECONDS):
            return self._finish(carry=False)
        if self._active_len >= self._samples(MAX_UTTERANCE_SECONDS):
            return self._finish(carry=True)
        return None

    def _finish(self, carry: bool):
        audio = np.concatenate(self._active)
        speech = self._speech_len
        self._active, self._active_len, self._speech_len, self._quiet_len = None, 0, 0, 0
        if carry:
            keep = self._samples(CARRY_SECONDS)
            self._pre = [audio[-keep:]]
            self._pre_len = len(self._pre[0])
        if speech < self._samples(MIN_SPEECH_SECONDS):
            return None
        return audio


def listen_for_utterance(samplerate: int, stop, detector: UtteranceDetector):
    """Blocking. Reads from its own input stream until the detector finishes an utterance (returned),
    or stop() is true (returns None). Never uses sd.rec / sd.play, which share the speaker's stream."""
    chunk = max(1, int(CHUNK_SECONDS * samplerate))
    with sd.InputStream(samplerate=samplerate, channels=1, dtype="float32") as stream:
        while True:
            if stop is not None and stop():
                return None
            audio, _overflowed = stream.read(chunk)
            utterance = detector.feed(audio[:, 0])
            if utterance is not None:
                return utterance
