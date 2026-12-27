"""
Friday - Phase 1: Talk to it.

Press Enter to talk, press Enter again to stop.
Your speech goes:  microphone -> Whisper (text) -> Claude Code (answer) -> Kokoro (voice)

You can also just type a message instead of talking.

Run it with:   python talk.py
"""

import logging
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
import sounddevice as sd
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro

import memory   # Phase 2: your vault of markdown files
import router   # Phase 2: instant answers without AI
import brain    # one long-lived Claude conversation
import normalizer   # the speech normaliser: numbers, units, file names, pronunciations (normalizer.py)
import settings      # preferences: engine, models, voice (no keys)
import local_chat    # the Local engine: conversation on an Ollama model on this computer
import usage_log     # 90-day log of model calls
import voice_fx      # autotune for the local voice
import wake          # the wake name, also used as an address in voice input

# ---------------------------------------------------------------------------
# Settings - change these to taste
# ---------------------------------------------------------------------------
VOICE = "bm_george"        # British male voices: bm_george, bm_lewis, bm_daniel, bm_fable
SPEED = 1.05               # 1.0 = normal speed
WHISPER_MODEL = "small.en" # "base.en" is faster, "small.en" copes better with accents
CLAUDE_MODEL = "haiku"     # Tier 2 = quick answers. Try "sonnet" for smarter, slower replies
SAMPLE_RATE = 16000        # Whisper expects 16 kHz audio

HERE = Path(__file__).parent

# Personal details live in about_me.txt, which is never uploaded to GitHub (see .gitignore).
ABOUT_ME_FILE = HERE / "about_me.txt"
ABOUT_ME = ABOUT_ME_FILE.read_text(encoding="utf-8").strip() if ABOUT_ME_FILE.exists() else ""

def system_prompt(name):
    """The assistant's instructions, with the name it answers to (the wake name)."""
    return (
        f"Your name is {name}. If earlier turns used another name, ignore that and answer as {name}. "
        f"People say '{name}' to get your attention. It is your own name, not a subject to look up. "
        "You are a personal voice assistant and a natural conversational partner. " + ABOUT_ME + " "
        "Answer first, then add detail. Your replies are read aloud, so speak in plain, brief sentences: "
        "no markdown, no lists, no headings, no emoji. "
        "Answer as fully as the question needs; there is no length limit. "
        "End with a brief offer or question only when it is useful. "
        "Use tools only when you have them and the request needs them. Never claim to have done something you did not. "
        "Do not read long code aloud: say that it is on screen. "
        "Be dry and witty, but get to the point."
    )


SYSTEM_PROMPT = system_prompt(settings.wake_name())
MODELS = HERE / "models"
SESSION_DIR = HERE / "session"   # Claude Code keeps this chat separate from your other projects
KOKORO_FILES = {
    "kokoro-v1.0.onnx": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx",
    "voices-v1.0.bin": "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin",
}


# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------
def download_voice_model():
    """Download Kokoro's model files the first time (about 350 MB)."""
    MODELS.mkdir(exist_ok=True)
    for name, url in KOKORO_FILES.items():
        path = MODELS / name
        if not path.exists():
            print(f"Downloading {name} (one-off)...")
            urllib.request.urlretrieve(url, path)


def load_whisper():
    """Load Whisper on the GPU when it really works, else on the CPU. Returns (model, "GPU" or "CPU").
    The GPU is proven by a short warm-up run; set FRIDAY_DEVICE=cpu to skip the GPU."""
    if os.environ.get("FRIDAY_DEVICE", "").lower() != "cpu":
        try:
            model = WhisperModel(WHISPER_MODEL, device="cuda", compute_type="int8_float16")
            warm_up = (0.01 * np.random.default_rng(0).standard_normal(SAMPLE_RATE)).astype(np.float32)   # 1 s of low noise
            segments, _info = model.transcribe(warm_up, language="en", beam_size=1, vad_filter=False)
            list(segments)                       # consume them: this is where the GPU really runs
            return model, "GPU"
        except Exception as error:
            logging.getLogger("friday").warning("Whisper cannot use the GPU, using the CPU: %s", error)
    return WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8"), "CPU"


def find_claude():
    """Find the Claude Code command, wherever it was installed."""
    claude = shutil.which("claude")
    if claude is None:
        sys.exit("Can't find Claude Code. Open a new terminal and check that 'claude --version' works.")
    return claude


# ---------------------------------------------------------------------------
# Ears: record and transcribe
# ---------------------------------------------------------------------------
def record():
    """Record from the microphone until Enter is pressed. Returns the audio as numbers."""
    chunks = []

    def on_audio(indata, frames, time_info, status):
        chunks.append(indata.copy())

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=on_audio):
        input("  Listening... press Enter when you're done.")

    if not chunks:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(chunks)[:, 0]


def transcribe(whisper, audio, kind="hear"):
    """Turn audio into text with Whisper. Hearing is always local. kind 'wake' marks wake-listener
    checks in the usage log; the text itself is never logged."""
    if len(audio) < SAMPLE_RATE * 0.5:   # under half a second = nothing said
        return ""
    started = time.time()
    segments, _ = whisper.transcribe(audio, language="en", beam_size=1, vad_filter=True)
    text = " ".join(segment.text for segment in segments).strip()
    usage_log.record("whisper", "local", kind, audio_seconds=len(audio) / SAMPLE_RATE,
                     duration_ms=int((time.time() - started) * 1000))
    return text


# ---------------------------------------------------------------------------
# Brain: see brain.py (one long-lived Claude Code conversation)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Voice: speak the answer
# ---------------------------------------------------------------------------
def clean_for_speech(text):
    """Strip markdown symbols so Kokoro doesn't read them out. The normaliser's markdown step runs on the raw
    text first, so identifiers (linear_model), multiplication and line-start bullets are seen before the
    whitespace is collapsed."""
    text = re.sub(r"```.*?```", " The code is on screen. ", text, flags=re.DOTALL)   # code is not read aloud
    text = normalizer._markdown(text)
    text = re.sub(r"[>|]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def voice_lang(voice):
    """Kokoro language for a voice: British for the bm_ voices, US English for the Indian hf_ voices."""
    return "en-gb" if voice.startswith("bm_") else "en-us"


def synthesize_local(kokoro, text):
    """Kokoro speaks text with the chosen voice and language, then the autotune effect when it is on.
    The text is normalised for speech first (normalizer.py); if that fails, the original is spoken.
    Returns (samples, rate). Every local utterance goes through here."""
    voice = settings.local_voice()
    try:
        spoken = normalizer.speakable(text)
    except Exception as error:
        logging.getLogger("friday").warning("speech normaliser failed; speaking the original text: %s", error)
        spoken = text
    samples, rate = kokoro.create(spoken, voice=voice, speed=SPEED * settings.speech_speed(), lang=voice_lang(voice))
    if settings.voice_effect() == "autotune":
        samples = voice_fx.autotune(samples, rate)
    return samples, rate


def speak(kokoro, text):
    """Say the text out loud, one sentence at a time so it starts talking sooner."""
    sentences = normalizer.split_sentences(clean_for_speech(text))
    for index, sentence in enumerate(sentences):
        samples, rate = synthesize_local(kokoro, sentence)
        usage_log.record("kokoro", "local", "speak", audio_seconds=len(samples) / rate)
        sd.play(samples, rate)
        sd.wait()
        if index + 1 < len(sentences):
            time.sleep(settings.sentence_pause())     # the same pause as the HUD's voice


def speak_reply(kokoro, text):
    """Speak an answer with the local voice (Kokoro)."""
    speak(kokoro, text)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def main():
    print("Starting Friday...")
    claude = find_claude()
    download_voice_model()
    SESSION_DIR.mkdir(exist_ok=True)
    claude_brain = brain.Brain(model=settings.claude_model(), system_prompt=SYSTEM_PROMPT, cwd=SESSION_DIR)
    local = local_chat.LocalChat() if settings.engine() == "local" else None
    usage_log.maybe_prune()
    print("Conversation: Local (Ollama on this computer)" if local else "Conversation: Claude")
    memory.setup()

    print("Loading voice and ears (first run downloads Whisper, give it a minute)...")
    kokoro = Kokoro(str(MODELS / "kokoro-v1.0.onnx"), str(MODELS / "voices-v1.0.bin"))
    whisper, _whisper_device = load_whisper()

    speak(kokoro, f"{settings.wake_name()} online.")
    print("Hearing: Whisper (local)")

    while True:
        typed = input("\n[Enter] to talk, or type a message ('q' to quit): ").strip()
        if typed.lower() in ("q", "quit", "exit"):
            speak(kokoro, "Shutting down.")
            claude_brain.stop()                # keeps the saved conversation for next time
            break

        if typed:
            message = typed
        else:
            audio = record()
            message = transcribe(whisper, audio)   # hearing is always local (Whisper)
            if not message:
                print("  Didn't catch that.")
                continue
            message = wake.strip_name(message)     # "Friday, what time is it" -> "what time is it"
            if not message:                         # only the name: answer Yes? and do not call a model
                speak_reply(kokoro, "Yes?")
                continue

        print(f"  You:    {message}")
        started = time.time()
        model = None
        if brain.is_close_command(message):    # "close the conversation": next question starts fresh
            claude_brain.end_conversation()
            if local:
                local.new_conversation()
            reply, tier = "Conversation closed. Next time we talk, it starts fresh.", 1
        else:
            reply = router.route(message)      # Tier 1: can the vault answer it instantly?
            tier = 1
            if reply is not None:
                model = local_chat.route_label("instant")
            else:                              # Tier 2: the Local engine on this computer, else Claude
                tier = 2
                if local is not None:
                    model = local_chat.route_label("local", settings.local_model())
                    try:
                        reply, _tokens_in, _tokens_out = local.ask(
                            message, SYSTEM_PROMPT, settings.local_model(), memory.context())
                    except local_chat.LocalError as error:
                        reply, model = str(error), None     # said aloud; no cloud call instead
                else:
                    reply = claude_brain.ask(message, memory.context())
                    model = local_chat.route_label("claude", settings.claude_model())
        secs = round(time.time() - started, 1)
        print(f"  {settings.wake_name()}: {reply}   (tier {tier}, {secs}s)")
        memory.log_request(message, reply, tier, secs, model=model)
        speak_reply(kokoro, reply)


if __name__ == "__main__":
    main()
