"""
Saves the sound shape of the owner's stop word (stopword.py), so a reply can be cut by saying it with the
transcript wrong. Only the features are kept, never the audio: the file is protected with Windows DPAPI.

    .venv\\Scripts\\python.exe tools\\make_stop_sounds.py say1.wav say2.wav say3.wav
    .venv\\Scripts\\python.exe tools\\make_stop_sounds.py say1.wav --out C:\\some\\folder\\stop_sounds.bin

Each WAV must be 16 kHz, mono, 16-bit. Prints how many sounds were kept. Exits 1 when none was kept.
"""

import argparse
import sys
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import stopword  # noqa: E402


def read_wav(path):
    """The samples of a 16 kHz mono 16-bit WAV as float32 in -1..1. Raises ValueError for any other format."""
    with wave.open(str(path), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 2 or wav.getframerate() != stopword.RATE:
            raise ValueError("needs 16 kHz mono 16-bit")
        raw = wav.readframes(wav.getnframes())
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Save the sound shape of the stop word from WAV recordings.")
    parser.add_argument("wav", nargs="+", help="WAV files: 16 kHz, mono, 16-bit")
    parser.add_argument("--out", default=None, help=f"where to save (default: {stopword.FILE})")
    args = parser.parse_args(argv)

    clips = []
    for name in args.wav:
        try:
            clips.append(read_wav(name))
        except (OSError, EOFError, wave.Error, ValueError) as error:
            print(f"Skipped {Path(name).name}: {error}", file=sys.stderr)
    kept = stopword.save(clips, args.out)
    print(kept)
    return 0 if kept else 1


if __name__ == "__main__":
    sys.exit(main())
