"""
Tests for listening, the wake word and the speech cancel path (server.py, wake.py).

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_listening.py
No microphone or speaker is used: sounddevice is replaced by fakes, and the models are fakes.
Every await is wrapped in asyncio.wait_for(..., 5), so a test that hangs fails instead.
Audio timing is by audio length: each fake block is 100 ms and is fed synchronously.
"""

import asyncio
import contextlib
import socket
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server   # noqa: E402
import wake     # noqa: E402
import memory   # noqa: E402
import brain    # noqa: E402
import talk     # noqa: E402
import settings # noqa: E402

RATE = 16000
BLOCK = RATE // 10          # 100 ms
TIMEOUT = 30   # only stops a hung test; a busy CI runner has taken over 5 s for a 0.5 s test
_rng = np.random.default_rng(0)


# ---------------------------------------------------------------------------
# Audio helpers
# ---------------------------------------------------------------------------
def speech(seconds, amplitude=0.3):
    return _blocks(seconds, lambda n: amplitude * np.sin(2 * np.pi * 220 * np.arange(n) / RATE))


def silence(seconds):
    return _blocks(seconds, lambda n: np.zeros(n))


def noise(seconds, amplitude=0.02):
    return _blocks(seconds, lambda n: amplitude * _rng.standard_normal(n))


def _blocks(seconds, make):
    out = []
    for _ in range(round(seconds * 10)):
        out.append(make(BLOCK).astype(np.float32).reshape(-1, 1))
    return out


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------
class FakeInputStream:
    """Feeds the scripted blocks synchronously on start(), like a microphone with a fixed recording."""

    def __init__(self, env, samplerate, channels, dtype, callback):
        self.env = env
        self.callback = callback
        self.stopped = False
        self.closed = False

    def start(self):
        for block in self.env.blocks:
            self.callback(block, len(block), None, None)

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True


class FakeSD:
    def __init__(self, env):
        self.env = env

    def InputStream(self, samplerate, channels, dtype, callback, **_):
        stream = FakeInputStream(self.env, samplerate, channels, dtype, callback)
        self.env.streams.append(stream)           # every stream opened, in order (one-breath tests count them)
        return stream

    def play(self, samples, rate):
        pass

    def stop(self):
        pass


class FakeBrain:
    def __init__(self, **kwargs):
        self.loop = None
        self.system_prompt = kwargs.get("system_prompt", "")
        self.prompt_calls = []
        self.wanted_search = None
        self.searches = 0

    def ask(self, text, context="", search="ask"):
        return "It is noon."

    def set_system_prompt(self, prompt):
        self.prompt_calls.append(prompt)
        self.system_prompt = prompt

    def set_model(self, model):
        pass

    def stop(self):
        pass

    def end_conversation(self):
        pass

    def start_task(self, name, prompt, on_done):
        return True


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A real server.Friday with the heavy parts replaced. Nothing is written outside tmp_path."""
    monkeypatch.setattr(server.talk, "find_claude", lambda: "claude", raising=False)
    monkeypatch.setattr(server.talk, "download_voice_model", lambda: None)
    monkeypatch.setattr(server.talk, "Kokoro", lambda *a, **k: FakeKokoro())   # it must be able to speak
    monkeypatch.setattr(server.talk, "WhisperModel", lambda *a, **k: object())
    monkeypatch.setattr(server.brain, "Brain", FakeBrain)
    monkeypatch.setattr(server.local_chat, "status", lambda: {"running": False, "models": [], "message": "Ollama isn't running. Start Ollama and try again."})   # no real Ollama in tests
    monkeypatch.setattr(server.hearing, "preload", lambda: None)   # no Gemma load thread (conftest also blocks Ollama)
    monkeypatch.setattr(server, "DATA", tmp_path / "data")
    monkeypatch.setattr(server, "LOG_FILE", tmp_path / "data" / "log.jsonl")
    monkeypatch.setattr(server, "OLD_PANELS", tmp_path / "data" / "hud.json")
    monkeypatch.setattr(server.talk, "SESSION_DIR", tmp_path / "session")
    monkeypatch.setattr(brain, "DEFAULT_SESSION_FILE", tmp_path / "claude_session.json", raising=False)
    for name in ("VAULT", "STUDY_LOG", "ROADMAP", "DIRECTIVES", "SHIFT", "JOBS", "WIRE", "DAILY"):
        monkeypatch.setattr(memory, name, getattr(memory, name, None), raising=False)
    memory.use_vault(tmp_path / "vault")

    monkeypatch.setattr(server, "NO_SPEECH_SECONDS", 8.0, raising=False)
    monkeypatch.setattr(server, "SILENCE_SECONDS", 1.5, raising=False)
    monkeypatch.setattr(server, "MAX_LISTEN_SECONDS", 30.0, raising=False)
    monkeypatch.setattr(server, "NO_AUDIO_SECONDS", 5.0, raising=False)
    monkeypatch.setattr(wake, "ENABLED", True)
    monkeypatch.setattr(server.settings, "follow_up", lambda: False)   # these tests are Talk only; follow-up has its own tests (test_followup.py)
    monkeypatch.setattr(server.settings, "speech_speed", lambda: 1.0)  # keep Kokoro's speed at talk.SPEED here

    state =SimpleNamespace(blocks=[], transcribe_calls=[], transcribe_error=None, transcribe_result="",
                            sent=[], j=None, streams=[])
    state.transcribe_impl = None

    def fake_transcribe(whisper, audio, kind="hear", english=False):
        state.transcribe_calls.append(len(audio))
        if state.transcribe_impl is not None:
            return state.transcribe_impl(len(state.transcribe_calls))
        if state.transcribe_error is not None:
            raise state.transcribe_error
        return state.transcribe_result

    monkeypatch.setattr(server.talk, "transcribe", fake_transcribe)
    # the voice detector, judged by loudness here: the test sounds are tones and noise, not voices
    monkeypatch.setattr(server.hearing, "has_speech", lambda audio: float(np.abs(audio).max()) > 0.1)
    monkeypatch.setattr(server, "sd", FakeSD(state))
    monkeypatch.setattr(wake, "sd", FakeSD(state))      # the wake listener's own microphone stream (wake.MicStream)

    j = server.Friday()

    async def record(message):
        state.sent.append(message)

    j.send = record
    j.speak = lambda text: None
    j.speak_reply = lambda text: None
    state.j = j
    return state


def run(state, coro_factory):
    """Run one async test body on a fresh loop, with the loop registered for thread callbacks."""
    async def main():
        state.j.loop = asyncio.get_running_loop()
        return await coro_factory()
    return asyncio.run(main())


def toasts(state):
    return [m for m in state.sent if m.get("type") == "toast"]


# ---------------------------------------------------------------------------
# a-e: when does listening end?
# ---------------------------------------------------------------------------
def test_listening_ends_after_you_stop_talking(env, monkeypatch):
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = "what time is it"
    j = env.j

    async def body():
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
    run(env, body)

    assert j.stream is None
    assert env.transcribe_calls, "the captured speech was never transcribed"
    assert {"who": "you", "text": "what time is it"} in [
        {k: line[k] for k in ("who", "text")} for line in j.history if line.get("type") == "transcript"]
    assert j.state == "idle"
    assert j.busy is False


def test_listening_gives_up_when_nobody_speaks(env):
    env.blocks = silence(10.0)
    j = env.j

    run(env, lambda: asyncio.wait_for(j.start_listening(), TIMEOUT))

    assert j.stream is None
    assert j.state == "idle"
    assert env.transcribe_calls == []


def test_noisy_room_still_ends(env):
    env.blocks = noise(1.0) + speech(1.0) + noise(3.0)
    env.transcribe_result = "what time is it"
    j = env.j

    run(env, lambda: asyncio.wait_for(j.start_listening(), TIMEOUT))

    assert j.stream is None
    assert env.transcribe_calls, "speech in a noisy room was not transcribed"
    assert j.state == "idle"


def test_nonstop_talking_is_capped(env):
    env.blocks = speech(40.0)
    env.transcribe_result = "what time is it"
    j = env.j

    run(env, lambda: asyncio.wait_for(j.start_listening(), TIMEOUT))

    assert j.stream is None
    assert env.transcribe_calls, "capped listening did not transcribe what it heard"
    assert j.state == "idle"


def test_dead_microphone_times_out(env, monkeypatch):
    env.blocks = []
    monkeypatch.setattr(server, "NO_AUDIO_SECONDS", 0.2, raising=False)
    j = env.j

    run(env, lambda: asyncio.wait_for(j.start_listening(), TIMEOUT))

    assert j.stream is None
    assert j.state == "idle"
    assert toasts(env), "no toast told you the microphone gave no audio"


# ---------------------------------------------------------------------------
# f: a failing transcription must not freeze Friday
# ---------------------------------------------------------------------------
def test_transcription_error_does_not_freeze_friday(env):
    env.blocks = speech(1.0)
    env.transcribe_error = RuntimeError("whisper exploded")
    j = env.j

    async def body():
        task = asyncio.create_task(j.start_listening())
        await asyncio.sleep(0.2)              # let the listening start
        await asyncio.wait_for(j.stop_listening(), TIMEOUT)   # must not raise
        await asyncio.wait_for(task, TIMEOUT)                 # must not raise either
        assert j.busy is False
        assert j.state == "idle"
        assert toasts(env), "the error was not shown to you"
        env.transcribe_error = None
        env.transcribe_result = "what time is it"
        await asyncio.wait_for(j.handle("what time is it"), TIMEOUT)
        return [line for line in j.history if line.get("who") == "friday"]

    friday_lines = run(env, body)
    assert friday_lines, "Friday did not answer after the error"


# ---------------------------------------------------------------------------
# g: the wake loop survives an error
# ---------------------------------------------------------------------------
def fake_listener(utterances, monkeypatch):
    """Replaces wake.listen_for_utterance: hands out the given utterances, then waits in silence."""
    queue = list(utterances)

    def listen(samplerate, stop, detector, mic=None):
        if queue:
            return queue.pop(0)
        deadline = time.monotonic() + 1.0      # bounded: a test must never hang on a silent listener
        while not stop() and time.monotonic() < deadline:
            time.sleep(0.01)
        return None

    monkeypatch.setattr(wake, "listen_for_utterance", listen)
    return queue


def test_wake_loop_survives_an_error(env, monkeypatch):
    loud = (0.3 * np.ones(2 * RATE)).astype(np.float32)
    fake_listener([loud] * 10, monkeypatch)

    def flaky(call_number):
        if call_number == 1:
            raise RuntimeError("first transcription failed")
        return "nothing"

    env.transcribe_impl = flaky
    j = env.j

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            async def until_twice():
                while len(env.transcribe_calls) < 2:
                    await asyncio.sleep(0.01)
            await asyncio.wait_for(until_twice(), TIMEOUT)
            assert not task.done(), "the wake loop died after one error"
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)


# ---------------------------------------------------------------------------
# g2: Talk must start while the wake loop is listening to silence
# ---------------------------------------------------------------------------
def test_talk_starts_while_wake_loop_hears_silence(env, monkeypatch):
    fake_listener([], monkeypatch)            # the listener waits in silence until stopped
    env.blocks = silence(10.0)
    j = env.j

    async def body():
        wake_task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.sleep(0.2)          # the wake loop is now cycling through quiet clips

            async def until_listening():
                listen = asyncio.create_task(j.start_listening())
                while not any(m.get("type") == "state" and m.get("state") == "listening" for m in env.sent):
                    await asyncio.sleep(0.01)
                await asyncio.wait_for(listen, TIMEOUT)

            await asyncio.wait_for(until_listening(), 1.0)   # Talk must not wait behind the wake loop
        finally:
            wake_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await wake_task

    run(env, body)


# ---------------------------------------------------------------------------
# g3: the wake loop listens while idle and while the assistant is speaking
# ---------------------------------------------------------------------------
def _recording_start(j, events):
    async def start(seed=None):
        events.append(("listen", j.stop_speaking, j.busy))
    j.start_listening = start


def test_name_heard_while_idle_starts_listening(env, monkeypatch):
    loud = (0.3 * np.ones(2 * RATE)).astype(np.float32)
    fake_listener([loud], monkeypatch)
    env.transcribe_impl = lambda n: "Friday, what time is it"
    j = env.j
    events = []
    _recording_start(j, events)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: events), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)
    assert events, "the name heard while idle did not start listening"
    heard = [m for m in env.sent if m.get("type") == "wake_heard"]
    assert heard and heard[0]["matched"] is True
    assert len(heard[0]["text"]) <= 60


def test_name_heard_while_speaking_stops_speech_then_listens(env, monkeypatch):
    loud = (0.3 * np.ones(2 * RATE)).astype(np.float32)
    fake_listener([loud], monkeypatch)
    env.transcribe_impl = lambda n: "Friday"
    j = env.j
    j.state = "speaking"
    j.busy = True
    events = []
    _recording_start(j, events)

    async def finish_reply_once_stopped():
        while not j.stop_speaking:
            await asyncio.sleep(0.01)
        events.append("stopped")
        j.busy = False                        # the reply handling ends once its speech stops
        j.state = "idle"

    async def body():
        wake_task = asyncio.create_task(j.wake_loop())
        reply_task = asyncio.create_task(finish_reply_once_stopped())
        try:
            await asyncio.wait_for(_until(lambda: any(e[0] == "listen" for e in events if isinstance(e, tuple))), TIMEOUT)
        finally:
            for task in (wake_task, reply_task):
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task

    run(env, body)
    assert events == ["stopped", ("listen", True, False)], events


def test_wake_listener_keeps_running_during_a_reply_and_barges_in(env, monkeypatch):
    """The first name starts a round; its reply is still being spoken when the name comes again.
    The wake loop must not be stuck inside the first round: it stops the speech and listens again."""
    loud = (0.3 * np.ones(2 * RATE)).astype(np.float32)
    j = env.j
    texts = iter(["Friday, what time is it", "Friday"])
    env.transcribe_impl = lambda n: next(texts)
    events = []

    def listener(samplerate, stop, detector, mic=None):
        if not events:                         # the first name: heard at once
            return loud
        deadline = time.monotonic() + 1.0      # bounded: a test must never hang on a silent listener
        while not stop() and j.state != "speaking" and time.monotonic() < deadline:
            time.sleep(0.01)                   # the second name arrives while the reply is spoken
        return None if stop() else loud

    monkeypatch.setattr(wake, "listen_for_utterance", listener)

    async def start(seed=None):                         # one listening round: listen, handle the request, speak
        events.append(("listen", j.stop_speaking))
        j.stream = object()
        await j.set_state("listening")
        await asyncio.sleep(0.1)
        j.stream = None
        j.busy = True
        await j.set_state("speaking")
        for _ in range(150):                   # a reply that takes about 3 s unless it is stopped
            if j.stop_speaking:
                events.append("reply stopped")
                break
            await asyncio.sleep(0.02)
        j.busy = False
        await j.set_state("idle")
    j.start_listening = start

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: len([e for e in events if isinstance(e, tuple)]) == 2),
                                   TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)
    tuples = [e for e in events if isinstance(e, tuple)]
    assert len(tuples) == 2, f"the second name did not start listening: {events}"
    assert "reply stopped" in events, f"the speech was not stopped by the second name: {events}"
    assert events.index("reply stopped") < events.index(tuples[1]), events
    assert tuples[1][1] is True, "the second listening round did not follow a stop"


def test_a_voice_name_alone_answers_yes_without_calling_a_model(env, monkeypatch):
    j = env.j
    model_calls = []
    j.brain.ask = lambda *a, **k: model_calls.append(a) or "should not be used"
    started = []

    async def start(seed=None):
        started.append(1)
    j.start_listening = start

    run(env, lambda: asyncio.wait_for(j.handle("Friday.", source="voice"), TIMEOUT))

    assert model_calls == [], "a bare name was sent to a model"
    assert any("Yes?" in str(m) for m in env.sent), "the assistant did not answer Yes?"
    assert started, "the assistant did not start listening once after Yes?"


def test_reply_containing_the_name_does_not_interrupt_itself(env, monkeypatch):
    loud = (0.3 * np.ones(2 * RATE)).astype(np.float32)
    fake_listener([loud], monkeypatch)
    env.transcribe_impl = lambda n: "Friday, it is noon."
    j = env.j
    j.state = "speaking"
    j.busy = True
    j.speaking_text = "Hello Friday, it is noon."
    events = []
    _recording_start(j, events)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: any(m.get("type") == "wake_heard" for m in env.sent)), TIMEOUT)
            await asyncio.sleep(0.1)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)
    assert j.stop_speaking is False, "the reply interrupted itself"
    assert events == [], "the listener started on the assistant's own reply"


def test_other_speech_is_reported_but_does_nothing(env, monkeypatch):
    loud = (0.3 * np.ones(2 * RATE)).astype(np.float32)
    fake_listener([loud], monkeypatch)
    env.transcribe_impl = lambda n: "what time is it"
    j = env.j
    events = []
    _recording_start(j, events)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: any(m.get("type") == "wake_heard" for m in env.sent)), TIMEOUT)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    run(env, body)
    heard = [m for m in env.sent if m.get("type") == "wake_heard"]
    assert heard[0]["matched"] is False
    assert events == []


def test_friday_stop_while_speaking_does_not_listen(env, monkeypatch):
    fake_listener([(0.3 * np.ones(2 * RATE)).astype(np.float32)], monkeypatch)
    env.transcribe_impl = lambda n: "Friday, stop"
    j = env.j
    j.state, j.busy, events = "speaking", True, []
    _recording_start(j, events)

    async def body():
        task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(_until(lambda: j.stop_speaking), TIMEOUT)
            await asyncio.sleep(0.3)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
    run(env, body)
    assert events == []


async def _until(condition):
    while not condition():
        await asyncio.sleep(0.01)


# ---------------------------------------------------------------------------
# h: a request made while busy gets an answer
# ---------------------------------------------------------------------------
def test_busy_request_gets_an_answer(env):
    j = env.j
    j.busy = True

    async def body():
        await asyncio.wait_for(j.handle("hi"), TIMEOUT)
        after_text = len(toasts(env))
        await asyncio.wait_for(j.start_listening(), TIMEOUT)
        return after_text, len(toasts(env))

    after_text, after_talk = run(env, body)
    assert after_text >= 1, "a typed request while busy got no answer"
    assert after_talk >= 2, "the Talk button while busy got no answer"


# ---------------------------------------------------------------------------
# i: the wake word must not share the speaker's stream
# ---------------------------------------------------------------------------
class NoSharedStreamSD:
    """Any use of the shared rec/play/wait calls fails the test. Only InputStream is allowed."""

    @staticmethod
    def rec(*args, **kwargs):
        raise AssertionError("wake word must not call sd.rec (it shares one stream with sd.play)")

    @staticmethod
    def play(*args, **kwargs):
        raise AssertionError("wake listener must not call sd.play")

    @staticmethod
    def wait(*args, **kwargs):
        raise AssertionError("wake listener must not call sd.wait")

    class InputStream:                        # callback style, as wake.MicStream opens it; no blocks come
        def __init__(self, *args, **kwargs):
            self.callback = kwargs.get("callback")

        def start(self):
            pass

        def stop(self):
            pass

        def close(self):
            pass


def test_wake_listener_does_not_use_the_shared_stream(monkeypatch):
    monkeypatch.setattr(wake, "sd", NoSharedStreamSD)
    calls = []

    def stop():
        calls.append(1)
        return len(calls) > 3                 # Talk was pressed after a few blocks

    assert wake.listen_for_utterance(16000, stop, wake.UtteranceDetector(16000)) is None

# ---------------------------------------------------------------------------
# l: the HUD's Test button reports every service, and one failure stops nothing
# ---------------------------------------------------------------------------
class OneSecondMic:
    """Microphone that always reads a steady level; counts how often it was opened."""

    class _Stream:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, n):
            return np.full((n, 1), 0.2, np.float32), False

    def __init__(self):
        self.opened = 0

    def InputStream(self, *args, **kwargs):
        self.opened += 1
        return OneSecondMic._Stream()


class FakeKokoro:
    def __init__(self, fail=False):
        self.fail = fail

    def create(self, text, voice=None, speed=None, lang=None):
        if self.fail:
            raise RuntimeError("kokoro model file is missing")
        return np.zeros(24000, np.float32), 24000


def test_self_test_reports_every_service(env, monkeypatch):
    mic = OneSecondMic()
    monkeypatch.setattr(server, "sd", mic)
    env.transcribe_result = "testing one two three"
    j = env.j
    j.kokoro = FakeKokoro()

    results = run(env, lambda: asyncio.wait_for(j.self_test(), TIMEOUT))

    assert [r["label"] for r in results] == ["Microphone", "Kokoro", "Whisper", "Claude", "llama-server"]
    by = {r["label"]: r for r in results}
    assert all(isinstance(r.get("detail"), str) and r["detail"] for r in results)
    assert by["Microphone"]["state"] in ("ok", "warn")
    assert by["Kokoro"]["state"] == "ok"
    assert by["Whisper"]["state"] == "ok"
    assert by["llama-server"]["state"] == "off"    # the fixture has no llama-server running
    assert by["Claude"]["state"] == "ok"
    assert mic.opened == 1, "the microphone check must open its own stream once"


def test_self_test_keeps_going_when_kokoro_fails(env, monkeypatch):
    monkeypatch.setattr(server, "sd", OneSecondMic())
    env.transcribe_result = ""
    j = env.j
    j.kokoro = FakeKokoro(fail=True)

    results = run(env, lambda: asyncio.wait_for(j.self_test(), TIMEOUT))

    by = {r["label"]: r for r in results}
    assert by["Kokoro"]["state"] == "down"
    for label in ("Microphone", "Whisper", "llama-server", "Claude"):
        assert label in by, f"{label} was not reported after the Kokoro failure"
    assert by["Claude"]["state"] == "ok"


# ---------------------------------------------------------------------------
# k: a second server must say the port is in use
# ---------------------------------------------------------------------------
def test_port_in_use():
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        assert server.port_in_use(port) is True
    finally:
        listener.close()
    assert server.port_in_use(port) is False


# ---------------------------------------------------------------------------
# m: the wake name is always Friday
# ---------------------------------------------------------------------------
def test_system_prompt_names_the_assistant_and_drops_the_film_reference():
    prompt = server.talk.system_prompt("Friday")
    assert "Your name is Friday." in prompt
    assert "ignore that and answer as Friday" in prompt
    assert "like the film" not in prompt


def test_a_typed_reply_is_spoken_without_an_error(env, monkeypatch, caplog):
    """The shared setup must be able to speak: a failed request sleeps 2 s, and the test would still pass."""
    monkeypatch.setattr(server.settings, "engine", lambda: "local")
    monkeypatch.setattr(server.Friday, "_ask_local", lambda self, *a, **k: (None, "All good."))
    run(env, lambda: asyncio.wait_for(env.j.handle("tell me something", source="typed"), TIMEOUT))
    assert "Request failed" not in caplog.text
