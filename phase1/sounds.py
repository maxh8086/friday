"""
Two short listening sounds: "ready" when Friday starts to listen, "done" when a round is sent.

Each tone is built once at import: mono float32, under 150 ms, peak about 0.2, with a short fade in and out
so there is no click. Each tone plays on its own sounddevice output stream, under a lock. It never calls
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


def _gap(seconds):
    return np.zeros(int(round(RATE * seconds)), dtype=np.float32)


READY = np.concatenate([_beep(660, 0.06), _gap(0.01), _beep(880, 0.07)])   # a rising pair, 0.14 s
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
