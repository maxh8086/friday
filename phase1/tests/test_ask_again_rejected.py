"""
Ask again when Gemma's transcript was rejected (server.py).

When small.en heard the clip because Gemma's reply was rejected, Friday does not send the words to a model: it says
and shows one fixed line and listens again. Commands, yes or no answers, closing and hold words and pauses are not
asked again. Busy, down, timeout and error fallbacks are unchanged.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_ask_again_rejected.py
No microphone or speaker is used: the fakes and the env fixture come from test_listening.py.
"""

import asyncio
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import hindi        # noqa: E402
import mute_command  # noqa: E402
import server        # noqa: E402
import settings      # noqa: E402
from test_listening import env, run, silence, _until, TIMEOUT   # noqa: F401,E402

ASK_AGAIN = "माफ़ कीजिए, साफ़ सुनाई नहीं दिया। दोबारा बोलिए।"
REAL_FOLLOW_UP = settings.follow_up


@pytest.fixture(autouse=True)
def prefs_file(tmp_path, monkeypatch):
    """Preferences go to a temporary file, never to data\\preferences.json."""
    monkeypatch.setattr(settings, "PREFERENCES_FILE", tmp_path / "preferences.json")


@pytest.fixture
def follow_on(env, monkeypatch):
    monkeypatch.setattr(server.settings, "follow_up", REAL_FOLLOW_UP)
    monkeypatch.setattr(server.talk, "synthesize_local", lambda kokoro, text: (np.zeros(1600, np.float32), 16000))
    return env


def friday_texts(state):
    return [line["text"] for line in state.j.history if line.get("who") == "friday"]


def test_the_constant_is_the_agreed_line():
    assert server.ASK_AGAIN_LINE == ASK_AGAIN


def test_rejected_hearing_asks_again_and_does_not_call_a_model(follow_on):
    env = follow_on
    env.blocks = silence(25.0)
    j = env.j

    async def body():
        j.hear_info = ("rejected", "gemma")
        await asyncio.wait_for(j._followup_heard("what is the weather in Delhi today"), TIMEOUT)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)

    run(env, body)
    assert hindi.plain_stops(ASK_AGAIN) in friday_texts(env)     # the transcript keeps the danda as a full stop


def test_a_normal_hearing_is_answered_as_before(follow_on):
    env = follow_on
    env.blocks = silence(25.0)
    j = env.j

    async def body():
        j.hear_info = ("", "whisper")
        await asyncio.wait_for(j._followup_heard("what is the weather in Delhi today"), TIMEOUT)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)

    run(env, body)
    assert ASK_AGAIN not in friday_texts(env)


@pytest.mark.parametrize("text", ["mute yourself", "अपने आप को म्यूट करो"])
def test_mute_commands_are_not_asked_again(follow_on, text):
    env = follow_on
    env.blocks = silence(25.0)
    j = env.j

    async def body():
        j.hear_info = ("rejected", "gemma")
        await asyncio.wait_for(j._followup_heard(text), TIMEOUT)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)

    run(env, body)
    assert ASK_AGAIN not in friday_texts(env)
    assert hindi.plain_stops(mute_command.reply(mute_command.phrase(text))) in friday_texts(env)


@pytest.mark.parametrize("text", ["बस करो", "chup raho", "रुक जाओ"])
def test_closing_and_hold_words_are_not_asked_again(follow_on, text):
    env = follow_on
    env.blocks = silence(25.0)
    j = env.j

    async def body():
        j.hear_info = ("rejected", "gemma")
        await asyncio.wait_for(j._followup_heard(text), TIMEOUT)
        await asyncio.sleep(0.2)

    run(env, body)
    assert ASK_AGAIN not in friday_texts(env)


def test_the_decision_follows_the_hearing_fallback(follow_on):
    """The check both voice paths use: only a rejected hearing of a plain request asks again."""
    j = follow_on.j
    j.hear_info = ("rejected", "gemma")
    assert j._ask_again_due("what is the weather in Delhi today") is True
    j.hear_info = ("busy", "whisper")
    assert j._ask_again_due("what is the weather in Delhi today") is False
    j.hear_info = ("", "whisper")
    assert j._ask_again_due("what is the weather in Delhi today") is False


# ----- the limit: two asks, then the give-up line -------------------------------

GIVE_UP = hindi.plain_stops(server.GIVE_UP_LINE)
REQUEST = "what is the weather in Delhi today"


def test_the_limit_constants_are_the_agreed_ones():
    assert server.ASK_AGAIN_LIMIT == 2
    assert server.ASK_AGAIN_RESET_SECONDS == 60
    assert server.GIVE_UP_LINE == "मैं अब भी ठीक से सुन नहीं पा रही। मैंने जो सुना वह ऊपर लिखा है, कृपया type करके भेज दीजिए।"


def test_two_asks_then_give_up_and_the_count_starts_again(follow_on):
    env = follow_on
    j = env.j

    async def body():
        for _ in range(4):
            await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)

    run(env, body)
    texts = friday_texts(env)
    assert texts.count(hindi.plain_stops(ASK_AGAIN)) == 3
    assert texts.count(GIVE_UP) == 1
    assert texts.index(GIVE_UP) == 2          # the third ask gives up; the fourth asks again as the first did
    assert texts[3] == hindi.plain_stops(ASK_AGAIN)


def test_no_follow_up_listen_after_give_up_and_the_lock_ends(follow_on):
    env = follow_on
    j = env.j
    env.blocks = silence(25.0)

    async def body():
        for _ in range(2):
            await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)
        streams_before = len(env.streams)
        j.hear_info = ("rejected", "gemma")
        await asyncio.wait_for(j._followup_heard(REQUEST), TIMEOUT)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)
        assert len(env.streams) == streams_before      # the give-up opened no window and no listen
        assert j.voice_lock.locked is False

    run(env, body)
    assert GIVE_UP in friday_texts(env)


def test_a_normal_request_between_resets_the_count(follow_on):
    env = follow_on
    j = env.j

    async def body():
        await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)
        await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)
        await asyncio.wait_for(j.handle(REQUEST, ask_again=False), TIMEOUT)
        await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)
        await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)

    run(env, body)
    texts = friday_texts(env)
    assert texts.count(GIVE_UP) == 0
    assert texts.count(hindi.plain_stops(ASK_AGAIN)) == 4


def test_more_than_sixty_seconds_resets_the_count(follow_on):
    env = follow_on
    j = env.j

    async def body():
        await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)
        await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)
        j._ask_again_at -= 61                       # the last ask was more than 60 s ago
        await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)

    run(env, body)
    texts = friday_texts(env)
    assert texts.count(GIVE_UP) == 0
    assert texts.count(hindi.plain_stops(ASK_AGAIN)) == 3


def test_sixty_seconds_or_less_does_not_reset_the_count(follow_on):
    env = follow_on
    j = env.j

    async def body():
        await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)
        await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)
        j._ask_again_at -= 59
        await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)

    run(env, body)
    assert friday_texts(env).count(GIVE_UP) == 1


def test_the_give_up_leaves_the_mute_state_unchanged(follow_on, monkeypatch):
    env = follow_on
    j = env.j
    calls = []
    monkeypatch.setattr(j, "set_mute", lambda muted: calls.append(muted) or asyncio.sleep(0))
    assert j.muted is False

    async def body():
        for _ in range(3):
            await asyncio.wait_for(j.handle(REQUEST, ask_again=True), TIMEOUT)

    run(env, body)
    assert GIVE_UP in friday_texts(env)
    assert j.muted is False
    assert calls == []                              # not muted, unlike "mute yourself"
