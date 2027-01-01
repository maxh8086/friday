"""
Echo cancellation while Friday speaks: her own voice is removed from the microphone blocks.

The reference is what the speaker actually wrote (speaker.py calls wrote() from its output callback), resampled
to 16 kHz and counted in samples. Its place on the canceller's clock is the clock time of the first block of its
epoch plus the sample count, so the speaker's delay is measured in samples and does not depend on how late each
block was written. The microphone is counted the same way. Both counts are compared with the clock and anchored
again when they drift from it: the speaker can stop taking samples for a while without saying so (opening a
microphone on Windows does it), and everything after that is heard later. The delay is measured after each sentence by
cross-correlation; the WebRTC processor (pywebrtc_audio) then removes the echo frame by frame. Each cancelled
block adds to a reduction figure in dB. Cancelling is trusted only after the figure has held up (trusted()).
Without the package nothing changes. Only numbers are logged, never audio or words.
"""

import collections
import logging
import threading
import time

import numpy as np

log = logging.getLogger("friday")

MARGIN_SECONDS = 0.12        # the reference leads the echo by this much, so WebRTC sees the echo after it
MAX_DELAY_SECONDS = 1.5      # the longest speaker delay searched
MIN_DELAY_SECONDS = 0.01     # ignore spurious near-zero correlation peaks under 10 ms
HISTORY_SECONDS = 6.0        # microphone audio kept for measuring the delay
MEASURE_MIN_SECONDS = 2.0    # less than this: no measurement
PEAK_RATIO = 5.0             # the correlation peak must be this many times the rms of the correlation
DRIFT_SECONDS = 0.04         # a sample count is anchored again when it drifts this far from the clock
MIC_HISTORY_RESET_SECONDS = 0.02  # clear warm-up history only if the mic offset improves by more than 20 ms
AFTER_SECONDS = 1.0          # cancelling goes on this long after the last sound can still arrive
ANCHOR_SECONDS = 1.0         # the first this long of blocks fix a position (the smallest offset is kept), then it is frozen
REDUCTION_SECONDS = 0.5      # cancelled sound added up for one reduction figure
REDUCTIONS_KEPT = 3          # reduction figures remembered
TRUST_DB = 12.0              # the median reduction that makes cancelling trusted (the detector then uses a fixed level)
MAX_REDUCTION_DB = 60.0      # cap recorded when output energy is zero (complete muting)
SOUND_LEVEL = 1e-4           # a reference sample above this is sound (its position is the end of the sound)
REFERENCE_SOUND = 1e-3       # a reference block above this rms is sound (its energy is counted for the reduction)
EPOCHS_KEPT = 16             # reference epochs remembered (a new one starts at each glitch or restart)
FRAME = 160                  # 10 ms at 16 kHz


def _default_processor(rate):
    from pywebrtc_audio import AudioProcessor
    return AudioProcessor(sample_rate=rate, echo_cancellation=True, noise_suppression=True, high_pass_filter=True)


class _Epoch:
    """Reference samples from k_start on; sample k is at canceller clock anchor + k until the next epoch."""

    def __init__(self, k_start, anchor, started):
        self.k_start = k_start
        self.anchor = anchor
        self.started = started       # clock sample when the epoch began
        self.frozen = False          # True once its first ANCHOR_SECONDS are over


class Canceller:
    def __init__(self, rate=16000, make_processor=None, clock=time.monotonic):
        self.rate = rate
        self.available = True
        self.delay = None            # measured speaker delay in seconds
        self.reductions = collections.deque(maxlen=REDUCTIONS_KEPT)   # dB removed by the last sentences
        self._clock = clock
        self._t0 = clock()
        self._lock = threading.Lock()
        self._processor = None
        self._cap = round((HISTORY_SECONDS + MAX_DELAY_SECONDS + 2.0) * rate)
        self._ring = np.zeros(self._cap, np.float32)   # the reference at 16 kHz, indexed by sample count mod _cap
        self._ref_count = 0          # reference samples written since the last restart
        self._epochs = []            # _Epoch, oldest first
        self._in_rate = None         # the rate of the samples being resampled
        self._in_count = 0           # input samples resampled so far (at _in_rate)
        self._prev = None            # the last input sample resampled
        self._last_sound_k = None    # reference sample count of the last sample with sound
        self._mic_total = 0          # microphone samples counted so far
        self._mic_anchor = None      # canceller clock of microphone sample 0
        self._mic_started = None
        self._mic_frozen = False
        self._history = collections.deque()   # (microphone index, mono copy), oldest first
        self._added = 0              # cancelled samples with reference sound since the last reduction figure
        self._in_energy = 0.0
        self._out_energy = 0.0
        try:
            self._processor = (make_processor or _default_processor)(rate)
        except Exception as error:
            self.available = False
            log.warning("echo: echo cancellation is off (%s)", type(error).__name__)

    def _now(self):
        return round((self._clock() - self._t0) * self.rate)

    # ----- the reference (speaker.py calls these) -----------------------------------------------------------

    def wrote(self, samples, rate, glitch=False):
        """Output callback: these samples were written to the speaker now. glitch: the device underflowed, so a new
        warm-up starts (the delay is kept). Never raises."""
        if not self.available:
            return
        try:
            x = np.asarray(samples, np.float32).reshape(-1)
            if not len(x) or not rate:
                return
            with self._lock:
                now = self._now()
                out = self._resample_locked(x, rate)
                self._anchor_reference_locked(now, glitch)
                self._store_locked(out)
        except Exception as error:
            log.debug("echo: reference not written (%s)", type(error).__name__)

    def restarted(self):
        """The output stream was (re)opened: the reference starts again. The delay is kept as a first guess; the
        reductions are forgotten."""
        with self._lock:
            self._ref_count = 0
            self._epochs = []
            self._in_rate = None
            self._in_count = 0
            self._prev = None
            self._last_sound_k = None
            self.reductions.clear()
            self._added = 0
            self._in_energy = 0.0
            self._out_energy = 0.0

    def _resample_locked(self, x, rate):
        """16 kHz samples of x, block by block without a gap or a repeat: output k is at input position k * rate/16000,
        interpolated from the input (the last sample of the previous block is kept for the first one)."""
        if self._prev is None or self._in_rate != rate:
            self._in_rate = rate
            self._in_count = 0
            self._prev = float(x[0])
        r = rate / self.rate                                   # input samples per output sample
        start = self._in_count
        last = start + len(x) - 1
        base = np.concatenate(([self._prev], x.astype(np.float64)))
        grid = np.arange(start - 1, start + len(x), dtype=np.float64)
        k_end = int(np.floor(last / r + 1e-9)) + 1             # outputs k with k * r <= last
        ks = np.arange(self._ref_count, k_end, dtype=np.float64)
        out = np.interp(ks * r, grid, base).astype(np.float32) if len(ks) else np.zeros(0, np.float32)
        self._prev = float(x[-1])
        self._in_count = start + len(x)
        return out

    def _anchor_reference_locked(self, now, glitch):
        """The clock position of the reference: the smallest (now - samples written before) over the first
        ANCHOR_SECONDS of an epoch, then frozen. A new epoch starts from this block on after a glitch, and when a
        frozen position is DRIFT_SECONDS off the clock: the device can pause without reporting an underflow. A
        callback that is only late is followed by its catch-up, so the smallest offset gives the old position back."""
        before = self._ref_count
        offset = now - before
        if self._epochs and not glitch:
            epoch = self._epochs[-1]
            if not epoch.frozen:
                if now - epoch.started < ANCHOR_SECONDS * self.rate:
                    epoch.anchor = min(epoch.anchor, offset)
                    return
                epoch.frozen = True
            if abs(offset - epoch.anchor) <= DRIFT_SECONDS * self.rate:
                return
        self._epochs.append(_Epoch(before, offset, now))
        del self._epochs[:-EPOCHS_KEPT]

    def _store_locked(self, out):
        n = len(out)
        if not n:
            return
        start = self._ref_count
        self._ring[np.arange(start, start + n) % self._cap] = out
        self._ref_count += n
        loud = np.nonzero(np.abs(out) > SOUND_LEVEL)[0]
        if len(loud):
            self._last_sound_k = start + int(loud[-1])

    def _clock_of_locked(self, k):
        for epoch in reversed(self._epochs):
            if epoch.k_start <= k:
                return epoch.anchor + k
        return None

    def _ref_end_locked(self):
        if not self._epochs:
            return None
        return self._epochs[-1].anchor + self._ref_count

    def _ref_clock_range(self, lo, hi):
        """The reference on the canceller clock over [lo, hi): zeros where no reference was written or it is gone."""
        out = np.zeros(max(0, hi - lo), np.float32)
        if hi <= lo or not self._epochs:
            return out
        count = self._ref_count
        for i, epoch in enumerate(self._epochs):
            k_end = self._epochs[i + 1].k_start if i + 1 < len(self._epochs) else count
            a = max(lo, epoch.anchor + epoch.k_start)
            b = min(hi, epoch.anchor + k_end)
            if b <= a:
                continue
            ks = np.arange(a - epoch.anchor, b - epoch.anchor)
            keep = ks >= count - self._cap
            out[a - lo:b - lo] = np.where(keep, self._ring[ks % self._cap], 0.0)
        return out

    # ----- the microphone (wake.py's process hook) ----------------------------------------------------------

    def process(self, block):
        """Microphone callback: returns the block to use. Never raises."""
        if not self.available:
            return block
        try:
            return self._process(block)
        except Exception as error:
            self.available = False
            log.warning("echo: echo cancellation is off after an error (%s)", type(error).__name__)
            return block

    def _mic_anchor_locked(self, now):
        offset = now - self._mic_total
        if self._mic_anchor is None or abs(offset - self._mic_anchor) > DRIFT_SECONDS * self.rate:
            # the first block, or a gap (the microphone was reopened) or drift: a new warm-up starts here
            self._mic_anchor = offset
            self._mic_started = now
            self._mic_frozen = False
            self._history.clear()
        elif not self._mic_frozen:
            if now - self._mic_started < ANCHOR_SECONDS * self.rate:
                if offset < self._mic_anchor:
                    shift = self._mic_anchor - offset
                    self._mic_anchor = offset
                    if shift > MIC_HISTORY_RESET_SECONDS * self.rate:
                        self._history.clear()
            else:
                self._mic_frozen = True

    def _process(self, block):
        arr = np.asarray(block, np.float32)
        flat = arr.reshape(-1)
        n = len(flat)
        with self._lock:
            now = self._now()
            start = self._mic_total
            self._mic_total += n
            self._mic_anchor_locked(now)
            ref_end = self._ref_end_locked()
            window = round((HISTORY_SECONDS + MAX_DELAY_SECONDS) * self.rate)
            if ref_end is None or ref_end < now - window:
                return block
            self._history.append((start, flat.copy()))
            keep_from = self._mic_total - round(HISTORY_SECONDS * self.rate)
            while self._history and self._history[0][0] < keep_from:
                self._history.popleft()
            if not self._active_locked(now) or self.delay is None:
                return block
            lead = max(0, round((self.delay - MARGIN_SECONDS) * self.rate))
            clock_start = self._mic_anchor + start
            far = self._ref_clock_range(clock_start - lead, clock_start - lead + n)
            processor = self._processor
        out = np.empty(n, np.float32)
        full = (n // FRAME) * FRAME
        for i in range(0, full, FRAME):
            out[i:i + FRAME] = processor.process(flat[i:i + FRAME], far[i:i + FRAME])
        out[full:] = flat[full:]          # a last partial frame passes through
        self._count_reduction(flat, out, far, n)
        return out.reshape(arr.shape)

    def _count_reduction(self, near, out, far, n):
        """Adds the energy of cancelled blocks whose reference has sound (for the reduction figure)."""
        if float(np.sqrt(np.mean(np.square(far, dtype=np.float64)))) <= REFERENCE_SOUND:
            return
        with self._lock:
            self._in_energy += float(np.sum(np.square(near, dtype=np.float64)))
            self._out_energy += float(np.sum(np.square(out, dtype=np.float64)))
            self._added += n

    # ----- after each sentence ------------------------------------------------------------------------------

    def sentence_done(self):
        """Speak thread, after each sentence: measures the speaker delay and closes the reduction figure. Never raises."""
        if not self.available:
            return
        try:
            with self._lock:
                mic, a, ref = self._measure_inputs_locked()
            if mic is not None:
                self._measure(mic, a, ref)
            self._close_reduction()
        except Exception as error:
            log.debug("echo: after the sentence (%s)", type(error).__name__)

    def _measure_inputs_locked(self):
        """The microphone history (the last blocks, contiguous) and the reference over the same span, plus the
        span's delay search: (mic, a, ref) with a the canceller clock of mic[0] and ref covering [a - dmax, a + len)."""
        if not self._history or self._mic_anchor is None:
            return None, None, None
        tail = [self._history[-1]]
        for start, samples in reversed(list(self._history)[:-1]):
            if start + len(samples) != tail[0][0]:
                break
            tail.insert(0, (start, samples))
        m0 = tail[0][0]
        m1 = tail[-1][0] + len(tail[-1][1])
        if m1 - m0 < MEASURE_MIN_SECONDS * self.rate:
            return None, None, None
        mic = np.concatenate([s for _, s in tail]).astype(np.float64)
        a = self._mic_anchor + m0
        dmax = round(MAX_DELAY_SECONDS * self.rate)
        ref = self._ref_clock_range(a - dmax, a + len(mic)).astype(np.float64)
        return mic, a, ref

    def _measure(self, mic, a, ref):
        """Finds the speaker delay by cross-correlation of the microphone with the reference, on the canceller clock.
        Runs outside the lock on copies; never raises."""
        try:
            rate = self.rate
            dmax = round(MAX_DELAY_SECONDS * rate)
            dmin = round(MIN_DELAY_SECONDS * rate)
            if float(np.max(np.abs(ref))) < REFERENCE_SOUND:
                return                                   # nothing with sound was played here
            size = 1
            while size < len(ref) + len(mic):
                size *= 2
            corr = np.fft.irfft(np.fft.rfft(ref, size) * np.conj(np.fft.rfft(mic, size)), size)
            c = corr[:dmax + 1][::-1]                    # c[L] = sum(mic[i] * reference[a + i - L])
            peak = int(np.argmax(c))
            ratio = float(c[peak] / max(np.sqrt(np.mean(np.square(c))), 1e-12))
            if peak >= dmin and ratio > PEAK_RATIO:
                with self._lock:
                    self.delay = peak / rate
                log.info("echo: speaker delay %d ms (%.1f)", round(peak * 1000 / rate), ratio)
            else:
                log.debug("echo: no speaker delay found (%.1f)", ratio)
        except Exception as error:
            log.debug("echo: delay not measured (%s)", type(error).__name__)

    def _close_reduction(self):
        with self._lock:
            if self._added < REDUCTION_SECONDS * self.rate:
                return
            if self._in_energy > 0:
                if self._out_energy > 0:
                    db = min(MAX_REDUCTION_DB, 10.0 * float(np.log10(self._in_energy / self._out_energy)))
                else:
                    db = MAX_REDUCTION_DB
                self.reductions.append(db)
                log.info("echo: reduction %.1f dB", db)
            self._added = 0
            self._in_energy = 0.0
            self._out_energy = 0.0

    # ----- the state the detector and the speech use --------------------------------------------------------

    def _active_locked(self, now):
        if not self.available or self.delay is None or self._last_sound_k is None:
            return False
        end_clock = self._clock_of_locked(self._last_sound_k)
        if end_clock is None:
            return False
        end = end_clock + 1
        return now < end + round(self.delay * self.rate) + round(AFTER_SECONDS * self.rate)

    def active(self):
        """True while cancelling: the delay is known and the last sound can still be arriving."""
        with self._lock:
            return self._active_locked(self._now())

    def trusted(self):
        """True while cancelling works: active, and the median of the last reductions is at least TRUST_DB, with
        at least two of them. The barge-in detector then uses a fixed low level; otherwise Friday behaves as before."""
        if not self.active():
            return False
        figures = list(self.reductions)
        return len(figures) >= 2 and float(np.median(figures)) >= TRUST_DB