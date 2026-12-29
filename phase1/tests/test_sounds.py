"""
Tests for the listening sounds (sounds.py) and their wiring: settings.py, the voice_save and settings
messages in server.py, and the checkbox in hud/index.html.

No sound card is used: sounds.sd is replaced by a fake that records what would be played.
The round tests use the listening fixture from test_listening.py (a real server.Friday with a fake microphone).

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_sounds.py
"""

import asyncio
import logging
import re
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server     # noqa: E402
import settings   # noqa: E402
import sounds     # noqa: E402
from test_listening import env, run, speech, silence   # noqa: F401,E402  (fixture: fake microphone and server)

PAGE = Path(__file__).parent.parent / "hud" / "index.html"
SERVER = Path(__file__).parent.parent / "server.py"
TIMEOUT = 5


class RecordingStream:
    def __init__(self, owner):
        self.owner = owner
        self.written = []

    def start(self):
        pass

    def write(self, samples):
        if self.owner.fail:
            raise OSError("no output device")
        self.written.append(np.asarray(samples, dtype=np.float32).ravel().copy())

    def stop(self):
        pass

    def close(self):
        pass


class RecordingSD:
    """Stands in for sounddevice: only OutputStream exists, so a call to play, stop or wait would fail."""

    def __init__(self, fail=False):
        self.fail = fail
        self.streams = []

    def OutputStream(self, samplerate=None, channels=None, dtype=None, **_):
        stream = RecordingStream(self)
        self.streams.append(stream)
        return stream


def played_samples(fake):
    assert len(fake.streams) == 1, "exactly one output stream is expected"
    return np.concatenate(fake.streams[0].written)


def peak_hz(samples):
    spectrum = np.abs(np.fft.rfft(samples))
    return float(np.fft.rfftfreq(len(samples), 1 / sounds.RATE)[spectrum.argmax()])


@pytest.fixture
def fake_sd(monkeypatch):
    fake = RecordingSD()
    monkeypatch.setattr(sounds, "sd", fake)
    monkeypatch.setattr(sounds, "_warned", False)
    return fake


# ---------------------------------------------------------------------------
# The tones
# ---------------------------------------------------------------------------
def test_ready_is_a_soft_two_note_chime_rising(fake_sd):
    sounds.ready()
    samples = played_samples(fake_sd)

    assert 0.35 < len(samples) / sounds.RATE < 0.45, "short: under half a second"
    assert 0.24 <= float(np.abs(samples).max()) <= 0.2501, "gentle level, as picked from the sample"
    assert abs(float(samples[0])) < 1e-3 and abs(float(samples[-1])) < 1e-3, "faded in and out: no click"
    assert abs(peak_hz(samples[:int(0.08 * sounds.RATE)]) - 659.3) < 30, "first note"
    assert abs(peak_hz(samples[-int(0.2 * sounds.RATE):]) - 987.8) < 30, "second, higher note"


def test_done_is_one_short_low_tone(fake_sd):
    sounds.done()
    samples = played_samples(fake_sd)

    assert len(samples) / sounds.RATE < 0.15
    assert 0.19 <= float(np.abs(samples).max()) <= 0.2001
    assert abs(float(samples[0])) < 1e-3 and abs(float(samples[-1])) < 1e-3
    assert abs(peak_hz(samples) - 440) < 30


def test_tones_use_their_own_output_stream_and_never_sd_play(fake_sd):
    sounds.ready()
    sounds.done()

    assert len(fake_sd.streams) == 2, "each tone opens its own output stream"


# ---------------------------------------------------------------------------
# Setting off, and failures
# ---------------------------------------------------------------------------
def test_setting_off_plays_nothing(fake_sd, monkeypatch):
    monkeypatch.setattr(settings, "sounds", lambda: False)

    sounds.ready()
    sounds.done()

    assert fake_sd.streams == []


def test_failing_stream_does_not_raise_and_logs_once(monkeypatch, caplog):
    fake = RecordingSD(fail=True)
    monkeypatch.setattr(sounds, "sd", fake)
    monkeypatch.setattr(sounds, "_warned", False)

    with caplog.at_level(logging.WARNING, logger="friday.sounds"):
        sounds.ready()
        sounds.done()
        sounds.ready()

    assert len([r for r in caplog.records if r.name == "friday.sounds"]) == 1


# ---------------------------------------------------------------------------
# The setting
# ---------------------------------------------------------------------------
def test_sounds_setting_is_on_unless_switched_off():
    assert settings.sounds() is True
    settings.save_sounds(False)
    assert settings.sounds() is False
    settings.save_sounds(True)
    assert settings.sounds() is True


def test_settings_message_carries_sounds(env):
    assert env.j.settings_message()["sounds"] is True
    settings.save_sounds(False)
    assert env.j.settings_message()["sounds"] is False


def test_voice_save_stores_sounds():
    text = SERVER.read_text(encoding="utf-8")

    assert re.search(r'if msg\.get\("sounds"\) is not None:\s*settings\.save_sounds\(msg\["sounds"\]\)', text)


# ---------------------------------------------------------------------------
# The HUD checkbox, read as text (like test_hud_layout.py)
# ---------------------------------------------------------------------------
def test_hud_has_a_listening_sounds_checkbox_next_to_interrupt_and_is_wired():
    text = PAGE.read_text(encoding="utf-8")

    assert '<label class="check"><input id="set-sounds" type="checkbox"> Listening sounds</label>' in text
    assert text.index('id="set-sounds"') - text.index('id="talk-interrupt"') < 200, "next to the talk-interrupt box"
    assert "if (typeof m.sounds === 'boolean') $('set-sounds').checked = m.sounds;" in text
    assert "$('set-sounds').onchange = e => send({ type: 'voice_save', sounds: e.target.checked });" in text


# ---------------------------------------------------------------------------
# The rounds: where the tones fall in server.py
# ---------------------------------------------------------------------------
class SpyDevice:
    """Records when the microphone opens and closes, next to the tones and the state changes."""

    def __init__(self, inner, events):
        self.inner = inner
        self.events = events

    def InputStream(self, **kwargs):
        self.events.append("stream")
        stream = self.inner.InputStream(**kwargs)
        close = stream.close

        def closing():
            self.events.append("closed")
            close()
        stream.close = closing
        return stream


def spy(env, monkeypatch):
    events = []
    j = env.j
    monkeypatch.setattr(sounds, "ready", lambda: events.append("ready"))
    monkeypatch.setattr(sounds, "done", lambda: events.append("done"))
    monkeypatch.setattr(server, "sd", SpyDevice(server.sd, events))
    set_state = j.set_state

    async def recording_state(state):
        events.append(("state", state))
        await set_state(state)
    j.set_state = recording_state
    return events


def test_ready_plays_on_a_talk_press_before_the_microphone_opens(env, monkeypatch):
    events = spy(env, monkeypatch)
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = "what time is it"

    run(env, lambda: asyncio.wait_for(env.j.start_listening(), TIMEOUT))

    assert events.count("ready") == 1
    assert events.index("ready") < events.index("stream")


def test_no_ready_on_a_follow_up_round(env, monkeypatch):
    events = spy(env, monkeypatch)
    env.j.follow_up_round = True
    env.blocks = silence(10.0)

    run(env, lambda: asyncio.wait_for(env.j.start_listening(), TIMEOUT))

    assert "stream" in events, "the follow-up window does open the microphone"
    assert "ready" not in events


def test_no_ready_when_the_open_is_refused(env, monkeypatch):
    events = spy(env, monkeypatch)
    env.j.busy = True

    run(env, lambda: asyncio.wait_for(env.j.start_listening(), TIMEOUT))

    assert "ready" not in events and "stream" not in events


def test_no_ready_while_another_press_is_already_opening(env, monkeypatch):
    events = spy(env, monkeypatch)
    env.j.opening = True

    opened = run(env, lambda: env.j._open_microphone(ready_tone=True))

    assert opened is False
    assert "ready" not in events and "stream" not in events


def test_done_plays_after_the_stream_closes_and_before_working_on_silence(env, monkeypatch):
    events = spy(env, monkeypatch)
    env.blocks = speech(1.0) + silence(3.0)
    env.transcribe_result = "what time is it"

    run(env, lambda: asyncio.wait_for(env.j.start_listening(), TIMEOUT))

    assert events.count("done") == 1
    assert events.index("closed") < events.index("done") < events.index(("state", "working"))


def test_done_plays_when_the_talk_button_sends(env, monkeypatch):
    events = spy(env, monkeypatch)
    env.blocks = speech(1.0)
    env.transcribe_result = ""

    async def body():
        opened = await env.j._open_microphone(ready_tone=False)
        assert opened is True
        env.j.sent_by_hand = True
        await asyncio.wait_for(env.j.stop_listening(), TIMEOUT)
    run(env, body)

    assert events.count("done") == 1
    assert events.index("closed") < events.index("done")


def test_no_done_when_nothing_is_heard(env, monkeypatch):
    events = spy(env, monkeypatch)
    env.blocks = silence(10.0)

    run(env, lambda: asyncio.wait_for(env.j.start_listening(), TIMEOUT))

    assert "stream" in events
    assert "done" not in events


def test_no_done_on_cancel(env, monkeypatch):
    events = spy(env, monkeypatch)
    env.blocks = speech(1.0)

    async def body():
        assert await env.j._open_microphone(ready_tone=False) is True
        await asyncio.wait_for(env.j.stop_listening(cancel=True), TIMEOUT)
    run(env, body)

    assert "closed" in events
    assert "done" not in events


def test_no_done_on_a_dead_microphone(env, monkeypatch):
    events = spy(env, monkeypatch)
    monkeypatch.setattr(server, "NO_AUDIO_SECONDS", 0.3)
    env.blocks = []

    run(env, lambda: asyncio.wait_for(env.j.start_listening(), TIMEOUT))

    assert "stream" in events
    assert "done" not in events
