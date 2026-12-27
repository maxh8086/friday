"""
Wake word: while Jarvis is idle, it listens in short clips and waits for the single word "Jarvis".

It uses the Whisper model that is already loaded for talking, so no extra model is needed.
No speaker check is done: anyone who says the word wakes Jarvis. "Hey Jarvis" also counts.
"""

import re

import numpy as np
import sounddevice as sd

ENABLED = True            # set to False to turn the wake word off
WAKE_WORD = "jarvis"
CLIP_SECONDS = 2.0        # length of each listening clip
OVERLAP_SECONDS = 0.5     # audio from the end of the last clip kept at the start of the next one
SPEECH_RMS = 0.01         # clips quieter than this are skipped (no Whisper call)


def heard_wake_word(text: str) -> bool:
    return re.search(rf"\b{WAKE_WORD}\b", text or "", re.IGNORECASE) is not None


def has_speech(audio) -> bool:
    if audio is None or len(audio) == 0:
        return False
    return float(np.sqrt(np.mean(np.square(audio)))) > SPEECH_RMS


def record_clip(seconds: float, samplerate: int):
    audio = sd.rec(int(seconds * samplerate), samplerate=samplerate, channels=1, dtype="float32")
    sd.wait()
    return audio[:, 0]
