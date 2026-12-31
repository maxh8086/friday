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
import reminders  # reminders and timers: the HUD server keeps them, so the terminal only says so (reminders.py)
import medicines  # medicines: the HUD server keeps them and asks; the terminal only says so (medicines.py)
import brain    # one long-lived Claude conversation
import askclaude     # the shared grounding sentence (askclaude.GROUNDING)
import conversations    # the shared conversation store (instant replies are stored here)
import normalizer   # the speech normaliser: numbers, units, file names, pronunciations (normalizer.py)
import settings      # preferences: engine, models, voice (no keys)
import local_chat    # the Local engine: conversation on an Ollama model on this computer
import usage_log     # 90-day log of model calls
import voice_fx      # autotune for the local voice
import wake          # the wake name, also used as an address in voice input
import hearing       # Hinglish: Gemma (Ollama) hears speech while listening is English and Hindi (hearing.py)
import hindi         # Devanagari speech: the phonemes Kokoro speaks (hindi.py)

# ---------------------------------------------------------------------------
# Settings - change these to taste
# ---------------------------------------------------------------------------
VOICE = "bm_george"        # British male voices: bm_george, bm_lewis, bm_daniel, bm_fable
SPEED = 1.05               # 1.0 = normal speed
WHISPER_MODEL = "small.en" # the English model: base.en is faster, small.en copes better with accents
CLAUDE_MODEL = "haiku"     # Tier 2 = quick answers. Try "sonnet" for smarter, slower replies
SAMPLE_RATE = 16000        # Whisper expects 16 kHz audio

HERE = Path(__file__).parent

# Personal details live in about_me.txt, which is never uploaded to GitHub (see .gitignore).
ABOUT_ME_FILE = HERE / "about_me.txt"
ABOUT_ME = ABOUT_ME_FILE.read_text(encoding="utf-8").strip() if ABOUT_ME_FILE.exists() else ""

def system_prompt(name, owner=""):
    """The assistant's instructions, with the name it answers to (the wake name) and the name of the person it
    talks with (owner: "" leaves that sentence out)."""
    owner_line = (f"The person you are talking with is called {owner}. Say so when asked, "
                  "even if an earlier reply said you did not know it. ") if owner else ""
    return (
        f"Your name is {name}. If earlier turns used another name, ignore that and answer as {name}. "
        f"People say '{name}' to get your attention. It is your own name, not a subject to look up. "
        + owner_line +
        "You are a personal voice assistant and a natural conversational partner. " + ABOUT_ME + " "
        "Answer first, then add detail. Your replies are read aloud, so speak in plain, brief sentences: "
        "no markdown, no lists, no headings, no emoji. "
        "Answer as fully as the question needs; there is no length limit. "
        "End with a brief offer or question only when it is useful. "
        "Use tools only when you have them and the request needs them. Never claim to have done something you did not. "
        + askclaude.GROUNDING +
        "Do not read long code aloud: say that it is on screen. "
        "When you answer in Hindi or Hinglish, always write the Hindi words in Devanagari script (देवनागरी), "
        "never in English letters, even if earlier replies or the request used English letters. "
        "Keep technical words, names and code in English letters. "
        "For example: 'sklearn एक Python library है।' "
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
    """Load the English Whisper model (small.en) on the GPU when it really works, else on the CPU.
    Returns (model, "GPU" or "CPU"). The GPU is proven by a short warm-up run; set FRIDAY_DEVICE=cpu to skip
    the GPU. Only this model is loaded: Hinglish is heard by Gemma (hearing.py), with this model as fallback."""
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


def transcribe(whisper, audio, kind="hear", english=False):
    """Turn audio into text. Hearing is always local. kind 'wake' marks wake-listener checks in the usage log;
    the text itself is never logged.
    With listening set to English and Hindi, a request is heard by Gemma (hearing.py): '' when the clip has no
    speech, otherwise Gemma's Hinglish text. When Gemma cannot hear it, and for wake checks and English-only
    listening, the English Whisper model (small.en) hears it. english=True always uses small.en (the self test)."""
    if len(audio) < SAMPLE_RATE * 0.5:   # under half a second = nothing said
        return ""
    started = time.time()
    if not english and kind != "wake" and settings.listen_language() == "en+hi":
        text = hearing.transcribe(audio)
        if text is not None:
            _record_hearing(kind, audio, started)
            return text
    extra = {"hotwords": wake.name()} if kind == "wake" else {}   # a softly said wake name: Whisper is told to expect it
    segments, _ = whisper.transcribe(audio, language="en", beam_size=1, vad_filter=True, **extra)
    text = " ".join(segment.text for segment in segments).strip()
    _record_hearing(kind, audio, started)
    return text


def _record_hearing(kind, audio, started):
    usage_log.record("whisper", "local", kind, audio_seconds=len(audio) / SAMPLE_RATE,
                     duration_ms=int((time.time() - started) * 1000))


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
    if re.search(r"[\u0900-\u097F]", spoken):
        # Hindi (Devanagari): the phonemes misaki's Hindi rules give (hindi.py), spoken as phonemes
        phonemes = hindi.phonemes(spoken)
        samples, rate = kokoro.create(phonemes, voice=voice, speed=SPEED * settings.speech_speed(),
                                      lang=voice_lang(voice), is_phonemes=True)
    else:
        samples, rate = kokoro.create(spoken, voice=voice, speed=SPEED * settings.speech_speed(), lang=voice_lang(voice))
    if settings.voice_effect() == "autotune":
        samples = voice_fx.autotune(samples, rate)
    return samples, rate


def speak(kokoro, text):
    """Say the text out loud, one sentence at a time so it starts talking sooner."""
    sentences = normalizer.split_sentences(clean_for_speech(text))
    for index, sentence in enumerate(sentences):
        started = time.monotonic()
        samples, rate = synthesize_local(kokoro, sentence)
        usage_log.record("kokoro", "local", "speak", audio_seconds=len(samples) / rate,
                         duration_ms=int((time.monotonic() - started) * 1000))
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
def reminder_reply(message):
    """A reminder request in the terminal: the HUD server keeps the reminders, so this only says so."""
    return "Reminders work in the HUD." if reminders.is_request(message) else None


def medicine_reply(message):
    """A medicine sentence in the terminal: the HUD server keeps the medicines and asks, so this only says so."""
    return "Medicines work in the HUD." if medicines.is_request(message) else None


def main():
    print("Starting Friday...")
    if settings.is_personal():               # Claude Code is needed only on a personal computer
        find_claude()
    download_voice_model()
    SESSION_DIR.mkdir(exist_ok=True)
    brain.import_first_start(local_history_file=local_chat.HISTORY_FILE)   # first start only: old Claude session and Local history
    try:
        brain.sweep_store()                    # archive and delete old conversations (the server also does this hourly)
    except Exception as error:
        print("Conversation sweep failed, carrying on:", error)
    owner = settings.call_name()             # the name Friday calls you: Local gets it whole, cloud engines the first word
    cloud_prompt = system_prompt(settings.wake_name(), owner.split()[0] if owner else "")
    local_prompt = system_prompt(settings.wake_name(), owner)
    claude_brain = brain.Brain(model=settings.claude_model(), system_prompt=cloud_prompt, cwd=SESSION_DIR)
    import chatgpt   # the ChatGPT engine (chatgpt.py): the user's plan through Codex, chat only
    local = local_chat.LocalChat() if settings.engine() == "local" else None
    chatgpt_brain = chatgpt.ChatGPT(system_prompt=cloud_prompt) if settings.is_personal() and settings.engine() == "chatgpt" else None
    usage_log.maybe_prune()
    print("Conversation: Local (llama-server on this computer)" if local else
          "Conversation: ChatGPT (chat only)" if chatgpt_brain else "Conversation: Claude")
    memory.setup()

    print("Loading voice and ears (first run downloads Whisper, give it a minute)...")
    kokoro = Kokoro(str(MODELS / "kokoro-v1.0.onnx"), str(MODELS / "voices-v1.0.bin"))
    whisper, _whisper_device = load_whisper()
    hearing.preload()                          # Gemma for Hinglish, loading in the background

    speak(kokoro, f"{settings.wake_name()} online.")
    print("Hearing: Whisper (local)")

    while True:
        typed = input("\n[Enter] to talk, or type a message ('q' to quit): ").strip()
        if typed.lower() in ("q", "quit", "exit"):
            speak(kokoro, "Shutting down.")
            claude_brain.stop()                # keeps the saved conversation for next time
            if chatgpt_brain is not None:
                chatgpt_brain.stop()
            break

        if typed:
            message = typed
        else:
            hearing.preload()                      # Gemma reloads while you speak, if Ollama unloaded it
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
        if reminder_reply(message) is not None:   # reminders are kept by the HUD server only: no model call
            reply, tier = reminder_reply(message), 1
        elif medicine_reply(message) is not None:  # medicines too: the HUD keeps and asks them; no model call
            reply, tier = medicine_reply(message), 1
        elif brain.is_close_command(message):    # "close the conversation": next question starts fresh
            claude_brain.end_conversation()    # one new conversation; the store is shared by both engines
            if chatgpt_brain is not None:
                chatgpt_brain.end_conversation()
            reply, tier = "Conversation closed. Next time we talk, it starts fresh.", 1
        else:
            reply = router.route(message)      # Tier 1: can the vault answer it instantly?
            tier = 1
            if reply is not None:
                model = local_chat.route_label("instant")
                conversations.exchange(message, reply, "instant", model or "")   # the engines store their own turns; this one does not
            else:                              # Tier 2: the Local engine on this computer, else Claude
                tier = 2
                if local is not None:
                    model = local_chat.route_label("local", settings.local_model())
                    try:
                        reply, _tokens_in, _tokens_out = local.ask(
                            message, local_prompt, settings.local_model(), memory.context(),
                            name=settings.wake_name())
                    except local_chat.LocalError as error:
                        reply, model = str(error), None     # said aloud; no cloud call instead
                elif chatgpt_brain is not None:
                    reply = chatgpt_brain.ask(message, memory.context())
                    model = local_chat.route_label("chatgpt")
                else:
                    reply = claude_brain.ask(message, memory.context())   # off text on a work computer
                    model = local_chat.route_label("claude", settings.claude_model()) if settings.is_personal() else None
        secs = round(time.time() - started, 1)
        print(f"  {settings.wake_name()}: {reply}   (tier {tier}, {secs}s)")
        memory.log_request(message, reply, tier, secs, model=model)
        speak_reply(kokoro, reply)


if __name__ == "__main__":
    main()
