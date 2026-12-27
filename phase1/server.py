"""
Friday HUD server.

Serves the HUD in your browser and connects it to the voice loop:
    browser button -> microphone -> Whisper -> Claude (or Ollama on this computer) -> Kokoro -> speakers
and streams Friday's state (idle / listening / working / speaking) back to the orb.

Start it with run_hud.ps1. It opens http://localhost:8765 for you.
"""

import asyncio
import collections
import json
import logging
import re
import socket
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import numpy as np
import sounddevice as sd
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse

import memory   # Phase 2: your vault of markdown files
import normalizer   # the speech normaliser and the sentence splitter for speech (normalizer.py)
import router   # Phase 2: instant answers without AI
import talk     # the ears, brain and voice from Phase 1
import brain    # one long-lived Claude conversation
import wake     # the wake word: hears 'Friday' while idle
import settings # preferences: engine, models, voice (no keys)
import usage_log     # 90-day log of model calls (tokens, audio seconds, errors)
import sessions      # live list of conversations, tasks and the local voice (Sessions tab)
import research      # "research <topic>": local models search the web in the background (research.py)
import local_chat    # the Local engine: conversation on an Ollama model on this computer (local_chat.py)
import websearch     # automatic web search: the ask-first question, yes/no words, search limits (websearch.py)
import bargein       # talking over Friday while it speaks: the voice detector and the sorting of what was said

HERE = Path(__file__).parent
HUD_PAGE = HERE / "hud" / "index.html"
DATA = HERE / "data"
LOG_FILE = DATA / "log.jsonl"      # one line per request: the HUD's vitals come from here
OLD_PANELS = DATA / "hud.json"     # Phase 1's panel file; its to-do list moves into the vault once
PORT = 8765


def origin_allowed(origin):
    """True for the HUD's own pages. Built from PORT at each call, so a changed PORT (tests) is honoured."""
    return origin in {f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}"}
BUSY_NOTICE = "Still working on the last request."
SILENCE_SECONDS = 1.5        # listening ends after this much quiet, once you have spoken
NO_SPEECH_SECONDS = 8.0      # listening gives up if nothing is heard for this long
MAX_LISTEN_SECONDS = 30.0    # listening never runs longer than this
NO_AUDIO_SECONDS = 5.0       # no audio blocks from the microphone for this long: it is dead
FOLLOWUP_SECONDS = 8.0       # after a voice reply, the follow-up window closes after this much silence
FOLLOWUP_DELAY_SECONDS = 0.4 # the window opens this long after the reply ends, so Friday does not hear its own voice
FOLLOWUP_MIN_WORDS = 2       # in a follow-up, a shorter transcript that is not a command is noise
CLOSING_PHRASES = ("stop", "thanks", "thank you", "that's all", "thats all", "never mind", "nevermind",
                   "no", "bye")
OLLAMA_SECONDS = 60.0        # how often Ollama (its running state and chat models) is checked
TEST_PHRASE = "Testing one two three"   # the Test button speaks this with Kokoro and hears it back with Whisper
HOLD_SECONDS = 25.0          # a barge-in hold releases itself after this long, if nothing else releases it
TAIL_SECONDS = 0.2           # the phase is "tail" this long after the sound stops
LEVEL_WINDOW_SECONDS = 0.6   # the echo level is the loudest 0.1 s played in this window
log = logging.getLogger("friday")   # the console and friday.log; never logs what was said


def is_closing(text):
    """True when the words are just a closing phrase ("stop", "thanks", "that's all"), with or without the name."""
    core = wake.strip_name(text or "").lower().replace("\u2019", "'")
    core = " ".join(re.sub(r"[^a-z' ]", " ", core).split())
    return core in CLOSING_PHRASES


def resample_to_16k(samples, rate):
    """Linear resample to Whisper's 16 kHz."""
    samples = np.asarray(samples, dtype=np.float32)
    if rate == talk.SAMPLE_RATE:
        return samples
    n_out = int(len(samples) * talk.SAMPLE_RATE / rate)
    return np.interp(np.linspace(0, len(samples) - 1, n_out), np.arange(len(samples)), samples).astype(np.float32)


# ---------------------------------------------------------------------------
# Friday: holds the models and the current state
# ---------------------------------------------------------------------------
class Friday:
    def __init__(self):
        self.clients = set()
        self.loop = None
        self.state = "idle"
        self.model = settings.claude_model()     # Claude Haiku or Sonnet, as saved
        self.busy = False
        self.stream = None
        self.wake_recording = False   # True while the wake listener holds the microphone
        self.talk_requested = False   # True while a Talk press (or Test) waits for the microphone; the wake listener steps aside
        self.wake_task = None
        self.chunks = []
        self.mic_level = 0.0
        self.stop_speaking = False
        self.speaking_text = ""    # what is being spoken now: the wake listener ignores the name when it is in it
        self.history = []          # transcript lines for browsers that connect later
        self.claude_down = False   # True when the last Claude request failed
        self.ollama_info = {"running": False, "models": [], "message": "Ollama is not checked yet"}
        self.listen_samples = 0    # frames received in this listen
        self.quiet_samples = 0     # frames received since the last speech
        self.peak = 0.0            # loudest block so far in this listen
        self.heard_speech = False
        self.end_reason = None     # why listening ends: silence, nothing, limit, or None while going on
        self.last_audio = 0.0      # time.monotonic() of the last audio block
        self.follow_up_round = False   # set just before a follow-up window opens; start_listening takes it
        self.listen_follow = False     # True while the current listen is a follow-up window
        self.hold = threading.Event()  # set by a barge-in: the speak thread stops the sound and waits
        self.speech_pool = ThreadPoolExecutor(max_workers=1)   # makes the next sentence while this one plays
        self.barge = bargein.BargeDetector(talk.SAMPLE_RATE, self.phase, self.ref, self.hold.set)
        self.false_alarms = 0          # barge-in captures ignored during this reply
        self.interrupt_pending = False # a yes, no or request that talked over the reply is being answered
        self.current_sentence = ""     # the sentence being spoken, and the one before it (barge-in echo check)
        self.previous_sentence = ""
        self._playing = False          # True while a sentence is sounding
        self._tail_started = float("-inf")
        self._levels = collections.deque()   # (time, level) of the sound played, for ref()

        self.claude = talk.find_claude()
        talk.download_voice_model()
        talk.SESSION_DIR.mkdir(exist_ok=True)
        self.brain = brain.Brain(model=self.model, system_prompt=talk.system_prompt(wake.name()), cwd=talk.SESSION_DIR,
                                 web_mode=settings.web_search())
        self.asks = websearch.Asks()                # the open "Should I search the web?" question, if any
        usage_log.maybe_prune()                    # keep 90 days of usage records
        self.sessions = sessions.Registry()        # Sessions tab: fed by usage records and task start/finish
        usage_log.add_listener(self.sessions.on_usage)
        self.announcements = []      # (name, text, ok, speak, model) waiting to be spoken; speak is None for tasks
        self.last_question = ""      # the most recent request, for "research this"
        self.local_chat = None       # the Local engine's conversation, made on first use
        self.task_counter = 0
        self.announce_task = None
        DATA.mkdir(exist_ok=True)
        old = json.loads(OLD_PANELS.read_text(encoding="utf-8")).get("directives") if OLD_PANELS.exists() else None
        memory.setup(old)
        print("Loading voice and ears...")
        self.kokoro = talk.Kokoro(str(talk.MODELS / "kokoro-v1.0.onnx"), str(talk.MODELS / "voices-v1.0.bin"))
        self.whisper, self.whisper_device = talk.load_whisper()     # "GPU" when it works, else "CPU"

    # ----- talking to the browser -------------------------------------------
    async def send(self, message):
        for ws in list(self.clients):
            try:
                await ws.send_json(message)
            except Exception:
                self.clients.discard(ws)

    def send_from_thread(self, message):
        """Worker threads (speech) use this to reach the browser."""
        asyncio.run_coroutine_threadsafe(self.send(message), self.loop)

    async def set_state(self, state):
        if state != self.state:
            log.info("state: %s -> %s", self.state, state)
        self.state = state
        await self.send({"type": "state", "state": state})

    def _safe(self, error):
        """The error text for logs and toasts. Nothing secret is kept in this app."""
        return str(error)

    async def say_line(self, who, text, secs=None, tier=None, model=None, ask_id=None):
        line = {"type": "transcript", "who": who, "text": text}
        if secs is not None:
            line["secs"] = secs
        if tier is not None:
            line["tier"] = tier
        if model:
            line["model"] = model                  # which engine and model answered, e.g. "Claude Haiku"
        if ask_id is not None:
            line["ask_id"] = ask_id                # the Yes and No buttons on this line answer that question
        self.history = (self.history + [line])[-30:]
        await self.send(line)

    # ----- ears ---------------------------------------------------------------
    def _on_audio(self, indata, frames, time_info, status):
        """Runs for each block from the microphone. Works out when you have stopped talking, by audio length."""
        if self.end_reason:
            return
        self.chunks.append(indata.copy())
        self.last_audio = time.monotonic()
        level = float(np.sqrt(np.mean(indata ** 2)))
        self.mic_level = level
        self.peak = max(self.peak, level)
        self.listen_samples += frames
        threshold = max(wake.SPEECH_RMS, 0.15 * self.peak)   # quiet rooms and noisy rooms both work
        if level >= threshold:
            self.heard_speech = True
            self.quiet_samples = 0
        else:
            self.quiet_samples += frames
        total = self.listen_samples / talk.SAMPLE_RATE
        quiet = self.quiet_samples / talk.SAMPLE_RATE
        if self.heard_speech and quiet >= SILENCE_SECONDS:
            self.end_reason = "silence"
        elif not self.heard_speech and total >= (FOLLOWUP_SECONDS if self.listen_follow else NO_SPEECH_SECONDS):
            self.end_reason = "nothing"
        elif total >= MAX_LISTEN_SECONDS:
            self.end_reason = "limit"

    async def _open_microphone(self):
        """Open the microphone for a Talk press. Returns False when listening cannot start.
        talk_requested tells the wake listener to step aside, so the wait below is short."""
        self.talk_requested = True
        try:
            while self.wake_recording:
                await asyncio.sleep(0.05)
            if self.busy:
                await self.send({"type": "toast", "text": BUSY_NOTICE})
                return False
            if self.stream:
                return False
            self.chunks = []
            self.listen_samples = 0
            self.quiet_samples = 0
            self.peak = 0.0
            self.heard_speech = False
            self.end_reason = None
            self.last_audio = time.monotonic()
            try:
                self.stream = sd.InputStream(samplerate=talk.SAMPLE_RATE, channels=1,
                                             dtype="float32", callback=self._on_audio)
                self.stream.start()
                return True
            except Exception as error:
                self.stream = None
                await self.send({"type": "toast", "text": f"Microphone problem: {error}"})
                await self.set_state("error")
                await asyncio.sleep(2)
                await self.set_state("idle")
                return False
        finally:
            self.talk_requested = False           # the stream is open (or failed): the wake listener may run again

    async def start_listening(self):
        follow = self.follow_up_round          # read before any await: this round is the follow-up window
        self.follow_up_round = False
        self.listen_follow = follow
        if not await self._open_microphone():
            return
        await self.send({"type": "listen_kind", "follow_up": follow})
        await self.set_state("listening")
        stream = self.stream
        reason = None
        while self.stream is stream and self.end_reason is None:   # feed the orb your voice level
            if time.monotonic() - self.last_audio > NO_AUDIO_SECONDS:
                reason = "dead microphone"
                break
            await self.send({"type": "level", "value": min(1.0, self.mic_level * 14)})
            await asyncio.sleep(0.06)
        if self.stream is not stream:
            return                                # the Talk button ended it; stop_listening already ran
        reason = reason or self.end_reason
        log.info("listening ended: %s", reason)
        if reason == "dead microphone":
            await self.send({"type": "toast", "text": "The microphone is not sending any audio"})
            await self.stop_listening(cancel=True)
        elif reason == "nothing" and follow:
            await self.stop_listening(cancel=True)            # the window just closes: no toast, no model
        elif reason == "nothing":
            await self.send({"type": "toast", "text": "Didn't hear anything"})
            await self.stop_listening(cancel=True)
        else:                                     # "silence" or "limit": send what was heard
            await self.stop_listening()

    async def stop_listening(self, cancel=False):
        if not self.stream:
            return
        self.stream.stop()
        self.stream.close()
        self.stream = None
        if cancel:
            await self.set_state("idle")
            return
        audio = np.concatenate(self.chunks)[:, 0] if self.chunks else np.zeros(0, np.float32)
        self.busy = True
        try:
            await self.set_state("working")
            text = await self.hear(audio)
        except Exception as error:
            log.error("Hearing failed: %s", self._safe(error))
            await self.send({"type": "toast", "text": f"Error: {self._safe(error)}"})
            await self.set_state("error")
            await asyncio.sleep(1)
            await self.set_state("idle")
            return
        finally:
            self.busy = False
        if self.listen_follow:
            await self._followup_heard(text)
            return
        if not text:
            await self.send({"type": "toast", "text": "Didn't catch that"})
            await self.set_state("idle")
            return
        await self.handle(text, source="voice")

    async def _followup_heard(self, text):
        """A follow-up window heard something. Silence or a closing phrase ends the window with no model call;
        a one-word transcript that is not a command is noise; anything else is a normal request."""
        if not text or not text.strip():
            await self.set_state("idle")                         # nothing said: the window closes silently
            return
        if self.asks.current() is not None and websearch.answer_kind(wake.strip_name(text)):
            await self.handle(text, source="voice")              # "yes" / "no" to the open search question
            return
        if is_closing(text):
            await self.say_line("you", text)
            await self.set_state("idle")
            return
        request = wake.strip_name(text)
        command = brain.is_close_command(request) or brain.parse_background_command(request)
        if len(request.split()) < FOLLOWUP_MIN_WORDS and not command:
            await self.set_state("idle")                         # noise: ignored, nothing shown
            return
        await self.handle(text, source="voice")

    async def _open_follow_up(self):
        """After a voice reply has been spoken: wait a moment, then listen for a follow-up without the wake word.
        Not when the reply was stopped (barge-in by name, or cancel), and not when something else has the microphone."""
        await asyncio.sleep(FOLLOWUP_DELAY_SECONDS)
        if (self.stream is not None or self.busy or self.state != "idle" or self.talk_requested or self.stop_speaking
                or self.interrupt_pending or self.hold.is_set()):
            return
        self.follow_up_round = True
        await self._start_listening_soon()

    def _wake_must_yield(self):
        """True when the wake listener must let go of the microphone: Talk, a live listen, a request
        being handled (not while speaking, which is when barge-in is wanted), or the listener is off."""
        if not wake.ENABLED or self.talk_requested or self.stream is not None:
            return True
        if self.state not in ("idle", "speaking"):
            return True
        if self.announcements and self.state == "idle" and not self.busy:
            return True                       # a finished task waits to be said: announce_loop gets its turn
        return self.busy and self.state != "speaking"

    async def _wait_until_idle(self, timeout=5.0):
        """Wait until the reply that was speaking has finished (busy False, state idle), or the timeout."""
        waited = 0.0
        while (self.busy or self.state != "idle") and waited < timeout:
            await asyncio.sleep(0.05)
            waited += 0.05

    async def _start_listening_soon(self):
        """Start a listening round without waiting for it: the round (listen, handle, speak) runs on
        as its own task, so the wake listener keeps going. Returns once the microphone is taken,
        or the start was refused, so the wake listener never reopens the microphone meanwhile."""
        task = asyncio.create_task(self.start_listening())
        self._listen_task = task                  # keeps a reference until the round ends

        def report_failure(done):
            if not done.cancelled() and done.exception():
                log.error("Listening failed: %s", self._safe(done.exception()))
        task.add_done_callback(report_failure)
        while not task.done() and self.stream is None:
            await asyncio.sleep(0.02)

    async def wake_loop(self):
        """Always listening for the wake name, while idle and while speaking. Continuous: utterances are
        found by the detector, so a name is never cut at a boundary. Hearing the name starts listening;
        hearing it while speaking stops the speech first (barge-in)."""
        detector = wake.UtteranceDetector(talk.SAMPLE_RATE)
        while True:
            try:
                if self._wake_must_yield():
                    detector = wake.UtteranceDetector(talk.SAMPLE_RATE)
                    await asyncio.sleep(0.3)
                    continue
                switch = settings.talk_interrupt()        # read once per pass
                ear = bargein.Ear(detector, self.barge,
                                  lambda: switch and self.state == "speaking" and self.false_alarms < 2)
                self.wake_recording = True
                try:
                    utterance = await asyncio.to_thread(
                        wake.listen_for_utterance, talk.SAMPLE_RATE, self._wake_must_yield, ear)
                except Exception as error:               # no microphone: keep the HUD working
                    self.hold.clear()
                    self.barge.abort()
                    log.warning("Wake word off for now: %s", self._safe(error))
                    await asyncio.sleep(5)
                    continue
                finally:
                    self.wake_recording = False
                if utterance is None or self._wake_must_yield():
                    self.hold.clear()                     # stopped or yielded: any barge-in is dropped
                    self.barge.abort()
                    continue                              # stopped: the next pass checks again
                if ear.barged:
                    await self._handle_barge(utterance, self.barge.capture_gen)   # the aborts count when it was triggered
                    continue
                text = await asyncio.to_thread(talk.transcribe, self.whisper, utterance, "wake")   # local Whisper, logged as a wake check
                matched = wake.heard_wake_word(text)
                await self.send({"type": "wake_heard", "text": (text or "")[:60], "matched": matched})
                if not matched:
                    level = float(np.sqrt(np.mean(np.square(utterance))))
                    log.info("wake check: speech, no match (level %.3f)", level)
                    continue
                if self.state == "speaking":
                    if self.speaking_text and wake.heard_wake_word(self.speaking_text):
                        continue                          # its own reply says the name: do not interrupt itself
                    log.info("wake word heard while speaking")
                    self.stop_speaking = True
                    sd.stop()
                    await self._wait_until_idle()
                else:
                    log.info("wake word heard")
                if self.state == "idle" and not self.busy:
                    detector = wake.UtteranceDetector(talk.SAMPLE_RATE)
                    await self._start_listening_soon()    # the round runs on; this loop keeps listening
            except asyncio.CancelledError:
                self.hold.clear()                        # a barge-in in progress must not leave the speech silent
                self.barge.abort()
                raise
            except Exception as error:                   # one bad pass must not stop the wake word
                self.hold.clear()
                self.barge.abort()
                self.wake_recording = False
                log.error("Wake loop error, carrying on: %s", self._safe(error))
                await asyncio.sleep(1)

    async def _handle_barge(self, utterance, gen):
        """Someone talked over the reply. What they said is sorted by bargein.classify: ignored (the reply goes on),
        a stop, the name alone, a yes or no to an open question, or a request (the reply stops, then it is answered).
        Nothing heard is logged."""
        text = await asyncio.to_thread(talk.transcribe, self.whisper, utterance)
        if self.barge.aborts != gen:
            self.hold.clear()                             # cancelled while it was heard: dropped
            return
        spoken, echo = self.recent_spoken(), self.barge.trigger_phase == "playing"
        kind = bargein.classify(text, spoken, self.asks.current() is not None, echo)
        core = bargein.request_text(text, spoken, echo)   # the request alone: no reply echo, no greeting, no name
        if kind == "ignore":
            self.barge.reject()
            self.false_alarms += 1
            self.hold.clear()
            return
        if kind == "stop":
            self.stop_speaking = True
            self.hold.clear()
            sd.stop()
            await self.say_line("you", core)
            ask = self.asks.current()
            if ask is not None and self.asks.expire(ask["id"]) is not None:
                await self.send({"type": "web_question_end", "id": ask["id"]})
            return
        if kind == "name":
            self.stop_speaking = True
            self.hold.clear()
            sd.stop()
            await self._wait_until_idle()
            if self.state == "idle" and not self.busy:
                await self._start_listening_soon()
            return
        # yes_no or request: the reply stops; the words are answered once the reply has ended
        self.interrupt_pending = True
        self.stop_speaking = True
        self.hold.clear()
        sd.stop()
        asyncio.create_task(self._answer_interrupt(core))

    async def _answer_interrupt(self, core):
        try:
            await self._wait_until_idle(timeout=10.0)
            await self.handle(core, source="voice")
        finally:
            self.interrupt_pending = False

    # ----- engine and models ---------------------------------------------------
    async def refresh_ollama(self):
        """Ask Ollama (on this computer) which chat models it has. Runs in a worker thread."""
        self.ollama_info = await asyncio.to_thread(local_chat.status)

    def engine_fields(self):
        """The engine, the Claude and Local models, and Ollama's state. Sent in hello and engine messages."""
        return {"engine": settings.engine(), "claude_model": self.model, "local_model": settings.local_model(),
                "ollama": self.ollama_info}

    def engine_message(self):
        return {"type": "engine", **self.engine_fields()}

    async def broadcast_engine(self, refresh=False):
        """Tell every HUD the engine and models now in use. refresh asks Ollama first (may take a moment)."""
        if refresh:
            await self.refresh_ollama()
        await self.send(self.status_message())
        await self.send(self.engine_message())

    async def choose_engine(self, name):
        """The Claude | Local control. Raises ValueError for an unknown engine."""
        settings.save_engine(name)
        await self.broadcast_engine(refresh=name == "local")

    async def choose_default(self, choice):
        """The Default model dropdown: 'claude:haiku', 'claude:sonnet' or 'local:<Ollama model>'. Saved at once."""
        kind, _, value = str(choice or "").partition(":")
        if kind == "claude" and value in settings.CLAUDE_MODELS:
            settings.save_claude_model(value)
            self.model = value
            settings.save_engine("claude")
        elif kind == "local" and value.strip():
            await self._use_local_model(value.strip())
            settings.save_engine("local")
        else:
            raise ValueError("Pick a model from the list.")
        await self.broadcast_engine(refresh=kind == "local")

    async def _use_local_model(self, name):
        """Save the Local model; the one in memory is unloaded when the choice moves away from it."""
        chosen = settings.save_local_model(name)
        if self.local_chat is not None:
            await asyncio.to_thread(self.local_chat.switch_to, chosen)
        return chosen

    async def set_local_model(self, name):
        await self._use_local_model(name)
        await self.broadcast_engine(refresh=True)

    async def ollama_loop(self):
        """Every OLLAMA_SECONDS: check Ollama, tell the HUD when it changed, and prune old usage files."""
        while True:
            try:
                before = self.ollama_info
                await self.refresh_ollama()
                usage_log.maybe_prune()           # once a day: drop usage files older than 90 days
                if self.ollama_info != before:
                    await self.broadcast_engine()
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.error("Ollama check error, carrying on: %s", self._safe(error))
            await asyncio.sleep(OLLAMA_SECONDS)

    def settings_message(self, error=None):
        message = {"type": "settings", "local_voice": settings.local_voice(), "voice_effect": settings.voice_effect(),
                   "speech_speed": settings.speech_speed(), "follow_up": settings.follow_up(),
                   "sentence_pause": settings.sentence_pause(), "talk_interrupt": settings.talk_interrupt(),
                   "web_search": settings.web_search()}
        if error:
            message["error"] = error
        return message

    def status_message(self):
        return {"type": "status", "items": self.status_items(), "engine": settings.engine(),
                "claude_model": self.model, "local_model": settings.local_model()}

    def status_items(self):
        """One status per service, for the HUD's status row. state: ok, warn, down or off."""
        ollama = self.ollama_info
        if ollama.get("running"):
            ollama_item = ("ok", "Local conversation: " + (settings.local_model() or "no model"))
        else:
            ollama_item = ("off", "Ollama is not running")
        return [
            {"id": "whisper", "label": "Whisper", "state": "ok" if getattr(self, "whisper", None) is not None else "off",
             "detail": f"Local hearing on {getattr(self, 'whisper_device', 'CPU')}"},
            {"id": "kokoro", "label": "Kokoro", "state": "ok" if getattr(self, "kokoro", None) is not None else "off",
             "detail": "Local voice"},
            {"id": "claude", "label": "Claude", "state": "down" if self.claude_down else "ok",
             "detail": "Conversation and background system and code tasks"},
            {"id": "ollama", "label": "Ollama", "state": ollama_item[0], "detail": ollama_item[1]},
        ]

    # ----- self test (the HUD's Test button) -----------------------------------
    async def self_test(self):
        """Check each service once. Each check is isolated: one failure is reported and the rest still run."""
        phrase = {}     # the synthesized test phrase, made once and shared by the Kokoro and Whisper checks
        checks = [
            ("Microphone", self._test_microphone),
            ("Kokoro", lambda: self._test_kokoro(phrase)),
            ("Whisper", lambda: self._test_whisper(phrase)),
            ("Claude", self._test_claude),
            ("Ollama", self._test_ollama),
        ]
        results = []
        for label, check in checks:
            try:
                results.append(await check())
            except Exception as error:
                results.append({"label": label, "state": "down", "detail": self._safe(error)})
        return results

    async def _test_microphone(self):
        """One second from the microphone, level only. The audio is not kept or transcribed."""
        if self.stream:
            return {"label": "Microphone", "state": "off", "detail": "Talk is listening now; test again after it stops"}
        self.talk_requested = True          # the wake listener steps aside, as it does for Talk
        try:
            while self.wake_recording:
                await asyncio.sleep(0.05)

            def read_one_second():
                with sd.InputStream(samplerate=talk.SAMPLE_RATE, channels=1, dtype="float32") as stream:
                    audio, _overflowed = stream.read(talk.SAMPLE_RATE)
                return audio[:, 0]

            audio = await asyncio.to_thread(read_one_second)
        finally:
            self.talk_requested = False
        rms = float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
        if rms < 0.005:
            return {"label": "Microphone", "state": "warn", "detail": f"Quiet: level {rms:.4f}. Check the input or speak closer"}
        return {"label": "Microphone", "state": "ok", "detail": f"Hearing a level of {rms:.3f}. Audio not kept"}

    async def _test_kokoro(self, phrase):
        started = time.time()
        await self._synthesize_test_phrase(phrase)
        secs = round(time.time() - started, 1)
        return {"label": "Kokoro", "state": "ok", "detail": f"Spoke the test phrase in {secs} s on CPU (no playback)"}

    async def _test_whisper(self, phrase):
        if "audio" not in phrase:
            await self._synthesize_test_phrase(phrase)
        started = time.time()
        text = (await asyncio.to_thread(talk.transcribe, self.whisper, phrase["audio"])).strip()
        secs = round(time.time() - started, 1)
        heard = text or "nothing"
        state = "ok" if text else "warn"
        return {"label": "Whisper", "state": state,
                "detail": f"Heard \"{heard}\" in {secs} s on {self.whisper_device}"}

    async def _synthesize_test_phrase(self, phrase):
        """Synthesize TEST_PHRASE with Kokoro (not played) and resample it to 16 kHz for Whisper."""
        samples, rate = await asyncio.to_thread(talk.synthesize_local, self.kokoro, TEST_PHRASE)
        phrase["audio"] = resample_to_16k(samples, rate)
        phrase["seconds"] = len(phrase["audio"]) / talk.SAMPLE_RATE

    async def _test_claude(self):
        try:
            path = talk.find_claude()
        except SystemExit:                  # find_claude exits when the command is missing
            return {"label": "Claude", "state": "down", "detail": "Claude Code not found. Run 'claude --version' in a terminal"}
        return {"label": "Claude", "state": "ok", "detail": f"Claude Code found at {path}. No request sent"}

    async def _test_ollama(self):
        """Ask Ollama which chat models it has: no chat request is sent."""
        await self.refresh_ollama()
        if not self.ollama_info.get("running"):
            return {"label": "Ollama", "state": "off", "detail": "Ollama is not running"}
        count = len(self.ollama_info.get("models") or [])
        return {"label": "Ollama", "state": "ok", "detail": f"Running with {count} chat model{'s' if count != 1 else ''}. No chat request sent"}

    # ----- voice ---------------------------------------------------------------
    async def hear(self, audio):
        """Turn your speech into text. Hearing is always local: Whisper."""
        if len(audio) < talk.SAMPLE_RATE * 0.5:
            return ""
        self.sessions.set_state(sessions.LOCAL_ID, "working")
        try:
            return await asyncio.to_thread(talk.transcribe, self.whisper, audio)
        finally:
            self.sessions.set_state(sessions.LOCAL_ID, "idle")

    def speak_reply(self, text):
        """Blocking, runs in a worker thread: Kokoro speaks the reply."""
        self.stop_speaking = False
        self.false_alarms = 0
        self.speaking_text = text
        self.speak(text)

    # ----- background tasks ----------------------------------------------------
    def on_task_done(self, name, text, ok):
        """Called from the brain's thread when a background task finishes. Hand over to the HUD loop."""
        self.sessions.finish_task(name, ok)
        self.loop.call_soon_threadsafe(self._queue_announcement, name, text, ok)

    def _queue_announcement(self, name, text, ok, speak=None, model=None):
        self.announcements.append((name, text, ok, speak, model))
        asyncio.create_task(self.send({"type": "toast", "text": f"Background task {name} finished"}))

    def _web_object(self, mode):
        """What the Local chat needs to search: the search, and the one-time 'Checking the web.'."""
        return local_chat.Web(mode=mode, search=self._search_web, announce=self._announce_search)

    def _search_web(self, query):
        return research.search_web(query, pages=websearch.PAGES, chars=websearch.PAGE_CHARS)

    def _announce_search(self):
        """Runs in the worker thread, before the first search of a question: shown and spoken."""
        asyncio.run_coroutine_threadsafe(self.say_line("friday", websearch.CHECKING), self.loop)
        self.speak_reply(websearch.CHECKING)

    def _ask_local(self, text, pending=None, approved=False):
        """The Local engine's turn, from this computer. Returns (turn, error): error is the short message to
        say when Ollama or the model fails (turn None); nothing falls back to a cloud model. A turn with
        turn.pending is a question for the user, not a reply yet. Resumes a pending turn when given one."""
        if self.local_chat is None:
            self.local_chat = local_chat.LocalChat()
        model = settings.local_model()
        self.sessions.set_model(sessions.LOCAL_CONV_ID, model)
        self.sessions.set_state(sessions.LOCAL_CONV_ID, "working")
        try:
            if pending is None:
                mode = settings.web_search()
                web = self._web_object(mode) if mode != "off" and local_chat.supports_tools(model) else None
                if web is not None:
                    note = websearch.local_note_for(mode)
                elif mode != "off":                  # search is on, but this model cannot call tools
                    note = "\n\n" + websearch.NO_TOOLS_NOTE
                else:
                    note = ""
                turn = self.local_chat.turn(text, talk.system_prompt(wake.name()) + note, model,
                                            memory.context(), web=web, name=wake.name())
                before = (0, 0)
            else:
                before = (pending.tokens_in, pending.tokens_out)     # already counted when the question opened
                turn = self.local_chat.resume(pending, approved, self._web_object("ask"))
        except local_chat.LocalError as error:
            return None, str(error)
        finally:
            self.sessions.set_state(sessions.LOCAL_CONV_ID, "idle")
        for _ in range(turn.searches):
            usage_log.record("ollama", model, "search", session="local")       # the count only, never the query
        usage_log.record("ollama", model, "chat", session="local",
                         tokens_in=turn.tokens_in - before[0], tokens_out=turn.tokens_out - before[1])
        return turn, None

    def _ask_claude(self, text, context, search="ask"):
        """Claude's turn (in a worker thread). Returns (reply, query Claude wanted to search for or None,
        searches made)."""
        self.sessions.set_state(sessions.CLAUDE_ID, "working")
        self.brain.set_model(self.model)
        reply = self.brain.ask(text, context, search=search)
        wanted = self.brain.wanted_search if search == "ask" else None
        return reply, wanted, self.brain.searches

    def _open_ask(self, text, kind, query, context="", pending=None):
        """Open the yes/no question for a search. Its buttons and the 30 seconds start once it is spoken."""
        return self.asks.open({"text": text, "kind": kind, "query": query, "context": context, "pending": pending})

    async def _expire_ask(self, ask_id):
        await asyncio.sleep(websearch.ANSWER_SECONDS)
        if self.asks.expire(ask_id) is not None:
            await self.send({"type": "web_question_end", "id": ask_id})

    async def _answer_ask(self, asked, answer):
        """The yes or no to the open search question. Returns (reply, answered_by, shown) where shown is the
        transcript text (with sources) when it differs from what is spoken."""
        yes = answer == "yes"
        if asked["kind"] == "local":
            turn, error = await asyncio.to_thread(self._ask_local, None, asked["pending"], yes)
            if error is not None:
                return error, None, None
            label = local_chat.route_label("local", settings.local_model()) + (websearch.SEARCHED_LABEL if turn.searches else "")
            reply = turn.reply
            shown = research.transcript_text(reply, turn.sources) if turn.sources else None
        else:
            reply, _, searches = await asyncio.to_thread(self._ask_claude, asked["text"], asked["context"],
                                                         "allow" if yes else "deny")
            label = local_chat.route_label("claude", self.model) + (websearch.SEARCHED_LABEL if searches else "")
            shown = None
        if not yes:
            reply = websearch.WITHOUT + reply
            shown = None if shown is None else websearch.WITHOUT + shown
        return reply, label, shown

    def start_research(self, topic):
        """Run one research in a thread. The answer is announced when it finishes; the user is not kept waiting."""
        search, refine = settings.research_search_model(), settings.research_refine_model()
        label = local_chat.route_label("research", f"{search}|{refine}")   # both models, shown on the result line
        self.sessions.start_research(search)

        def record(model, tokens_in, tokens_out):
            usage_log.record("ollama", model, "research", session="research",
                             tokens_in=tokens_in, tokens_out=tokens_out)

        def work():
            try:
                text, sources = research.run(topic, record=record)
                self.sessions.finish_research(True)
                self.loop.call_soon_threadsafe(self._queue_announcement, "Research",
                                               research.transcript_text(text, sources), True,
                                               research.speech_text(text), label)
            except research.ResearchError as error:
                self._research_failed(str(error))
            except Exception as error:
                log.warning("Research failed: %s", type(error).__name__)   # never the topic or results
                self._research_failed("Research failed.")

        threading.Thread(target=work, daemon=True).start()

    def _research_failed(self, message):
        self.sessions.finish_research(False)
        self.loop.call_soon_threadsafe(self._queue_announcement, "Research", message, False, message)

    async def sessions_loop(self):
        """Push the Sessions list when it changes. take_update() keeps it to at most 4 a second."""
        while True:
            try:
                items = self.sessions.take_update()
                if items is not None:
                    await self.send({"type": "sessions", "items": items})
            except asyncio.CancelledError:
                raise
            except Exception as error:
                log.error("Sessions update error, carrying on: %s", self._safe(error))
            await asyncio.sleep(0.1)

    async def announce_loop(self):
        """Say out loud when a background task finishes. Waits until Friday is idle, so it never talks over you."""
        while True:
            try:
                if (not self.announcements or self.state != "idle" or self.busy or self.stream or self.wake_recording
                        or self.interrupt_pending or self.hold.is_set()):
                    await asyncio.sleep(0.5)
                    continue
                name, text, ok, speak, model = self.announcements.pop(0)
                self.busy = True                                       # a yes/no or a request waits until this is said
                try:
                    if speak is not None:                              # research: full text shown, the answer alone spoken
                        spoken = speak
                        await self.say_line("friday", text, model=model)
                    else:
                        if ok:
                            spoken = f"Background task {name} has finished. {talk.clean_for_speech(text)}"
                        else:
                            spoken = f"Background task {name} has finished with an error."
                        await self.say_line("friday", f"[{name}] {text}")  # full text in the transcript, before speech
                    await self.set_state("speaking")
                    await asyncio.to_thread(self.speak_reply, spoken)
                finally:
                    self.busy = False
                await self.set_state("idle")
            except asyncio.CancelledError:
                raise
            except Exception as error:                   # one failed announcement must not stop the rest
                log.error("Announcement error, carrying on: %s", self._safe(error))
                await self.set_state("idle")
                await asyncio.sleep(1)

    # ----- brain + voice -------------------------------------------------------
    async def answer_question(self, text, source, label, route):
        """A yes or no to the open search question while a turn is still running (usually still speaking):
        stop the speech if needed, wait for the turn to end, then answer. If it still cannot be answered,
        the question stays open and its buttons come back."""
        if route == "stop_and_answer":
            await self.cancel()                              # stops the speech; the spoken turn ends
        await self._wait_until_idle(timeout=10.0)
        if self.busy or self.state != "idle":
            ask = self.asks.current()
            if ask is not None:
                await self.send({"type": "web_question_reopen", "id": ask["id"]})
            await self.send({"type": "toast", "text": BUSY_NOTICE})
            return
        await self.handle(text, source=source, label=label)

    async def handle(self, text, source="typed", label=None):
        route = websearch.route_answer(self.asks.current() is not None, wake.strip_name(text or ""),
                                       self.busy, self.state)
        if route in ("stop_and_answer", "wait_and_answer"):
            asyncio.create_task(self.answer_question(text, source, label, route))
            return
        if self.busy:
            await self.send({"type": "toast", "text": BUSY_NOTICE})
            return
        self.busy = True
        listen_again = False
        reopen = False                           # a voice reply that was spoken to the end opens a follow-up window
        try:
            if self.stream is not None:          # a follow-up window is open: close it, so the reply is not heard
                await self.stop_listening(cancel=True)
            original = text
            if source == "voice":
                text = wake.strip_name(text)     # "Friday, what time is it" -> "what time is it"
            await self.say_line("you", label or original)
            started = time.time()
            yes_only = source == "voice" and not text and bool(original.strip())
            bg = None if yes_only else brain.parse_background_command(text)
            rcmd = None if yes_only else research.parse_command(text)
            answered_by = None                   # the label of whichever engine answers this turn
            shown = None                         # transcript text when it differs from the spoken reply (sources)
            ask_id = None                        # the search question this turn opens, if any
            asked, answer = None, None
            if not yes_only and self.asks.current() is not None:
                asked, answer = self.asks.take(text)     # any reply closes the question; only yes or no answers it
                if asked is not None:
                    await self.send({"type": "web_question_end", "id": asked["id"]})
            if rcmd is None and not yes_only and asked is None and text.strip():
                self.last_question = text        # "research this" researches the previous request
            if asked is not None and answer is not None:          # the answer to "Should I search the web?"
                await self.set_state("working")                   # the search and the answer can take minutes
                reply, answered_by, shown = await self._answer_ask(asked, answer)
                tier = 2
            elif yes_only:                       # only the name: answer, then listen once; no model
                reply, tier = "Yes?", 1
                listen_again = True
            elif rcmd:
                kind, topic = rcmd
                if kind == "previous":
                    topic = self.last_question
                if settings.web_search() == "off":
                    reply = "Web search is off, so I can't research that. Turn it on in Settings."
                elif not topic:
                    reply = "What should I research?"
                elif research.busy():
                    reply = "I'm already researching something. Ask again when it's done."
                else:
                    self.start_research(topic)
                    reply = "Researching that in the background."
                tier = 1
            elif bg:
                name, prompt = bg
                if not name:
                    self.task_counter += 1
                    name = f"task {self.task_counter}"
                self.sessions.start_task(name, model=brain.DEFAULT_MODEL)   # before the task can finish
                started_ok = self.brain.start_task(name, prompt, self.on_task_done)
                if not started_ok:
                    self.sessions.discard_task(name)
                reply = (f"Started background task {name}." if started_ok else
                         "I can't start that. Three tasks may already be running, or that name is taken.")
                tier = 1
            elif brain.is_close_command(text):               # "close the conversation": next question starts fresh
                self.brain.end_conversation()
                if settings.engine() == "local" and self.local_chat is not None:
                    self.local_chat.new_conversation()
                reply, tier = "Conversation closed. Next time we talk, it starts fresh.", 1
            else:
                reply, tier = router.route(text), 1      # Tier 1: answer from the vault, instantly
                if reply is not None:
                    answered_by = local_chat.route_label("instant")
                else:                                      # Tier 2: the saved engine answers
                    await self.set_state("working")
                    if settings.engine() == "local":       # this computer only: no cloud call, no fallback
                        label_local = local_chat.route_label("local", settings.local_model())
                        turn, error = await asyncio.to_thread(self._ask_local, text)
                        if error is not None:
                            reply, answered_by = error, None
                        elif turn.pending is not None:     # ask mode: nothing searched yet, the user is asked first
                            reply = websearch.question(turn.pending.query)
                            answered_by = label_local
                            ask_id = self._open_ask(text, "local", turn.pending.query, pending=turn.pending)
                        else:
                            reply = turn.reply
                            answered_by = label_local + (websearch.SEARCHED_LABEL if turn.searches else "")
                            shown = research.transcript_text(reply, turn.sources) if turn.sources else None
                    else:
                        context = memory.context()
                        reply, wanted, searches = await asyncio.to_thread(self._ask_claude, text, context, "ask")
                        if wanted:                         # ask mode: Claude wanted the web; the user decides
                            reply = websearch.question(wanted)
                            ask_id = self._open_ask(text, "claude", wanted, context=context)
                        else:
                            self.claude_down = reply == brain.SORRY
                        answered_by = local_chat.route_label("claude", self.model) + (
                            websearch.SEARCHED_LABEL if searches else "")
                    tier = 2
            secs = round(time.time() - started, 1)
            await self.say_line("friday", shown or reply, secs, tier, model=answered_by, ask_id=ask_id)   # full text, before speech
            if rcmd is None:                     # research topics and results are never written to the logs
                # the proposed search words are never written to disk: only the count is logged, in the Claude/local usage
                logged = "Asked before searching the web." if ask_id is not None else reply
                self.log(label or original, logged, secs, source, tier, answered_by)
            await self.send({"type": "stats", "data": stats()})
            await self.send({"type": "panels", "data": memory.panels()})
            await self.set_state("speaking")
            await asyncio.to_thread(self.speak_reply, reply)
            await self.set_state("idle")
            reopen = source == "voice" and not yes_only and not self.stop_speaking and (
                settings.follow_up() or ask_id is not None)   # a search question always gets a listen for yes or no
            if ask_id is not None:
                asyncio.create_task(self._expire_ask(ask_id))  # 30 seconds from when the question was spoken
        except Exception as error:
            safe = self._safe(error)
            log.error("Request failed: %s", safe)
            await self.send({"type": "toast", "text": f"Error: {safe}"})
            await self.set_state("error")
            await asyncio.sleep(2)
            await self.set_state("idle")
        finally:
            self.busy = False
            self.sessions.set_state(sessions.CLAUDE_ID, "idle")
            self.sessions.set_state(sessions.LOCAL_CONV_ID, "idle")
            await self.send(self.status_message())
        if listen_again:
            await self._start_listening_soon()   # "Yes?" was answered: listen once for the request
        elif reopen:
            await self._open_follow_up()         # the reply was spoken: listen for a follow-up without the name

    def speak(self, text):
        """Speak sentence by sentence, sending the voice level to the orb as it goes. The next sentence is
        made on the speech worker while this one plays. A pause (settings) comes between sentences. A barge-in
        sets hold: the sound stops here and this waits until it is released or Friday is stopped.
        Each Kokoro sentence is written to the usage log with its audio length."""
        self.stop_speaking = False
        self.sessions.set_state(sessions.LOCAL_ID, "working")
        sentences = normalizer.split_sentences(talk.clean_for_speech(text))
        pause = settings.sentence_pause()
        try:
            pending = self.speech_pool.submit(self._make_sentence, sentences[0]) if sentences else None
            for index, sentence in enumerate(sentences):
                if self.stop_speaking:
                    break
                samples, rate = self._wait_for(pending)
                if samples is None:
                    break
                following = sentences[index + 1] if index + 1 < len(sentences) else None
                pending = self.speech_pool.submit(self._make_sentence, following) if following else None
                usage_log.record("kokoro", "local", "speak", audio_seconds=len(samples) / rate)
                self.previous_sentence, self.current_sentence = self.current_sentence, sentence
                if not self._play_sentence(samples, rate):
                    break
                if following is not None and not self._pause(pause):
                    break
            self._check_hold()                            # never return while held
        finally:
            self.hold.clear()
            self._playing = False
            self._tail_started = time.time()
            self.sessions.set_state(sessions.LOCAL_ID, "idle")
        self.send_from_thread({"type": "level", "value": 0})

    def _make_sentence(self, sentence):
        return talk.synthesize_local(self.kokoro, sentence)

    def _wait_for(self, future):
        """Waits for a sentence to be made, checking stop. Returns (None, None) when stopped."""
        while not future.done():
            if self.stop_speaking:
                return None, None
            time.sleep(0.05)
        return future.result()

    def _play_sentence(self, samples, rate):
        """Plays one sentence. False when stopped. A sentence cut by a barge-in is played again from its start
        once the hold is released without a stop."""
        window = max(1, int(0.1 * rate))
        while True:
            first = samples[:window]                      # the first window is known before the sound starts
            self._levels.append((time.time(), float(np.sqrt(np.mean(np.square(first)))) if len(first) else 0.0))
            self._playing = True                          # set before sd.play, so the stream's start is "playing"
            sd.play(samples, rate)
            started, length = time.time(), len(samples) / rate
            cut = False
            while not self.stop_speaking:
                elapsed = time.time() - started
                if elapsed >= length:
                    break
                if self.hold.is_set():
                    cut = True
                    break
                i = int(elapsed * rate)
                block = samples[i:i + window]
                level = float(np.sqrt(np.mean(np.square(block)))) if len(block) else 0.0
                self._levels.append((time.time(), level))
                self.send_from_thread({"type": "level", "value": min(1.0, level * 6)})
                time.sleep(0.05)
            sd.stop()
            self._playing = False
            self._tail_started = time.time()
            if self.stop_speaking:
                return False
            if not cut:
                return True
            if self._check_hold():
                return False

    def _check_hold(self):
        """In the speak thread: while hold is set, the sound is stopped and this waits, up to HOLD_SECONDS.
        Returns True when Friday was stopped."""
        if not self.hold.is_set():
            return self.stop_speaking
        sd.stop()
        started = time.time()
        while self.hold.is_set() and not self.stop_speaking:
            if time.time() - started > HOLD_SECONDS:
                self.hold.clear()                         # self-release: nothing released it in time
                break
            time.sleep(0.05)
        return self.stop_speaking

    def _pause(self, seconds):
        """The silence between two sentences. False when stopped; a hold during it is waited out here."""
        end = time.time() + seconds
        while time.time() < end:
            if self.stop_speaking:
                return False
            if self.hold.is_set() and self._check_hold():
                return False
            time.sleep(0.05)
        return not self.stop_speaking

    def phase(self):
        """"playing" while a sentence sounds, "tail" for TAIL_SECONDS after, else "quiet"."""
        if self._playing:
            return "playing"
        if time.time() - self._tail_started < TAIL_SECONDS:
            return "tail"
        return "quiet"

    def ref(self):
        """The loudest 0.1 s played in the last LEVEL_WINDOW_SECONDS: the echo the microphone will hear."""
        cutoff = time.time() - LEVEL_WINDOW_SECONDS
        while self._levels and self._levels[0][0] < cutoff:
            self._levels.popleft()
        return max((level for _, level in list(self._levels)), default=0.0)

    def recent_spoken(self):
        """The last two sentences spoken, for the barge-in echo check."""
        return " ".join(s for s in (self.previous_sentence, self.current_sentence) if s)

    async def cancel(self):
        self.barge.abort()
        self.hold.clear()
        if self.stream:
            await self.stop_listening(cancel=True)
        elif self.state == "speaking":
            self.stop_speaking = True
            sd.stop()

    # ----- memory --------------------------------------------------------------
    def log(self, text, reply, secs, source, tier, answered_by=None):
        row = {"ts": datetime.now().isoformat(timespec="seconds"), "tier": tier,
               "model": answered_by,
               "source": source, "secs": secs, "you": text, "friday": reply}
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
        memory.log_request(text, reply, tier, secs, model=answered_by)   # and a readable copy in today's daily note


# ---------------------------------------------------------------------------
# Live vitals from the request log
# ---------------------------------------------------------------------------
def stats():
    """Work out the live vitals from the request log."""
    rows = []
    if LOG_FILE.exists():
        for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    today = datetime.now().date().isoformat()
    todays = [r for r in rows if r["ts"].startswith(today)]
    hourly = [0] * 24
    for r in todays:
        hourly[int(r["ts"][11:13])] += 1
    claude_rows = [r for r in todays if r.get("tier", 2) == 2]
    avg = round(sum(r["secs"] for r in claude_rows) / len(claude_rows), 1) if claude_rows else None
    return {"today": len(todays), "instant": len(todays) - len(claude_rows), "avg": avg, "hourly": hourly,
            "recent": [r["secs"] for r in rows[-20:] if r.get("tier", 2) == 2], "total": len(rows)}


# ---------------------------------------------------------------------------
# Web server
# ---------------------------------------------------------------------------
friday: Friday = None


@asynccontextmanager
async def lifespan(app):
    friday.loop = asyncio.get_running_loop()
    friday.wake_task = asyncio.create_task(friday.wake_loop())
    friday.announce_task = asyncio.create_task(friday.announce_loop())
    friday.ollama_task = asyncio.create_task(friday.ollama_loop())
    friday.sessions_task = asyncio.create_task(friday.sessions_loop())
    threading.Timer(1.0, lambda: webbrowser.open(f"http://localhost:{PORT}")).start()
    print(f"\nFriday HUD running at http://localhost:{PORT}  (close this window to stop)\n")
    try:
        yield
    finally:
        friday.sessions_task.cancel()
        friday.ollama_task.cancel()
        friday.brain.stop()                            # keeps the saved conversation for next time


app = FastAPI(lifespan=lifespan)


@app.get("/")
async def page():
    return FileResponse(HUD_PAGE)


async def run_self_test(ws):
    """The HUD's Test button: checks run as a task, so the socket keeps answering meanwhile."""
    results = await friday.self_test()
    await ws.send_json({"type": "self_test", "results": results})


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    origin = ws.headers.get("origin")          # browsers send Origin on websockets; any other site is refused
    if origin is not None and not origin_allowed(origin):
        await ws.close(code=1008)
        return
    await ws.accept()
    friday.clients.add(ws)
    await friday.refresh_ollama()             # Ollama's state and chat models, for the engine controls
    await ws.send_json({"type": "hello", "state": friday.state, "model": friday.model,
                        "panels": memory.panels(), "stats": stats(), "transcript": friday.history,
                        "status": friday.status_items(), "wake_name": wake.name(),
                        "sessions": friday.sessions.items(),
                        **friday.engine_fields()})
    try:
        while True:
            msg = await ws.receive_json()
            kind = msg.get("type")
            if kind == "talk_start":
                asyncio.create_task(friday.start_listening())
            elif kind == "talk_stop":
                asyncio.create_task(friday.stop_listening())
            elif kind == "cancel":
                await friday.cancel()
            elif kind == "self_test":
                asyncio.create_task(run_self_test(ws))
            elif kind == "text" and msg.get("text"):
                asyncio.create_task(friday.handle(msg["text"], label=msg.get("label")))
            elif kind == "model" and msg.get("model") in settings.CLAUDE_MODELS:
                friday.model = settings.save_claude_model(msg["model"])     # saved; the dropdown follows
                await friday.send({"type": "model", "model": friday.model})
                await friday.send(friday.status_message())
                await friday.send(friday.engine_message())
            elif kind == "directive":
                memory.toggle_directive(int(msg["index"]))
                await friday.send({"type": "panels", "data": memory.panels()})
            elif kind == "set_engine":
                try:
                    await friday.choose_engine(msg.get("engine"))
                except ValueError as error:
                    await ws.send_json({"type": "toast", "text": str(error)})
            elif kind == "set_default_model":
                try:
                    await friday.choose_default(msg.get("choice"))
                except ValueError as error:
                    await ws.send_json({"type": "toast", "text": str(error)})
            elif kind == "set_local_model":
                try:
                    await friday.set_local_model(msg.get("model", ""))
                except ValueError as error:
                    await ws.send_json({"type": "toast", "text": str(error)})
            elif kind == "list_models":
                await friday.broadcast_engine(refresh=True)
            elif kind == "web_answer":                       # the Yes / No buttons on a search question
                open_ask = friday.asks.current()
                if open_ask and open_ask["id"] == msg.get("id") and msg.get("answer") in ("yes", "no"):
                    yes = msg["answer"] == "yes"
                    asyncio.create_task(friday.handle("yes" if yes else "no", label="Yes" if yes else "No"))
            elif kind == "usage":
                await ws.send_json(usage_log.usage_message(msg.get("days")))
            elif kind == "settings_get":
                await ws.send_json(friday.settings_message())
            elif kind == "voice_save":
                try:
                    if msg.get("local_voice") is not None:
                        settings.save_local_voice(msg["local_voice"])
                    if msg.get("voice_effect") is not None:
                        settings.save_voice_effect(msg["voice_effect"])
                    if msg.get("speech_speed") is not None:
                        settings.save_speech_speed(msg["speech_speed"])
                    if msg.get("follow_up") is not None:
                        settings.save_follow_up(msg["follow_up"])
                    if msg.get("sentence_pause") is not None:
                        settings.save_sentence_pause(msg["sentence_pause"])
                    if msg.get("talk_interrupt") is not None:
                        settings.save_talk_interrupt(msg["talk_interrupt"])
                    if msg.get("web_search") is not None:
                        mode = settings.save_web_search(msg["web_search"])
                        await asyncio.to_thread(friday.brain.set_web_mode, mode)   # reconnects Claude next ask
                    await ws.send_json(friday.settings_message())      # applies at once: read at each call
                except ValueError as error:
                    await ws.send_json(friday.settings_message(error=str(error)))
    except WebSocketDisconnect:
        friday.clients.discard(ws)


def port_in_use(port):
    """True when something already listens on 127.0.0.1:port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        return probe.connect_ex(("127.0.0.1", port)) == 0


def setup_logging():
    """Console and DATA/friday.log. Only in the real server, so the tests keep their own logging."""
    DATA.mkdir(exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    file_handler = logging.FileHandler(DATA / "friday.log", encoding="utf-8")
    file_handler.setFormatter(formatter)
    console = logging.StreamHandler()
    console.setFormatter(formatter)
    log.setLevel(logging.INFO)
    log.addHandler(file_handler)
    log.addHandler(console)


def main():
    """The real startup: logs, port check, models, then the HUD server. tests\\hud_harness.py starts it this way too."""
    global friday
    setup_logging()
    if port_in_use(PORT):
        print(f"Friday is already running at http://localhost:{PORT}. Close it first.")
        raise SystemExit(1)
    print("Starting Friday...")
    friday = Friday()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
