"""
Wake word: while the assistant is idle, it listens in short clips and waits for its active name.

The name is always Friday. It uses the Whisper model that is already loaded for talking, so no extra model is needed.
No speaker check is done: anyone who says the name wakes the assistant. "Hey Friday" also counts.
"""

import collections
import re
import threading
import time
from typing import NamedTuple

import numpy as np
import sounddevice as sd

from media_context import current_context

ENABLED = True            # set to False to turn the wake word off
WAKE_NAME = "Friday"      # the only name the listener waits for
SPEECH_RMS = 0.01         # minimum floor: blocks quieter than this are always silence
NOISE_MULTIPLIER = 2.5    # speech must exceed rolling noise floor * this (helps ignore laptop fan ramp-ups)
NOISE_WINDOW_SECONDS = 3.0  # idle history kept to estimate the room/fan noise floor
NOISE_FLOOR_MAX = 0.06    # cap the adaptive floor so a very loud fan never makes Friday completely deaf
HIGHPASS_ALPHA = 0.94     # ~150 Hz 1st-order high-pass at 16 kHz, used only for loudness checks
CHUNK_SECONDS = 0.1       # the microphone is read in blocks this long
PRE_ROLL_SECONDS = 0.3    # quiet audio kept before a sound starts, so its first word is whole
END_QUIET_SECONDS = 0.4   # this much quiet ends an utterance
MAX_UTTERANCE_SECONDS = 3.0   # a longer utterance is cut here
CARRY_SECONDS = 0.5       # after a cut, the next utterance starts with this much of the cut audio
MIN_SPEECH_SECONDS = 0.2  # an utterance with less sound than this (a click) is dropped
MAX_QUEUE_SECONDS = 10.0  # blocks the microphone gave while nobody read them: the oldest go past this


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


_ADDRESS = (r"^\s*(?:(?:hey|ok|okay|hi)\b[\s,]*)?(?:" + re.escape(WAKE_NAME) + "|" + _HINDI_NAME_RE + r")"
            r"(?![\w'\u2019\u0900-\u097F])")


def addressed_rest(text):
    """The words after the address when the transcript starts with it ("Friday, what time is it" ->
    "what time is it"; "Hey Friday." -> ""). None when it does not start with it ("see you on Friday",
    "Friday's plan"). Unlike strip_name, a name in the middle of a sentence is never an address."""
    match = re.match(_ADDRESS + r"(?P<rest>.*)$", text or "", re.IGNORECASE | re.DOTALL)
    if match is None:
        return None
    return match.group("rest").strip(" \t\r\n,.!?:;\u0964")


def script_of(text) -> str:
    """'latin', 'devanagari' or 'mixed': the script the words are written in. Never the words themselves."""
    text = text or ""
    devanagari = re.search(r"[\u0900-\u097F]", text) is not None
    latin = re.search(r"[A-Za-z]", text) is not None
    if devanagari and latin:
        return "mixed"
    return "devanagari" if devanagari else "latin"


class Seed(NamedTuple):
    """A wake match that starts a listening round with the microphone the wake listener already holds.
    clip: the wake clip (1-D float32); rest: the words after the name ("" for the name alone);
    words: how many words came after the name in the wake transcript; name_only: rest is empty.
    spoken: for a talk-over round, the words of the reply being spoken (their echo is removed from what is heard)."""
    clip: object
    mic: object
    rest: str
    words: int
    name_only: bool
    spoken: object = None


class MicStream:
    """The one microphone stream of the wake listener and of a listening round (one owner at a time).

    Blocks go to a queue (at most MAX_QUEUE_SECONDS; the oldest are dropped and counted) until a sink is
    attached. attach() hands over the queue, in order, under the same lock the callback uses, so nothing
    is lost or repeated while the owner changes. take() reads the queue for the wake listener."""

    def __init__(self, samplerate: int, open_stream=None, process=None):
        self.rate = samplerate
        self._process = process        # block -> block, e.g. echo cancellation; applied before the sink or queue
        self._open_stream = open_stream or (
            lambda callback: sd.InputStream(samplerate=samplerate, channels=1, dtype="float32",
                                            blocksize=int(CHUNK_SECONDS * samplerate), callback=callback))
        self._lock = threading.Lock()
        self._queue = collections.deque()
        self._queued = 0          # samples in the queue
        self._sink = None
        self._stream = None
        self.dropped = 0          # blocks dropped because the queue was full

    @property
    def is_open(self) -> bool:
        return self._stream is not None

    @property
    def queued(self) -> int:
        """Blocks waiting in the queue (no sink attached yet)."""
        with self._lock:
            return len(self._queue)

    def open(self):
        if self._stream is not None:
            return
        stream = self._open_stream(self._callback)
        stream.start()
        self._stream = stream

    def _callback(self, indata, frames, time_info, status):
        block = np.array(indata, dtype=np.float32, copy=True)
        if self._process is not None:
            block = self._process(block)
        with self._lock:
            if self._sink is not None:
                self._sink(block)
                return
            self._queue.append(block)
            self._queued += len(block)
            limit = int(MAX_QUEUE_SECONDS * self.rate)
            while self._queue and self._queued > limit:
                self._queued -= len(self._queue.popleft())
                self.dropped += 1