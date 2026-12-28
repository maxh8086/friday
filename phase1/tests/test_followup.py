"""
Follow-up listening and speech speed (server.py, settings.py, talk.py).

After a reply to a voice request, Friday listens for a follow-up for FOLLOWUP_SECONDS without
the wake word. Speech speed: a preference (1.0, 1.25, 1.5; default 1.25) for Kokoro.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_followup.py
No microphone or speaker is used: the fakes and the env fixture come from test_listening.py.
"""

import asyncio
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server      # noqa: E402
import settings    # noqa: E402
import talk        # noqa: E402
from test_listening import env, run, toasts, speech, silence, _until, TIMEOUT   # noqa: F401,E402

RATE = 24000
REAL_FOLLOW_UP = settings.follow_up       # captured before any fixture patches it


@pytest.fixture(autouse=True)
def prefs_file(tmp_path, monkeypatch):
    """Preferences go to a temporary file, never to data\\preferences.json."""
    path = tmp_path / "preferences.json"
    monkeypatch.setattr(settings, "PREFERENCES_FILE", path)
    return path


@pytest.fixture
def follow_on(env, monkeypatch):
    """The follow-up window is on (the env fixture turns it off for the Talk-only tests)."""
    monkeypatch.setattr(server.settings, "follow_up", REAL_FOLLOW_UP)
    # a Local reply is spoken by its streaming worker, which makes sentences with the speech maker: silent here
    monkeypatch.setattr(server.talk, "synthesize_local", lambda kokoro, text: (np.zeros(1600, np.float32), 16000))
    return env


def window_opens(state):
    """Every time the HUD was told a follow-up window opened."""
    return [m for m in state.sent if m.get("type") == "listen_kind" and m.get("follow_up") is True]


def friday_lines(state):
    return [line for line in state.j.history if line.get("who") == "friday"]


# ---------------------------------------------------------------------------
# Follow-up: when the window opens
# ---------------------------------------------------------------------------
def test_voice_reply_opens_a_follow_up_without_the_wake_word(follow_on):
    env = follow_on
    env.blocks = silence(25.0)              # nothing said in the window (FOLLOWUP_SECONDS is 20)
    j = env.j

    async def body():
        await asyncio.wait_for(j.handle("what time is it", source="voice"), TIMEOUT)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)

    run(env, body)
    assert window_opens(env), "no follow-up window opened after a voice reply"


def test_typed_request_opens_no_window(follow_on):
    env = follow_on
    env.blocks = silence(10.0)
    j = env.j

    async def body():
        await asyncio.wait_for(j.handle("what time is it"), TIMEOUT)   # typed
        await asyncio.sleep(0.6)

    run(env, body)
    assert window_opens(env) == []
    assert j.stream is None


def test_barge_in_by_name_opens_no_follow_up_window(follow_on):
    """The reply was stopped by the wake name: the wake listener starts its own round, so no window."""
    env = follow_on
    env.blocks = silence(10.0)
    j = env.j

    def speak_interrupted(text):
        j.stop_speaking = True
    j.speak_reply = speak_interrupted

    async def body():
        await asyncio.wait_for(j.handle("what time is it", source="voice"), TIMEOUT)
        await asyncio.sleep(0.6)

    run(env, body)
    assert window_opens(env) == []
    assert j.stream is None


def test_preference_off_opens_no_window(env, monkeypatch):
    monkeypatch.setattr(server.settings, "follow_up", REAL_FOLLOW_UP)
    settings.save_follow_up(False)
    assert settings.follow_up() is False
    env.blocks = silence(10.0)
    j = env.j

    async def body():
        await asyncio.wait_for(j.handle("what time is it", source="voice"), TIMEOUT)
        await asyncio.sleep(0.6)

    run(env, body)
    assert window_opens(env) == []


def test_follow_up_defaults_to_on():
    assert REAL_FOLLOW_UP() is True


# ---------------------------------------------------------------------------
# Follow-up: what happens inside the window
# ---------------------------------------------------------------------------
def test_silence_in_the_window_goes_idle_with_no_toast_and_no_model_call(follow_on):
    env = follow_on
    env.blocks = silence(25.0)              # more than the 20 s window: it closes on its own budget
    j = env.j
    heard, model_calls = [], []

    async def hear(audio):
        heard.append(len(audio))
        return ""
    j.hear = hear
    j.brain.ask = lambda *a, **k: model_calls.append(a) or "x"

    async def body():
        await asyncio.wait_for(j.handle("what time is it", source="voice"), TIMEOUT)
        after_reply = len(model_calls)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)
        return after_reply

    after_reply = run(env, body)
    assert window_opens(env), "the window did not open"
    assert heard == [], "silence was sent to hearing"
    assert len(model_calls) == after_reply, "silence caused a model call"
    assert toasts(env) == [], "silence showed a toast"
    assert j.state == "idle"


def test_speech_in_the_window_is_handled_and_a_closing_word_ends_it(follow_on):
    env = follow_on
    env.blocks = speech(1.0) + silence(6.0)     # the same audio for every window
    env.transcribe_impl = lambda n: {1: "what time is it", 2: "thanks"}.get(n, "")
    j = env.j

    async def body():
        await asyncio.wait_for(j.start_listening(), TIMEOUT)     # Talk press: the first request
        await asyncio.wait_for(_until(lambda: len(env.transcribe_calls) == 2 and j.stream is None
                                      and j.state == "idle"), TIMEOUT)

    run(env, body)
    assert any(line.get("text") == "what time is it" for line in j.history if line.get("who") == "you")
    assert len(friday_lines(env)) == 1, "the follow-up was not answered once, or the closing word was answered"
    assert len(window_opens(env)) == 1, "the window did not open once after the reply; 'thanks' closed it"


def test_closing_phrase_ends_the_window_with_no_model_call(follow_on):
    env = follow_on
    env.blocks = speech(1.0) + silence(6.0)
    env.transcribe_result = "Friday, thanks."
    j = env.j
    model_calls = []
    j.brain.ask = lambda *a, **k: model_calls.append(a) or "x"

    async def body():
        await asyncio.wait_for(j.handle("tell me a story about cats", source="voice"), TIMEOUT)
        after_reply = len(model_calls)
        await asyncio.wait_for(_until(lambda: len(env.transcribe_calls) == 1 and j.stream is None
                                      and j.state == "idle"), TIMEOUT)
        return after_reply

    after_reply = run(env, body)
    assert len(env.transcribe_calls) == 1, "the window did not hear the closing phrase"
    assert len(model_calls) == after_reply, "a closing phrase reached the model"
    assert j.state == "idle"


def test_short_noise_in_the_window_is_ignored_and_listens_again(follow_on):
    env = follow_on
    env.blocks = speech(1.0) + silence(6.0)
    env.transcribe_impl = lambda n: {1: "okay", 2: "thanks"}.get(n, "")   # one word, then a closing word
    j = env.j

    async def body():
        await asyncio.wait_for(j.handle("tell me a story about cats", source="voice"), TIMEOUT)
        replies = len(friday_lines(env))
        await asyncio.wait_for(_until(lambda: len(env.transcribe_calls) == 2 and j.stream is None
                                      and j.state == "idle"), TIMEOUT)
        return replies

    replies = run(env, body)
    assert len(friday_lines(env)) == replies, "one-word noise got an answer"
    assert not any(line.get("text") == "okay" for line in j.history), "the noise was shown as a request"
    assert len(window_opens(env)) == 2, "the noise did not keep the window open for another listen"
    assert toasts(env) == []


def test_empty_transcript_in_the_window_keeps_it_open(follow_on):
    env = follow_on
    env.blocks = speech(1.0) + silence(6.0)
    env.transcribe_impl = lambda n: {1: "", 2: "thanks"}.get(n, "")     # noise that transcribes to nothing
    j = env.j

    async def body():
        await asyncio.wait_for(j.handle("tell me a story about cats", source="voice"), TIMEOUT)
        await asyncio.wait_for(_until(lambda: len(env.transcribe_calls) == 2 and j.stream is None
                                      and j.state == "idle"), TIMEOUT)

    run(env, body)
    assert len(window_opens(env)) == 2, "an empty transcript closed the window"
    assert len(friday_lines(env)) == 1, "the noise was answered"


def test_stop_opens_the_follow_up_window_after_the_reply(follow_on):
    """Stop (or Esc) cuts the reply; the follow-up window still opens once the reply has ended."""
    env = follow_on
    env.blocks = silence(25.0)
    j = env.j

    def speak_stopped(text):
        j.window_wanted = True                  # what cancel(window=True) sets while the reply is speaking
        j.stop_speaking = True
    j.speak_reply = speak_stopped

    async def body():
        await asyncio.wait_for(j.handle("what time is it", source="voice"), TIMEOUT)
        await asyncio.sleep(0.6)

    run(env, body)
    assert len(window_opens(env)) == 1, "Stop did not open the follow-up window"


# ---------------------------------------------------------------------------
# Speech speed
# ---------------------------------------------------------------------------
def test_speech_speed_defaults_to_1_25_and_saves_only_the_choices():
    assert settings.speech_speed() == 1.25
    settings.save_speech_speed(1.5)
    assert settings.speech_speed() == 1.5
    with pytest.raises(ValueError):
        settings.save_speech_speed(2.0)
    assert settings.speech_speed() == 1.5


class RecordingKokoro:
    def __init__(self):
        self.speeds = []

    def create(self, text, voice=None, speed=None, lang=None):
        self.speeds.append(speed)
        return np.zeros(2400, np.float32), 24000


def test_kokoro_speed_is_talk_speed_times_the_preference(monkeypatch):
    monkeypatch.setattr(settings, "voice_effect", lambda: "off")
    kokoro = RecordingKokoro()
    settings.save_speech_speed(1.5)
    talk.synthesize_local(kokoro, "hello there")
    settings.save_speech_speed(1.0)
    talk.synthesize_local(kokoro, "hello there")
    assert kokoro.speeds[0] == pytest.approx(talk.SPEED * 1.5)
    assert kokoro.speeds[1] == pytest.approx(talk.SPEED)
