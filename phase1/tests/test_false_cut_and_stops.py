"""
A sound in a pause between sentences must not cut the reply just because Gemma writes "Friday" for it: the English
model (small.en, the one the wake word uses) has to hear the name or a stop phrase first. And replies use "." where
the model wrote the Hindi full stop, which the HUD shows like a "|". Fakes only.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_false_cut_and_stops.py
"""

import asyncio
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import hindi      # noqa: E402
import server     # noqa: E402
from test_listening import env, run, TIMEOUT  # noqa: E402,F401  (env is a fixture)


def _barge(env, monkeypatch, english, gemma):
    """One capture during a reply: what small.en hears (kind 'wake') and what Gemma would write for it."""
    def transcribe(whisper, audio, kind="hear", english_only=False, **more):
        return english if kind == "wake" else gemma
    monkeypatch.setattr(server.talk, "transcribe", transcribe)
    j = env.j
    j.state, j.busy, j.current_sentence = "speaking", True, "पहला point यह है."
    answered = []

    async def fake_interrupt(core):
        answered.append(core)
    j._answer_interrupt = fake_interrupt

    async def body():
        await asyncio.wait_for(j._handle_barge(np.zeros(1600, np.float32), j.barge.aborts), TIMEOUT)
        await asyncio.sleep(0.05)
    run(env, body)
    return j, answered


def test_a_name_that_only_gemma_heard_does_not_cut_the_reply(env, monkeypatch):
    j, answered = _barge(env, monkeypatch, english="", gemma="Friday")
    assert j.stop_speaking is False and answered == []


def test_a_name_the_english_model_hears_cuts_the_reply(env, monkeypatch):
    j, _ = _barge(env, monkeypatch, english="Friday stop", gemma="")
    assert j.stop_speaking is True


def test_a_named_request_is_answered_with_what_gemma_wrote(env, monkeypatch):
    j, answered = _barge(env, monkeypatch, english="Friday what is a list", gemma="Friday list क्या होती है")
    assert answered and "क्या" in answered[0]


def test_the_hindi_full_stop_becomes_a_dot():
    assert hindi.plain_stops("यह list है। यह tuple है॥") == "यह list है. यह tuple है."


def test_replies_shown_by_friday_have_no_hindi_full_stop(env):
    run(env, lambda: env.j.say_line("friday", "ठीक है।"))
    assert env.sent[-1]["text"] == "ठीक है."


def test_what_the_user_said_is_left_as_heard(env):
    run(env, lambda: env.j.say_line("you", "ठीक है।"))
    assert env.sent[-1]["text"] == "ठीक है।"


def _exchange(question, answer):
    return [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]


ROMAN_LIST = "1. Content filtering. 2. Collaborative filtering. इसमें aur detail hai jo aap video mein dekh sakte hain."


def test_a_recent_answer_is_never_hidden_from_the_model():
    history = _exchange("समझाओ", ROMAN_LIST) + _exchange("को हेड", "आप क्या पूछ रहे हैं?")
    assert ROMAN_LIST in [m["content"] for m in hindi.clean_history(history)], "point 2 would mean an older list"


def test_an_old_romanised_answer_is_still_left_out():
    history = _exchange("समझाओ", ROMAN_LIST)
    for number in range(hindi.RECENT_EXCHANGES):
        history += _exchange(f"सवाल {number}", "ठीक है.")
    contents = [m["content"] for m in hindi.clean_history(history)]
    assert ROMAN_LIST not in contents and "समझाओ" not in contents
