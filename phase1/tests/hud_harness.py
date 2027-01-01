"""
Manual HUD harness: runs the REAL Friday server and HUD on http://127.0.0.1:8766 with a fake microphone
and a silent speaker. Not collected by pytest. Run it by hand:

    .venv\\Scripts\\python.exe tests\\hud_harness.py                 # you hear "what time is it" when you press Tap to talk
    .venv\\Scripts\\python.exe tests\\hud_harness.py --say "hello"   # another phrase
    .venv\\Scripts\\python.exe tests\\hud_harness.py --wake          # the first wake-word listen hears "Friday" (the default name)
    .venv\\Scripts\\python.exe tests\\hud_harness.py --barge --say "a longer sentence so the reply lasts"   # say the name while it talks
    .venv\\Scripts\\python.exe tests\\hud_harness.py --ollama       # use the real Ollama on this computer (Local engine)
    .venv\\Scripts\\python.exe tests\\hud_harness.py --seed-usage    # fake usage records over the last 10 days (Usage tab)

Real Kokoro and Whisper are used. Everything that would write to your data goes to a temporary folder.
The microphone and speaker are fake: no audio device is opened and nothing is played out loud.
Ollama is faked unless --ollama is given: the model list is fixed and the Local reply is a canned line,
so the harness never calls the real Ollama by default. Claude is the real Claude Code command.
"""

import argparse
import datetime as dt
import json
import os
import random
import sys
import tempfile
import threading
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

import brain        # noqa: E402
import conversations  # noqa: E402
import google_auth  # noqa: E402
import kb_embed     # noqa: E402
import kb_store     # noqa: E402
import local_chat   # noqa: E402
import memory       # noqa: E402
import server       # noqa: E402
import sounds       # noqa: E402
import speaker      # noqa: E402
import settings     # noqa: E402
import talk         # noqa: E402
import usage_log    # noqa: E402
import wake         # noqa: E402

RATE = 16000
BLOCK = RATE // 10     # 100 ms
FAKE_MODELS = [settings.DEFAULT_LOCAL_MODEL, "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"]   # what the fake Ollama has


def to_16k(samples, rate):
    """Linear resample to 16 kHz (Whisper's rate)."""
    samples = np.asarray(samples, dtype=np.float32)
    if rate == RATE:
        return samples
    n_out = int(len(samples) * RATE / rate)
    return np.interp(np.linspace(0, len(samples) - 1, n_out), np.arange(len(samples)), samples).astype(np.float32)


def silence(n):
    return np.zeros((n, 1), np.float32)


class FakeFeed:
    """Stands in for sd.InputStream(callback=...): plays the phrase in real time, then silence, until stopped."""

    def __init__(self, phrase, callback):
        self.phrase = phrase
        self.callback = callback
        self.stop_event = threading.Event()
        self.thread = None

    def start(self):
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        pos = 0
        while not self.stop_event.is_set():
            if pos < len(self.phrase):
                block = self.phrase[pos:pos + BLOCK].reshape(-1, 1)
                pos += BLOCK
                if len(block) < BLOCK:
                    block = np.pad(block, ((0, BLOCK - len(block)), (0, 0)))
            else:
                block = silence(BLOCK)
            self.callback(block, BLOCK, None, None)
            time.sleep(BLOCK / RATE)

    def stop(self):
        self.stop_event.set()

    def close(self):
        self.stop()


class FakeWakeStream:
    """Stands in for `with sd.InputStream(...) as s: s.read(n)` in the wake listener."""

    def __init__(self, wake_audio, state):
        self.wake_audio = wake_audio
        self.state = state

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n):
        time.sleep(n / RATE)                      # real time, so the wake loop does not spin
        if self.state.get("barge") and not self.state.get("barge_done") \
                and server.friday is not None and server.friday.state == "speaking":
            self.state["barge_done"] = True       # --barge: say the name while the first reply is spoken
            self.state["wake_pending"] = True
        if self.state["wake_pending"]:
            self.state["wake_pending"] = False
            self.state["wake_pos"] = 0            # the wake word starts at the next read
        pos = self.state.get("wake_pos")
        if pos is not None and pos < len(self.wake_audio):
            # served progressively: each read gives the next n samples of "Friday", as a real microphone would
            clip = np.zeros(n, np.float32)
            take = self.wake_audio[pos:pos + n]
            clip[:len(take)] = take
            self.state["wake_pos"] = pos + n
            return clip.reshape(-1, 1), False
        self.state["wake_pos"] = None
        return silence(n), False


class FakeWakeFeed:
    """The wake listener's stream (wake.MicStream opens it with a callback): the same blocks, in real time."""

    def __init__(self, wake_audio, state, callback):
        self.inner = FakeWakeStream(wake_audio, state)
        self.callback = callback
        self.stop_event = threading.Event()

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while not self.stop_event.is_set():
            block, _overflowed = self.inner.read(BLOCK)     # sleeps one block: real time
            self.callback(block, BLOCK, None, None)

    def stop(self):
        self.stop_event.set()

    def close(self):
        self.stop()


class SilentOutput:
    """Stands in for sd.OutputStream: the listening sounds are written to nothing."""

    def start(self):
        pass

    def write(self, samples):
        pass

    def stop(self):
        pass

    def close(self):
        pass


def _no_output_stream(rate, callback):
    raise RuntimeError("the harness never opens the speaker's output stream")


class FakeSoundDevice:
    """Replaces the sounddevice module used by server and wake. Speakers are silent."""

    def __init__(self, phrase, wake_audio, wake_first, barge=False):
        self.phrase = phrase
        self.state = {"wake_pending": wake_first, "barge": barge}
        self.wake_audio = wake_audio

    def InputStream(self, samplerate=None, channels=None, dtype=None, callback=None, **_):
        if callback is not None and getattr(callback, "__name__", "") != "_callback":
            return FakeFeed(self.phrase, callback)      # the Talk button
        if callback is not None:
            return FakeWakeFeed(self.wake_audio, self.state, callback)   # the wake listener (wake.MicStream)
        return FakeWakeStream(self.wake_audio, self.state)

    def OutputStream(self, samplerate=None, channels=None, dtype=None, **_):
        return SilentOutput()

    def play(self, samples, rate):
        pass

    def stop(self):
        pass

    def rec(self, *args, **kwargs):
        raise AssertionError("the harness expects wake.py to use InputStream, not sd.rec")

    def wait(self, *args, **kwargs):
        pass


# ---------------------------------------------------------------------------
# Fake Ollama (default): no network. The model list is fixed; the chat reply is a canned line.
# ---------------------------------------------------------------------------
def fake_status():
    return {"running": True, "models": list(FAKE_MODELS), "message": ""}


def fake_request(path, body=None, timeout=10):
    """Stands in for local_chat.request: unload is a no-op, a chat gets a fixed reply with token counts."""
    if path == "/models/unload":
        return {}
    if path == "/v1/chat/completions":
        model = body["model"]
        return {"choices": [{"message": {"role": "assistant", "content": f"Fake local answer from {model}. The harness has no Ollama."}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 9}}
    raise local_chat.LocalError("The harness fakes Ollama; start with --ollama to use the real one.")


def seed_usage(directory, days=10):
    """Fake usage records over the last 'days' days, in the same format usage_log.record writes."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    rng = random.Random(7)                                   # the same fake data every run
    now = dt.datetime.now()
    today = now.date()
    for back in range(days):
        day = today - dt.timedelta(days=back)
        rows = []
        for n in range(rng.randint(6, 14)):
            kind = rng.choice(["chat", "chat", "chat", "speak", "hear", "wake", "task"])
            if back == 0:                                    # today: spread over the hours so far, never the future
                hour = rng.randint(0, max(now.hour, 1))
                stamp = min(dt.datetime.combine(day, dt.time(hour=min(hour, 23), minute=rng.randint(0, 59))), now)
            else:
                stamp = dt.datetime.combine(day, dt.time(hour=8 + n % 12, minute=rng.randint(0, 59)))
            row = {"t": round(stamp.timestamp(), 3), "ts": stamp.isoformat(timespec="seconds"),
                   "provider": "claude", "model": "haiku", "kind": kind, "session": "main",
                   "tokens_in": 0, "tokens_out": 0, "audio_seconds": 0.0, "duration_ms": 900,
                   "ok": True, "error": ""}
            if kind == "chat":
                row.update(tokens_in=rng.randint(300, 2500), tokens_out=rng.randint(40, 300))
                if rng.random() < 0.1:
                    row.update(ok=False, error="503")
            elif kind == "speak":
                row.update(provider="kokoro", model="local", tokens_in=0, tokens_out=0,
                           audio_seconds=round(rng.uniform(2, 9), 2))
            elif kind == "hear":
                row.update(provider="whisper", model="local", audio_seconds=round(rng.uniform(1, 6), 2))
            elif kind == "wake":
                row.update(provider="whisper", model="local", audio_seconds=round(rng.uniform(0.5, 2), 2))
            else:
                row.update(kind="task", session="seed task",
                           tokens_in=rng.randint(800, 4000), tokens_out=rng.randint(100, 900))
            rows.append(row)
        path = directory / ("usage-%s.jsonl" % day.isoformat())
        with path.open("w", encoding="utf-8") as handle:
            for row in sorted(rows, key=lambda r: r["t"]):
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--say", default="what time is it", help="phrase the fake microphone says")
    parser.add_argument("--wake", action="store_true", help="the first wake-word listen hears the default wake name")
    parser.add_argument("--barge", action="store_true",
                        help="the fake mic says the default wake name while the first reply is being spoken "
                             "(use a longer --say so the reply lasts; expect speaking -> listening)")
    parser.add_argument("--ollama", action="store_true",
                        help="use the real Ollama on this computer for the Local engine (default: faked)")
    parser.add_argument("--seed-usage", action="store_true",
                        help="write fake usage records over the last 10 days into the temporary usage folder")
    args = parser.parse_args()

    tmp = Path(tempfile.mkdtemp(prefix="friday-harness-"))
    settings.PREFERENCES_FILE = tmp / "preferences.json"   # the harness never touches your saved preferences
    server.DATA = tmp / "data"
    server.LOG_FILE = server.DATA / "log.jsonl"
    server.OLD_PANELS = server.DATA / "hud.json"
    server.PORT = 8766
    talk.SESSION_DIR = tmp / "session"
    brain.DEFAULT_SESSION_FILE = tmp / "claude_session.json"
    local_chat.HISTORY_FILE = tmp / "local_history.json"  # the harness never writes the real Local history
    brain.get_session_messages = lambda session_id, directory=None, limit=None, offset=0: []   # no real transcripts
    brain.delete_session = lambda session_id, directory=None: None                            # nothing deleted
    conversations.DIR = tmp / "conversations"            # the harness never writes data\conversations
    google_auth.CLIENT_JSON = tmp / "google" / "google_client.json"   # the harness never reads or writes Google files
    google_auth.CLIENT_FILE = tmp / "google" / "google_client.bin"
    google_auth.TOKEN_FILE = tmp / "google" / "google_token.bin"
    memory.use_vault(tmp / "vault")
    kb_store.PATH = tmp / "memory" / "memory.db"   # the harness never writes data\\memory.db
    os.environ["FRIDAY_EMBED_MODEL"] = str(tmp / "no-model" / kb_embed.MODEL_NAME)   # no embedding model
    kb_embed.ensure_started = lambda: None          # the harness never starts a llama-server
    kb_embed.ready = lambda: False                  # and never calls port 11435
    usage_log.DIR = tmp / "usage"                       # the harness never writes to data\usage
    import mail_actions     # the harness never writes data\google_actions.bin or data\daily.json
    import daily
    mail_actions.LOG_FILE = tmp / "google" / "google_actions.bin"
    daily.STATE_FILE = tmp / "daily.json"
    server.reminders.PATH = tmp / "reminders.json"     # the harness never writes data\reminders.json
    import browsing_history     # the harness never reads your Chrome/Edge folders: one made-up profile instead
    browsing_history.USER_DATA = tmp / "chrome"
    browsing_history.EDGE_USER_DATA = tmp / "edge"
    browsing_history.TMP = tmp / "browsing_tmp"
    (browsing_history.USER_DATA / "Default").mkdir(parents=True)
    (browsing_history.USER_DATA / "Default" / "History").write_bytes(b"")
    server.webbrowser.open = lambda *a, **k: None       # do not open a browser tab

    if not args.ollama:
        local_chat.status = fake_status                 # the Local engine's model list: fixed
        local_chat.request = fake_request               # the Local engine's chat and unload: canned, no network
        settings.save_listen_language("en")             # Gemma would hear the phrase (it is not faked): use small.en

    if args.seed_usage:
        seed_usage(usage_log.DIR)
        print("Seeded fake usage records in", usage_log.DIR)

    print("Synthesizing the phrase with real Kokoro...")
    talk.download_voice_model()
    kokoro = talk.Kokoro(str(talk.MODELS / "kokoro-v1.0.onnx"), str(talk.MODELS / "voices-v1.0.bin"))
    phrase_samples, phrase_rate = kokoro.create(args.say, voice=talk.VOICE, speed=talk.SPEED, lang="en-gb")
    phrase = to_16k(phrase_samples, phrase_rate)
    wake_samples, wake_rate = kokoro.create(wake.WAKE_NAME, voice=talk.VOICE, speed=talk.SPEED, lang="en-gb")
    wake_audio = to_16k(wake_samples, wake_rate)

    fake_sd = FakeSoundDevice(phrase, wake_audio, wake_first=args.wake, barge=args.barge)
    server.sd = fake_sd
    wake.sd = fake_sd
    sounds.sd = fake_sd          # the listening sounds play to nothing
    speaker._default_open = _no_output_stream   # Friday's speech goes through sd.play, which is silent here

    print(f"Open http://127.0.0.1:{server.PORT}/#key={server.WS_TOKEN} in your browser. Press Ctrl+C to stop.")
    server.main(["--no-tray"])                         # the real startup path: builds Friday and serves the HUD (no tray in tests)


if __name__ == "__main__":
    main()
