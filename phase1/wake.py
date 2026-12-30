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

ENABLED = True            # set to False to turn the wake word off
WAKE_NAME = "Friday"      # the only name the listener waits for
SPEECH_RMS = 0.01         # blocks quieter than this are silence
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

    def take(self):
        """The next queued block, or None when there is none (the wake listener polls)."""
        with self._lock:
            if not self._queue:
                return None
            block = self._queue.popleft()
            self._queued -= len(block)
            return block

    def discard(self):
        """Drop what is queued (the blocks captured while a ready tone played)."""
        with self._lock:
            self._queue.clear()
            self._queued = 0

    def attach(self, sink, prefix=()):
        """Give the blocks to sink from now on: the prefix first, then the queue in order, then new blocks."""
        with self._lock:
            for block in prefix:
                sink(block)
            while self._queue:
                block = self._queue.popleft()
                self._queued -= len(block)
                sink(block)
            self._sink = sink

    def close(self):
        stream, self._stream = self._stream, None
        with self._lock:
            self._sink = None
            self._queue.clear()
            self._queued = 0
        if stream is not None:
            stream.stop()
            stream.close()

    stop = close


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


def listen_for_utterance(samplerate: int, stop, detector, mic=None):
    """Blocking. Reads the microphone's queue in order into the detector (or the talk-over Ear) until it
    finishes an utterance (returned), or stop() is true or the microphone is closed (returns None).
    With no mic given, opens one for this call. Never uses sd.rec / sd.play, which share the speaker's stream."""
    owned = mic is None
    if owned:
        mic = MicStream(samplerate)
        mic.open()
    try:
        while True:
            if stop is not None and stop():
                return None
            if not mic.is_open:
                return None
            block = mic.take()
            if block is None:
                time.sleep(0.01)
                continue
            utterance = detector.feed(block[:, 0])
            if utterance is not None:
                return utterance
    finally:
        if owned:
            mic.close()
