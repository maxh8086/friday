"""
Autotune for Friday's local Kokoro voice: hard pitch correction to the nearest note of the C major
pentatonic scale (C D E G A), with no glide, so the voice sounds clearly autotuned.

Steps: pitch per 40 ms frame (10 ms hop) by autocorrelation, 80-500 Hz, voiced only when the peak is
strong; pitch marks through the voiced parts; TD-PSOLA resynthesis (Hann grains of one period, placed
at the corrected period); unvoiced audio is left exactly as it was. numpy only.

autotune() never raises: on any problem it returns the input unchanged.
(Speech speed is Kokoro's own speed setting in talk.py, not a time stretch here.)
"""

import numpy as np

FRAME_SECONDS = 0.040
HOP_SECONDS = 0.010
F_MIN = 80.0
F_MAX = 500.0
VOICED_PEAK = 0.7           # autocorrelation peak (0..1) needed to call a frame voiced
MIN_RMS = 1e-3              # quieter frames are silence
PENT_CLASSES = (0, 2, 4, 7, 9)                                   # C D E G A
_MIDI_NOTES = np.array([m for m in range(24, 97) if m % 12 in PENT_CLASSES], dtype=np.float64)


def _snap(midi):
    """Nearest pentatonic MIDI note for an array of (fractional) MIDI values."""
    midi = np.asarray(midi, dtype=np.float64)
    return _MIDI_NOTES[np.argmin(np.abs(midi[..., None] - _MIDI_NOTES), axis=-1)]


def nearest_pentatonic_hz(f0):
    """The frequency of the nearest C major pentatonic note to f0 (Hz)."""
    midi = 69.0 + 12.0 * np.log2(float(f0) / 440.0)
    return float(440.0 * 2.0 ** ((_snap(midi) - 69.0) / 12.0))


def _pitch_frames(x, rate):
    """(frame starts, frame length, hop, f0 per frame in Hz; 0 where unvoiced)."""
    n = int(round(FRAME_SECONDS * rate))
    hop = max(1, int(round(HOP_SECONDS * rate)))
    starts = np.arange(0, len(x) - n + 1, hop)
    if starts.size == 0:
        return starts, n, hop, np.zeros(0)
    frames = x[starts[:, None] + np.arange(n)[None, :]]
    rms = np.sqrt(np.mean(frames * frames, axis=1))
    nfft = 1 << int(np.ceil(np.log2(2 * n)))
    spectrum = np.fft.rfft(frames, nfft, axis=1)
    ac = np.fft.irfft(spectrum * np.conj(spectrum), nfft, axis=1)[:, :n]
    lo = max(2, int(np.floor(rate / F_MAX)))
    hi = min(n - 1, int(np.ceil(rate / F_MIN)))
    ratio = ac[:, lo:hi + 1] / (ac[:, :1] + 1e-12)
    best = np.argmax(ratio, axis=1)
    peak = ratio[np.arange(len(ratio)), best]
    f0 = rate / (lo + best).astype(np.float64)
    voiced = (peak > VOICED_PEAK) & (rms > MIN_RMS)
    return starts, n, hop, np.where(voiced, f0, 0.0)


def _pitch_marks(x, rate, starts, n, hop, f0):
    """Pitch marks grouped into runs of voiced audio. Each mark is (sample, period, ratio)."""
    voiced = f0 > 0
    frame_count = len(f0)
    midi = 69.0 + 12.0 * np.log2(np.maximum(f0, 1.0) / 440.0)
    target = 440.0 * 2.0 ** ((_snap(midi) - 69.0) / 12.0)
    ratio = np.where(voiced, target / np.maximum(f0, 1e-9), 1.0)

    def frame_at(pos):
        return int(np.clip(round((pos - n / 2.0) / hop), 0, frame_count - 1))

    runs, run = [], []
    first = int(np.flatnonzero(voiced)[0])
    pos = float(starts[first] + n / 2.0)
    while pos < len(x) - 1:
        i = frame_at(pos)
        if not voiced[i]:
            if run:
                runs.append(run)
                run = []
            pos += hop
            continue
        period = rate / f0[i]
        lo = int(max(0, pos - period / 4.0))
        hi = int(min(len(x), pos + period / 4.0 + 1))
        mark = lo + int(np.argmax(np.abs(x[lo:hi])))
        run.append((mark, period, float(ratio[i])))
        pos = mark + period
    if run:
        runs.append(run)
    return runs


def _resynthesise(x, runs):
    """TD-PSOLA: grains of one period around each pitch mark, overlap-added at the corrected period."""
    y = np.zeros(len(x))
    weight = np.zeros(len(x))
    for run in runs:
        marks = np.array([m for m, _, _ in run], dtype=np.float64)
        periods = np.array([p for _, p, _ in run])
        ratios = np.array([r for _, _, r in run])
        tin = marks[0]          # read position in the input: advances one period per grain
        tout = marks[0]         # write position in the output: advances period / ratio per grain
        while tin <= marks[-1] and tout < len(x):
            k = int(np.argmin(np.abs(marks - tin)))
            period = periods[k]
            half = max(2, int(round(period)))
            source = int(marks[k])
            a = int(round(tout)) - half
            b = a + 2 * half
            if source - half >= 0 and source + half <= len(x) and a >= 0 and b <= len(x):
                window = np.hanning(2 * half)
                y[a:b] += x[source - half:source + half] * window
                weight[a:b] += window
            tin += period
            tout += period / ratios[k]
    return y, weight


def _autotune(samples, rate):
    if samples is None:
        return samples
    x = np.asarray(samples, dtype=np.float64).reshape(-1)
    shape = np.shape(samples)
    if x.size == 0 or rate < 8000:
        return samples
    starts, n, hop, f0 = _pitch_frames(x, int(rate))
    if f0.size == 0 or not np.any(f0 > 0):
        return x.astype(np.float32).reshape(shape)
    runs = _pitch_marks(x, int(rate), starts, n, hop, f0)
    y, weight = _resynthesise(x, runs)
    out = x.copy()
    mask = weight > 1e-3
    out[mask] = y[mask] / weight[mask]
    return out.astype(np.float32).reshape(shape)


def autotune(samples, rate):
    """Autotuned copy of the samples (float32, same length). Unvoiced audio is unchanged.
    Never raises: any problem returns the input as it was."""
    try:
        return _autotune(samples, rate)
    except Exception:
        return samples


