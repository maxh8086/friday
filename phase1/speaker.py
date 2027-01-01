"""
Friday's speech through one output stream that is kept open.

Each sentence used to start its own playback (sd.play), so the delay from the speaker to the microphone moved
between sentences and the echo canceller could not follow it. Here every sentence is handed to one stream that
stays open across sentences and replies, so the delay holds steady. Each block written to the device is reported
to echo.py, which counts the reference in samples. The stream stops itself after IDLE_SECONDS with nothing to
play (the next play opens it again), and is reopened when it stalls or stops.

If the stream cannot open, play() returns False and the caller plays the sentence with sd.play, as before.
Nothing here logs what is said. Only the failure is logged, once.
"""

import collections
import logging
import threading
import time

import numpy as np
import sounddevice as sd

log = logging.getLogger("friday")

IDLE_SECONDS = 120.0   # the stream stops itself after this long with nothing to play (it keeps the PC and speaker awake)
STALL_SECONDS = 1.0    # no callback for this long: the stream is dead


def _default_open(rate, callback):
    return sd.OutputStream(samplerate=rate, channels=1, dtype="float32", callback=callback)


def _close_stream(stream):
    """Stops and closes a stream. Called outside the lock: stopping waits for a callback that may need the lock."""
    if stream is None:
        return
    for name in ("stop", "close"):
        try:
            getattr(stream, name)()
        except Exception:
            pass


class Speaker:
    def __init__(self, on_played=None, on_open=None, open_stream=None, clock=time.monotonic):
        self._on_played = on_played
        self._on_open = on_open
        self._open_stream = open_stream
        self._clock = clock
        self._lock = threading.Lock()
        self._stream = None
        self._rate = None
        self._queue = collections.deque()    # float32 arrays not yet handed to the device, oldest first
        self._pending = 0                    # samples in the queue
        self._played_samples = 0             # samples handed to the device since the last open
        self._last_callback = 0.0            # clock time of the last callback (or of the open)
        self._last_busy = 0.0                # clock time the device last received sound
        self._warned = False

    def play(self, samples, rate):
        """Takes over these samples. True when they are queued on the speaker's stream; False when no stream
        can be used (the caller then plays them with sd.play). Never raises."""
        old = None
        try:
            x = np.asarray(samples, np.float32).reshape(-1)
            if not len(x):
                return True
            with self._lock:
                now = self._clock()
                opened = True
                if not self._usable_locked(rate, now):
                    old, self._stream = self._stream, None
                    self._queue.clear()
                    self._pending = 0
                    opened = self._open_locked(rate, now)
                if opened:
                    self._queue.append(x)
                    self._pending += len(x)
                    self._last_busy = now
            return opened
        except Exception as error:
            self._warn(error)
            return False
        finally:
            _close_stream(old)

    def playing(self):
        """True while samples are queued and the stream is alive."""
        with self._lock:
            if self._stream is None or self._pending <= 0:
                return False
            return self._clock() - self._last_callback <= STALL_SECONDS

    def played_samples(self):
        """Total samples handed to the device since the stream last opened (for resume-in-place)."""
        with self._lock:
            return self._played_samples

    def stop(self):
        """Drops what has not been handed to the device yet. The stream stays open."""
        with self._lock:
            self._queue.clear()
            self._pending = 0

    def close(self):
        with self._lock:
            stream = self._stream
            self._stream = None
            self._queue.clear()
            self._pending = 0
            self._played_samples = 0
        _close_stream(stream)

    def _usable_locked(self, rate, now):
        if self._stream is None or rate != self._rate:
            return False
        try:
            if not self._stream.active:
                return False
        except Exception:
            return False
        return now - self._last_callback <= STALL_SECONDS

    def _open_locked(self, rate, now):
        factory = self._open_stream or _default_open     # looked up now, so tests can replace it
        prev_rate = self._rate
        prev_callback = self._last_callback
        prev_busy = self._last_busy
        prev_played = self._played_samples
        # Set state and notify echo.py before stream.start() so an immediate callback sees a valid rate and epoch.
        self._rate = rate
        self._last_callback = now
        self._last_busy = now
        self._played_samples = 0
        self._fire_open_locked()
        try:
            stream = factory(rate, self._callback)
            stream.start()
        except Exception as error:
            self._rate = prev_rate
            self._last_callback = prev_callback
            self._last_busy = prev_busy
            self._played_samples = prev_played
            self._warn(error)
            return False
        self._stream = stream
        return True

    def _fire_open_locked(self):
        if self._on_open is None:
            return
        try:
            self._on_open()
        except Exception as error:
            self._warn(error)

    def _callback(self, out, frames, time_info, status):
        """Runs on PortAudio's thread: writes the next samples, zeros for the rest, then reports the block."""
        data = np.zeros(frames, np.float32)
        stop = False
        on_played = None
        rate = None
        warn_error = None
        try:
            with self._lock:
                rate = self._rate
                now = self._clock()
                self._last_callback = now
                written = 0
                while written < frames and self._queue:
                    chunk = self._queue[0]
                    take = min(len(chunk), frames - written)
                    data[written:written + take] = chunk[:take]
                    if take == len(chunk):
                        self._queue.popleft()
                    else:
                        self._queue[0] = chunk[take:]
                    written += take
                self._pending -= written
                self._played_samples += written
                if written:
                    self._last_busy = now
                stop = not self._queue and now - self._last_busy > IDLE_SECONDS
                on_played = self._on_played
        except Exception as error:
            warn_error = error
        if warn_error is not None:
            self._warn(warn_error)
        out[:] = data.reshape(out.shape)
        if on_played is not None and rate is not None:
            try:
                on_played(data.copy(), rate, bool(status))
            except Exception as error:
                self._warn(error)
        if stop:
            raise sd.CallbackStop

    def _warn(self, error):
        if not self._warned:
            self._warned = True
            log.warning("speaker: the speech stream failed (%s); speech uses sd.play", type(error).__name__)