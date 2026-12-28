"""
Scoring for the end-to-end voice tests: word error rate (WER) and 16 kHz resampling.

Pure: no models, no audio device, no network. Words are lower-cased, punctuation is removed, and
Devanagari letters and marks are kept, so Hinglish text compares word by word.
"""

import re

import numpy as np

RATE = 16000
_DROP = re.compile(r"[^\w\s\u0900-\u097F]|_")   # punctuation out; letters, digits, Devanagari kept


def words(text):
    """The words of a text, lower-cased, with punctuation removed."""
    return _DROP.sub("", (text or "").lower()).split()


def word_error_rate(expected, heard):
    """Word-level edit distance (substitutions, insertions, deletions) divided by the expected word count.
    0.0 is a perfect match; nothing heard is 1.0. Refuses an empty expected text."""
    reference = words(expected)
    if not reference:
        raise ValueError("expected text has no words")
    hypothesis = words(heard)
    previous = list(range(len(hypothesis) + 1))
    for i, ref_word in enumerate(reference, start=1):
        current = [i]
        for j, hyp_word in enumerate(hypothesis, start=1):
            cost = 0 if ref_word == hyp_word else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1] / len(reference)


def to_16k(samples, rate):
    """Linear resample of mono audio to 16 kHz (Whisper's rate). Returns float32."""
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    if rate == RATE:
        return samples
    n_out = int(len(samples) * RATE / rate)
    return np.interp(np.linspace(0, len(samples) - 1, n_out), np.arange(len(samples)), samples).astype(np.float32)
