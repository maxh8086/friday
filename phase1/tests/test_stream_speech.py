"""
Friday speaks the Local reply while it is written (v0.2.20): LocalChat.turn hands each complete sentence to
on_sentence, a worker speaks it at once, and the rest of the reply is spoken when the model returns.
The model is a fake LocalChat.turn and the speech maker a fake Kokoro; no sound card, no llama-server.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_stream_speech.py
"""

import asyncio
import json
import logging
import sys
import threading
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
import local_chat  # noqa: E402
import server      # noqa: E402
import settings    # noqa: E402
import talk        # noqa: E402
import usage_log   # noqa: E402
from test_listening import env, run, TIMEOUT  # noqa: E402,F401  (the shared fixture)


def _handle(env, text="explain the plan in detail"):
    return run(env, lambda: asyncio.wait_for(env.j.handle(text), TIMEOUT))


def _local_speech(env, monkeypatch, stream=True):
    """The Local engine with web search off, a fake speech maker (each sentence is tagged with its index so
    the order it is played in can be read back), and a fake sound device. Returns (spoken, made, events)."""
    monkeypatch.setattr(server.settings, "engine", lambda: "local")
    monkeypatch.setattr(server.settings, "web_search", lambda: "off")
    monkeypatch.setattr(server.settings, "stream_replies", lambda: stream)
    monkeypatch.setattr(server.settings, "sentence_pause", lambda: 0.01)
    monkeypatch.setattr(usage_log, "record", lambda *args, **kwargs: None)
    made, spoken = [], []
    events = {"made": {}, "played": threading.Event()}

    def synthesize(kokoro, text):
        samples = np.zeros(1600, np.float32)
        made.append(text)
        samples[0] = len(made)                       # the tag: which sentence these samples are
        events["made"].setdefault(text, threading.Event()).set()
        return samples, 16000

    def play(samples, rate):
        spoken.append(made[int(samples[0]) - 1])
        events["played"].set()

    monkeypatch.setattr(talk, "synthesize_local", synthesize)
    monkeypatch.setattr(server.sd, "play", play, raising=False)
    monkeypatch.setattr(server.sd, "stop", lambda: None, raising=False)
    return spoken, made, events


def _model(monkeypatch, script):
    """LocalChat.turn becomes a fake model: script(on_sentence, cancel) returns the Turn. Records each call."""
    calls = []

    def turn(self, text, system_prompt, model, context="", web=None, name="", on_sentence=None, cancel=None):
        calls.append({"on_sentence": on_sentence, "cancel": cancel})
        return script(on_sentence, cancel)

    monkeypatch.setattr(local_chat.LocalChat, "turn", turn)
    return calls


def _wait(event, seconds=3.0):
    return event.wait(seconds)


def _stream_threads():
    return [t for t in threading.enumerate() if t.name == "reply-speech" and t.is_alive()]


# ---------------------------------------------------------------------------
# The setting
# ---------------------------------------------------------------------------
def test_stream_replies_is_on_by_default_and_can_be_saved_off(monkeypatch):
    monkeypatch.setattr(settings, "_read_preferences", lambda: {})
    assert settings.stream_replies() is True

    monkeypatch.setattr(settings, "_read_preferences", lambda: {"stream_replies": False})
    assert settings.stream_replies() is False


# ---------------------------------------------------------------------------
# Streaming
# ---------------------------------------------------------------------------
def test_first_sentence_reaches_the_speech_maker_before_the_model_returns(env, monkeypatch):
    spoken, made, events = _local_speech(env, monkeypatch)
    seen_before_return = []

    def script(on_sentence, cancel):
        on_sentence("First sentence here.")
        seen_before_return.append(_wait(events["made"].setdefault("First sentence here.", threading.Event())))
        return local_chat.Turn(reply="First sentence here. Second one.", streamed_chars=len("First sentence here."))

    _model(monkeypatch, script)
    _handle(env)

    assert seen_before_return == [True], "the first sentence must be made while the model is still writing"
    assert spoken == ["First sentence here.", "Second one."]


def test_every_sentence_is_spoken_once_and_in_order(env, monkeypatch):
    spoken, made, events = _local_speech(env, monkeypatch)

    def script(on_sentence, cancel):
        on_sentence("One.")
        on_sentence("Two.")
        return local_chat.Turn(reply="One. Two. Three.", streamed_chars=len("One. Two."))

    _model(monkeypatch, script)
    _handle(env)

    assert spoken == ["One.", "Two.", "Three."]


def test_full_reply_is_in_the_transcript_and_the_log(env, monkeypatch):
    spoken, made, events = _local_speech(env, monkeypatch)
    reply = "One. Two. Three."

    def script(on_sentence, cancel):
        on_sentence("One.")
        return local_chat.Turn(reply=reply, streamed_chars=len("One."))

    _model(monkeypatch, script)
    _handle(env)

    lines = [m for m in env.sent if m.get("type") == "transcript" and m.get("who") == "friday"]
    assert lines and lines[0]["text"] == reply
    rows = [json.loads(line) for line in server.LOG_FILE.read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["friday"] == reply


def test_setting_off_passes_no_on_sentence_and_speaks_the_reply_as_today(env, monkeypatch):
    spoken, made, events = _local_speech(env, monkeypatch, stream=False)
    said = []
    env.j.speak_reply = lambda text: said.append(text)

    def script(on_sentence, cancel):
        return local_chat.Turn(reply="Whole reply.", streamed_chars=0)

    calls = _model(monkeypatch, script)
    _handle(env)

    assert calls[0]["on_sentence"] is None and calls[0]["cancel"] is None
    assert said == ["Whole reply."]


def test_stop_mid_stream_sets_cancel_and_speaks_nothing_more(env, monkeypatch):
    spoken, made, events = _local_speech(env, monkeypatch)
    model = {}

    def script(on_sentence, cancel):
        model["cancel"] = cancel
        on_sentence("One.")
        _wait(events["played"])
        asyncio.run_coroutine_threadsafe(env.j.cancel(), env.j.loop).result(TIMEOUT)   # the Stop button
        _wait(cancel)
        return local_chat.Turn(reply="One. Two.", streamed_chars=len("One."))

    _model(monkeypatch, script)
    _handle(env)

    assert model["cancel"].is_set(), "Stop closes the model request"
    assert spoken == ["One."], "nothing more is spoken after Stop"
    assert env.j.busy is False and env.j.state == "idle"
    assert _stream_threads() == []


def test_error_after_a_spoken_sentence_leaves_idle_and_not_busy(env, monkeypatch):
    spoken, made, events = _local_speech(env, monkeypatch)

    def script(on_sentence, cancel):
        on_sentence("One.")
        _wait(events["played"])
        raise local_chat.LocalError("The local model stopped.")

    _model(monkeypatch, script)
    _handle(env)

    assert spoken == ["One."]
    assert env.j.state == "idle"
    assert env.j.busy is False
    assert env.j.reply_stream is None
    assert _stream_threads() == [], "the speaking worker is stopped and joined"


def test_streamed_chars_none_speaks_only_unsaid_sentences_and_logs_one_warning(env, monkeypatch, caplog):
    spoken, made, events = _local_speech(env, monkeypatch)
    caplog.set_level(logging.WARNING)

    def script(on_sentence, cancel):
        on_sentence("One.")
        return local_chat.Turn(reply="Changed. One. Two.", streamed_chars=None)

    _model(monkeypatch, script)
    _handle(env)

    assert spoken == ["One.", "Changed.", "Two."]   # "One." is not said twice; nothing is lost
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1


def test_streamed_chars_zero_speaks_the_whole_reply(env, monkeypatch):
    spoken, made, events = _local_speech(env, monkeypatch)

    def script(on_sentence, cancel):
        return local_chat.Turn(reply="Only one.", streamed_chars=0)

    _model(monkeypatch, script)
    _handle(env)

    assert spoken == ["Only one."]
    assert _stream_threads() == []


def test_a_streamed_reply_starts_with_a_fresh_false_alarm_count(env, monkeypatch):
    spoken, made, events = _local_speech(env, monkeypatch)
    env.j.false_alarms = 3                           # left over from an earlier reply
    seen = []

    def script(on_sentence, cancel):
        seen.append(env.j.false_alarms)
        return local_chat.Turn(reply="Hello.", streamed_chars=0)

    _model(monkeypatch, script)
    _handle(env)

    assert seen == [0]


def test_stop_before_the_first_words_says_stopped_not_no_answer(env, monkeypatch):
    spoken, made, events = _local_speech(env, monkeypatch)

    def script(on_sentence, cancel):
        asyncio.run_coroutine_threadsafe(env.j.cancel(), env.j.loop).result(TIMEOUT)   # the Stop button
        _wait(cancel)
        raise local_chat.LocalError("The local model gave no answer. Try again.")

    _model(monkeypatch, script)
    _handle(env)

    said = [row["text"] for row in env.j.history if row.get("who") == "friday"]
    assert said[-1] == "Stopped."
    assert spoken == []
    assert env.j.busy is False and env.j.state == "idle"


def test_a_reply_whose_start_was_tidied_still_has_its_rest_spoken(env, monkeypatch):
    spoken, made, events = _local_speech(env, monkeypatch)

    def script(on_sentence, cancel):
        on_sentence("Friday: Here is the plan.")       # the finished reply drops the leading "Friday:"
        _wait(events["played"])
        return local_chat.Turn(reply="Here is the plan. Then we test it.", streamed_chars=None)

    _model(monkeypatch, script)
    _handle(env)

    assert spoken == ["Friday: Here is the plan.", "Then we test it."], "the rest is spoken, nothing twice"
