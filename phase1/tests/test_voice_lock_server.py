"""
Server-level tests for the caller voice lock: every path that goes back to idle must end the lock, and the
safety net ends a lock nothing else will end. The env fixture is test_listening's (fake microphone, fake
models); the lock is replaced by FakeLock, so no speaker model is used.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_voice_lock_server.py
"""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import server  # noqa: E402
from test_listening import TIMEOUT, env, run, silence, speech  # noqa: E402,F401  (env is a fixture)


class FakeLock:
    """Records what the server does to the lock. accepts() answers with the value it was given."""

    available = True

    def __init__(self, locked=True, accept=True):
        self.locked = locked
        self.accept = accept
        self.calls = []

    def start(self, audio, rate, skip_head=0.0):
        self.calls.append("start")
        self.locked = True
        return True

    def add_command(self, audio, rate):
        self.calls.append("command")
        return True

    def accepts(self, audio, rate, names_friday=False, skip_head=0.0):
        self.calls.append("accepts")
        return self.accept

    def end(self):
        self.calls.append("end")
        self.locked = False


def last_lock_message(state):
    locks = [m for m in state.sent if m.get("type") == "voice_lock"]
    return locks[-1] if locks else None


def test_didnt_catch_that_ends_the_lock(env):
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = ""
    env.j.voice_lock = FakeLock(locked=True)

    async def body():
        await asyncio.wait_for(env.j.start_listening(), TIMEOUT)
    run(env, body)

    assert env.j.voice_lock.locked is False
    assert env.j.state == "idle"
    assert last_lock_message(env)["locked"] is False


def test_a_failed_request_ends_the_lock(env):
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = "what time is it"
    env.j.voice_lock = FakeLock(locked=True)

    async def broken_say_line(*args, **kwargs):
        raise RuntimeError("boom")
    env.j.say_line = broken_say_line

    async def body():
        await asyncio.wait_for(env.j.start_listening(), TIMEOUT)
    run(env, body)

    assert env.j.voice_lock.locked is False
    assert env.j.state == "idle"


def test_a_microphone_that_fails_to_open_ends_the_lock(env, monkeypatch):
    def broken_stream(**kwargs):
        raise OSError("no microphone")
    monkeypatch.setattr(server, "sd", SimpleNamespace(InputStream=broken_stream))
    env.j.voice_lock = FakeLock(locked=True)

    async def body():
        return await asyncio.wait_for(env.j._open_microphone(), TIMEOUT)
    result = run(env, body)

    assert result is False
    assert env.j.voice_lock.locked is False


def test_a_follow_up_that_is_not_opened_ends_the_lock(env, monkeypatch):
    monkeypatch.setattr(server, "FOLLOWUP_DELAY_SECONDS", 0.0)
    env.j.voice_lock = FakeLock(locked=True)
    env.j.hold.set()                                  # a barge-in holds the speech: no window opens

    async def body():
        await asyncio.wait_for(env.j._open_follow_up(), TIMEOUT)
    run(env, body)

    assert env.j.voice_lock.locked is False
    assert env.j.stream is None


def test_close_the_conversation_ends_the_lock_before_idle(env, monkeypatch):
    env.j.voice_lock = FakeLock(locked=True)

    async def body():
        await asyncio.wait_for(env.j.handle("close the conversation", source="voice"), TIMEOUT)
    run(env, body)

    assert env.j.voice_lock.locked is False
    assert last_lock_message(env)["locked"] is False          # the HUD no longer shows "Locked to caller"


def test_safety_net_ends_a_lock_with_friday_idle_and_nothing_pending(env):
    env.j.voice_lock = FakeLock(locked=True)
    env.j.state = "idle"
    env.j._end_stale_lock()
    assert env.j.voice_lock.locked is False


def test_safety_net_keeps_the_lock_while_a_follow_up_is_due(env):
    env.j.voice_lock = FakeLock(locked=True)
    env.j.state = "idle"
    env.j.follow_pending = True
    env.j._end_stale_lock()
    assert env.j.voice_lock.locked is True


def test_an_interrupt_keeps_the_lock_for_its_request(env):
    env.j.voice_lock = FakeLock(locked=True)
    env.j.keep_lock = True
    env.j._end_turn_lock(keep=False)                  # the interrupted reply ends, its request follows
    assert env.j.voice_lock.locked is True
    assert env.j.keep_lock is False                   # consumed: the request's own end will end the lock
    env.j._end_turn_lock(keep=False)
    assert env.j.voice_lock.locked is False
