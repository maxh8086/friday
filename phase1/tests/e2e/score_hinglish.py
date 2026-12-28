"""
Score Friday's hearing on your own recordings: Gemma (hearing.py, the Hinglish path) and English Whisper
(talk.py, the fallback path), word error rate per clip and the mean for each.

Put clips in tests\\e2e\\clips\\: a 16 kHz (or any rate) mono or stereo WAV, and a same-named .txt with
exactly what was said, for example  what_time.wav  +  what_time.txt.

Run:   .venv\\Scripts\\python.exe tests\\e2e\\score_hinglish.py
"""

import sys
import tempfile
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent.parent))
sys.path.insert(0, str(HERE))

import isolation  # noqa: E402
import scoring    # noqa: E402

CLIPS = HERE / "clips"


def read_wav_16k(path):
    """A WAV file as 16 kHz mono float32 (the rate Whisper and Gemma expect)."""
    with wave.open(str(path), "rb") as wav:
        channels, width, rate = wav.getnchannels(), wav.getsampwidth(), wav.getframerate()
        raw = wav.readframes(wav.getnframes())
    if width == 2:
        samples = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    elif width == 1:
        samples = (np.frombuffer(raw, dtype=np.uint8).astype(np.float32) - 128.0) / 128.0
    elif width == 4:
        samples = np.frombuffer(raw, dtype="<i4").astype(np.float32) / 2147483648.0
    else:
        raise ValueError(f"{path.name}: unsupported sample width {width}")
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return scoring.to_16k(samples, rate)


def pairs(clips_dir):
    """(wav path, expected text) for each clip that has a same-named .txt."""
    found = []
    for wav_path in sorted(Path(clips_dir).glob("*.wav")):
        txt_path = wav_path.with_suffix(".txt")
        if txt_path.exists():
            found.append((wav_path, txt_path.read_text(encoding="utf-8").strip()))
    return found


def _no_clips(out, clips_dir):
    out(f"No clips found in {clips_dir}.")
    out("To add one: put NAME.wav (16 kHz mono or stereo WAV) and NAME.txt (exactly what was said)")
    out("in that folder, then run this command again. Example: what_time.wav + what_time.txt")


def main(clips_dir=CLIPS, out=print):
    """Print a row per clip and the mean WER for Gemma and for Whisper. Returns the exit code (0)."""
    clips_dir = Path(clips_dir)
    clips = pairs(clips_dir) if clips_dir.exists() else []
    if not clips:
        _no_clips(out, clips_dir)
        return 0

    import hearing   # loads only when there is something to score
    import talk

    isolation.isolate(Path(tempfile.mkdtemp(prefix="friday-e2e-")))
    whisper, device = talk.load_whisper()
    out(f"Whisper small.en on {device}")
    out(f"{'clip':28} {'words':>5} {'gemma':>8} {'whisper':>8}")
    gemma_scores, whisper_scores = [], []
    for wav_path, expected in clips:
        audio = read_wav_16k(wav_path)
        try:
            gemma_text = hearing.transcribe(audio)
            gemma_wer = scoring.word_error_rate(expected, gemma_text or "")
            gemma_scores.append(gemma_wer)
            gemma_cell = f"{gemma_wer:.3f}"
        except Exception:
            gemma_cell = "n/a"
        whisper_text = talk.transcribe(whisper, audio, english=True)
        whisper_wer = scoring.word_error_rate(expected, whisper_text)
        whisper_scores.append(whisper_wer)
        out(f"{wav_path.stem[:28]:28} {len(scoring.words(expected)):>5} {gemma_cell:>8} {whisper_wer:>8.3f}")
    gemma_mean = f"{sum(gemma_scores) / len(gemma_scores):.3f}" if gemma_scores else "n/a"
    out(f"{'mean WER':28} {'':>5} {gemma_mean:>8} {sum(whisper_scores) / len(whisper_scores):>8.3f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
