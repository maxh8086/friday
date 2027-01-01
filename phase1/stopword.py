"""
A stop word recognised by its sound (stage: stop during a reply, even when the transcript says something else).

The owner records the stop word once with make_stop_sounds.py (tools\\make_stop_sounds.py). Each recording is kept
only as its sound shape: 12 MFCC-like coefficients per 10 ms frame. No audio is written. The shapes are stored
protected with Windows DPAPI in data\\stop_sounds.bin, like the owner's voice print. A clip is compared with them by
dynamic time warping (DTW), so a word said a little faster or slower still lines up.

Only numpy is used. The features and the distance are the same as the reference test (dtw_test.py): the threshold
MATCH_DISTANCE depends on these numbers, so change them only together with it.
"""

import json
from pathlib import Path

import numpy as np

import google_auth
import voicelock

ROOT = Path(__file__).resolve().parent
FILE = ROOT / "data" / "stop_sounds.bin"
RATE = 16000
MATCH_DISTANCE = 2.05     # a clip closer than this to a saved sound is the stop word
MAX_SECONDS = 3.0         # a longer clip is never matched
NOT_COMPARABLE = 99.0

FRAME = 400               # 25 ms at 16 kHz
HOP = 160                 # 10 ms
FFT = 512
MIN_SPEECH = 1600         # 0.1 s of speech: less gives no features
COEFFICIENTS = 12

_MEL_FILTERS = None
_DCT = None

def _filters():
    """26 triangular mel filters from 100 Hz to 7000 Hz over the FFT bins (built once)."""
    global _MEL_FILTERS, _DCT
    if _MEL_FILTERS is None:
        bank = np.zeros((26, 257))
        mel = lambda f: 2595 * np.log10(1 + f / 700)
        points = np.floor(513 * (700 * (10 ** (np.linspace(mel(100), mel(7000), 28) / 2595) - 1)) / 16000).astype(int)
        for i in range(26):
            lo, mid, hi_ = points[i:i + 3]
            bank[i, lo:mid] = np.linspace(0, 1, mid - lo, endpoint=False)
            bank[i, mid:hi_] = np.linspace(1, 0, hi_ - mid, endpoint=False)
        _MEL_FILTERS = bank
        _DCT = np.cos(np.pi / 26 * np.outer(np.arange(1, 13), np.arange(26) + 0.5))
    return _MEL_FILTERS, _DCT

def features(audio):
    """The normalised coefficients of the voiced part of a clip: one row per 10 ms frame. None when there is too
    little speech."""
    bank, dct = _filters()
    speech = voicelock.speech_part(audio, RATE)
    if len(speech) < MIN_SPEECH:
        return None
    frames = np.stack([speech[i:i + FRAME] * np.hamming(FRAME) for i in range(0, len(speech) - FRAME, HOP)])
    coefficients = np.log(np.abs(np.fft.rfft(frames, FFT)) ** 2 @ bank.T + 1e-8) @ dct.T
    return (coefficients - coefficients.mean(0)) / (coefficients.std(0) + 1e-6)

def distance(x, y):
    """DTW distance between two feature arrays: the Euclidean frame costs along the best path, divided by
    len(x) + len(y). 99.0 when the lengths differ by more than a factor of two."""
    n, m = len(x), len(y)
    if n == 0 or m == 0 or not 0.5 < n / m < 2:
        return NOT_COMPARABLE
    cost = np.linalg.norm(x[:, None] - y[None], axis=2)
    # Row by row. In one row, total[i, j] = cost + min(best from the row above, total[i, j - 1]); that sideways
    # step is undone with a running minimum over (best - prefix sum of the row), which is the same recurrence.
    previous = np.full(m + 1, np.inf)
    previous[0] = 0.0
    for i in range(n):
        row = cost[i]
        above = np.minimum(previous[1:], previous[:-1])
        prefix = np.cumsum(row)
        current = prefix + np.minimum.accumulate(above - (prefix - row))
        previous = np.concatenate(([np.inf], current))
    return float(previous[-1] / (n + m))

def nearest(audio, templates):
    """The smallest distance from the clip to a saved sound: 99.0 when the clip is too long, has too little speech
    or there are no saved sounds."""
    if not templates or len(audio) > MAX_SECONDS * RATE:
        return NOT_COMPARABLE
    x = features(audio)
    if x is None:
        return NOT_COMPARABLE
    return min(distance(x, template) for template in templates)

def save(clips, path=None):
    """Keeps the features of these clips (never their audio) in the protected file. Clips without speech are
    skipped. Nothing is written when no clip is usable. Returns the number of sounds kept."""

    kept = [f.tolist() for f in (features(clip) for clip in clips) if f is not None]
    if not kept:
        return 0
    blob = json.dumps({"templates": kept}).encode("utf-8")
    google_auth._write_protected(Path(FILE if path is None else path), blob)
    return len(kept)

SCAN_BLOCK = RATE // 10                       # 0.1 s: the block the microphone gives
SCAN_DUE = RATE // 5                          # a check is due every 0.2 s of audio
SCAN_WINDOWS = (int(0.6 * RATE), int(0.9 * RATE), int(1.2 * RATE))   # the clips matched, the longest last
SCAN_LEVEL = 0.007                            # a window needs one 0.1 s block louder than this (rms)


class Scanner:
    """Matches the microphone during a reply against the saved sounds, on its own cadence (not after the barge-in
    detector triggers). feed(block) keeps the last 1.2 s and says when a check is due; windows() copies the clips to
    check; check(windows) is pure and safe in a worker thread; note() and take() keep the counts of one reply."""

    def __init__(self, templates):
        self.templates = list(templates)
        self.buffer = np.zeros(0, np.float32)
        self.pending = 0              # samples since the last due check
        self.cut = False              # set once the reply has been cut by a match (mode "on")
        self.checked = 0              # windows checked
        self.best = NOT_COMPARABLE
        self.matches = 0              # checks whose best window was closer than MATCH_DISTANCE

    def feed(self, block):
        """Adds a block of 16 kHz audio. True when a check is due."""
        block = np.asarray(block, np.float32).ravel()
        self.buffer = np.concatenate((self.buffer, block))[-SCAN_WINDOWS[-1]:]
        self.pending += block.size
        if self.pending < SCAN_DUE:
            return False
        self.pending %= SCAN_DUE
        return True

    def windows(self):
        """Copies of the last 0.6, 0.9 and 1.2 s that the buffer is long enough for and that hold a loud 0.1 s block."""
        out = []
        for length in SCAN_WINDOWS:
            if self.buffer.size < length:
                continue
            window = self.buffer[-length:].copy()
            blocks = window[len(window) - (length // SCAN_BLOCK) * SCAN_BLOCK:].reshape(-1, SCAN_BLOCK)
            if np.any(np.sqrt(np.mean(np.square(blocks), axis=1)) > SCAN_LEVEL):
                out.append(window)
        return out

    def check(self, windows):
        """The smallest distance from any of the windows to a saved sound. 99.0 when there is nothing to check."""
        if not windows:
            return NOT_COMPARABLE
        return min(nearest(window, self.templates) for window in windows)

    def note(self, distance, windows=1):
        """Counts one check of `windows` windows that gave this distance."""
        if windows <= 0:
            return
        self.checked += windows
        self.best = min(self.best, distance)
        if distance < MATCH_DISTANCE:
            self.matches += 1

    def take(self):
        """The counts of this reply: {"windows", "best", "matches"}, or None when nothing was checked. Resets them
        and the audio buffer."""
        result = None
        if self.checked:
            result = {"windows": self.checked, "best": self.best, "matches": self.matches}
        self.buffer = np.zeros(0, np.float32)
        self.pending = 0
        self.checked, self.best, self.matches = 0, NOT_COMPARABLE, 0
        return result


def load(path=None):
    """The saved sounds, as feature arrays. [] when the file is missing, unreadable or corrupt. Never raises."""

    path = Path(FILE if path is None else path)
    try:
        data = google_auth._read_protected(path)
        if data is None:
            return []
        stored = json.loads(data.decode("utf-8"))
        templates = []
        for raw in stored["templates"]:
            array = np.array(raw, dtype=np.float64)
            if array.ndim != 2 or array.shape[1] != COEFFICIENTS or array.shape[0] == 0 or not np.all(np.isfinite(array)):
                return []
            templates.append(array)
        return templates
    except Exception:
        return []
