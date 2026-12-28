"""
First-audio benchmark for the Local path: for 5 fixed prompts, the time from sending the request to the
first sentence's Kokoro audio being ready. Today's Local path: the full reply is written first, then the
first sentence is synthesized (talk.py speak). Nothing is played.

Needs llama-server (LLAMA_SERVER_URL, default http://127.0.0.1:11434). Without it, says so and exits 0.
Writes nothing to phase1\\data: every store points at a temporary folder (isolation.py).

Run:   .venv\\Scripts\\python.exe tests\\e2e\\bench_first_audio.py
       (set FRIDAY_MODELS to the speech models folder if it is not phase1\\models)
"""

import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent.parent))
sys.path.insert(0, str(HERE))

import isolation   # noqa: E402
import local_chat  # noqa: E402

PROMPTS = [
    "What is the capital of France?",
    "Give me a fun fact about octopuses.",
    "How do I boil an egg?",
    "Why is the sky blue? Keep it short.",
    "What should I cook for dinner tonight?",
]
DEFAULT_MODELS = HERE.parents[1] / "models"


def median_ms(values):
    """The median of the timings, in milliseconds."""
    return statistics.median(values)


def models_folder():
    return Path(os.environ.get("FRIDAY_MODELS") or DEFAULT_MODELS)


def main(out=print):
    """Time the five prompts and print each time and the median. Returns the exit code."""
    status = local_chat.status()
    if not status.get("running"):
        out("llama-server is not running, so there is no Local path to time.")
        out(f"Start llama-server (LLAMA_SERVER_URL, now {local_chat.llama.BASE}) and run this again.")
        return 0

    models = models_folder()
    if not (models / "kokoro-v1.0.onnx").exists():
        out(f"Kokoro model not found in {models}. Set FRIDAY_MODELS to the models folder.")
        return 1

    import settings
    import talk
    import normalizer
    from kokoro_onnx import Kokoro

    isolation.isolate(Path(tempfile.mkdtemp(prefix="friday-bench-")))
    kokoro = Kokoro(str(models / "kokoro-v1.0.onnx"), str(models / "voices-v1.0.bin"))
    chat = local_chat.LocalChat()
    model = settings.local_model()
    timings = []
    for number, prompt in enumerate(PROMPTS, start=1):
        chat.new_conversation()
        started = time.monotonic()
        reply, _tokens_in, _tokens_out = chat.ask(prompt, talk.SYSTEM_PROMPT, model, "", name=settings.wake_name())
        sentences = normalizer.split_sentences(talk.clean_for_speech(reply))
        talk.synthesize_local(kokoro, sentences[0] if sentences else reply)
        elapsed_ms = (time.monotonic() - started) * 1000
        timings.append(elapsed_ms)
        out(f"prompt {number}: {elapsed_ms:.0f} ms")
    out(f"median: {median_ms(timings):.0f} ms over {len(timings)} prompts")
    return 0


if __name__ == "__main__":
    sys.exit(main())
