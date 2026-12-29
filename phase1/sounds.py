"""
Two short listening sounds: "ready" when Friday starts to listen (and before a reminder is said), "done" when a
round is sent.

Each sound is built once at import as mono float32, faded in and out so there is no click. "ready" is a soft
two-note chime, about 0.4 s, peak about 0.25; "done" is one low tone, under 150 ms, peak about 0.2. Each plays on its own sounddevice output stream, under a lock. It never calls
sd.play, sd.stop or sd.wait, so it cannot cut a reply that is being spoken.

Both functions return at once when the "sounds" setting is off, never raise, and log a failure once.
"""

import logging
import threading

import numpy as np
import sounddevice as sd

import settings

log = logging.getLogger("friday.sounds")

RATE = 24000
PEAK = 0.2
FADE_SECONDS = 0.008

_lock = threading.Lock()
_warned = False


def _beep(freq, seconds):
    n = int(round(RATE * seconds))
    t = np.arange(n) / RATE
    envelope = np.ones(n)
    fade = min(int(FADE_SECONDS * RATE), n // 2)
    ramp = np.linspace(0.0, 1.0, fade, endpoint=False)
    envelope[:fade] = ramp
    envelope[n - fade:] = ramp[::-1]
    return (PEAK * np.sin(2 * np.pi * freq * t) * envelope).astype(np.float32)


def _bell(freq, seconds, decay):
    """A soft bell note: the pitch with two quiet overtones, dying away."""
    t = np.arange(int(RATE * seconds)) / RATE
    tone = sum(level * np.sin(2 * np.pi * k * freq * t) for k, level in ((1, 1.0), (2, 0.25), (3, 0.08)))
    envelope = np.exp(-t / decay) * np.minimum(1, t / 0.012)
    envelope[-240:] *= np.linspace(1, 0, 240)
    return tone * envelope


def _chime(notes, step, seconds=0.3, decay=0.09, peak=0.25):
    """Bell notes, each starting `step` seconds after the one before and ringing over it."""
    out = np.zeros(int(RATE * (step * (len(notes) - 1) + seconds)))
    for i, freq in enumerate(notes):
        start = int(RATE * step * i)
        note = _bell(freq, seconds, decay)[:len(out) - start]
        out[start:start + len(note)] += note
    return (peak * out / np.abs(out).max()).astype(np.float32)


READY = _chime((659.3, 987.8), 0.09)                                        # two notes up, 0.39 s
DONE = _beep(440, 0.12)                                                     # one low tone, 0.12 s


def _play(name, samples):
    global _warned
    try:
        if not settings.sounds():
            return
        with _lock:
            stream = sd.OutputStream(samplerate=RATE, channels=1, dtype="float32")
            try:
                stream.start()
                stream.write(samples)            # blocks until the tone has played
            finally:
                stream.stop()
                stream.close()
    except Exception as error:
        if not _warned:
            _warned = True
            log.warning("listening sound %s did not play (later failures are not logged): %s", name, error)


def ready():
    """Friday starts to listen. Call it in a worker thread, before the microphone opens."""
    _play("ready", READY)


def done():
    """The round is sent. Call it in a worker thread, after the microphone closes and before the state changes."""
    _play("done", DONE)
