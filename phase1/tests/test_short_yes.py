"""
A short "yes" from another voice must not confirm an open question (v0.2.65). voicelock.snapshot / confirms
(the print kept with a question) and the server's guard. Fake embedder only: each clip carries its voice in its
first two samples. No model, no microphone.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_short_yes.py
"""

import asyncio
import math
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import voicelock  # noqa: E402
from test_listening import env, run, TIMEOUT, RATE  # noqa: E402,F401  (the shared fixture)

ASKER = (1.0, 0.0)        # the voice that locked the conversation
OTHER = (0.0, 1.0)        # another person: cosine 0 against the asker


def clip(seconds, vx, vy):
    """A steady voiced clip whose voice is (vx, vy)."""
    audio = np.full(int(seconds * RATE), 0.3, np.float32)
    audio[0], audio[1] = vx, vy
    return audio


def fake_embed(audio, rate):
    return np.array([audio[0], audio[1]], np.float64)


def locked_lock(seconds=1.2, voice=ASKER):
    lock = voicelock.VoiceLock(fake_embed)
    assert lock.start(clip(seconds, *voice), RATE) is True
    return lock


# ---------------------------------------------------------------------------
# voicelock: snapshot and confirms
# ---------------------------------------------------------------------------
def test_snapshot_is_none_when_not_locked():
    assert voicelock.VoiceLock(fake_embed).snapshot() is None
    assert voicelock.VoiceLock(None).snapshot() is None


def test_confirms_short_clip_without_the_name_is_refused_even_from_the_same_voice():
    lock = locked_lock()
    print_ = lock.snapshot()
    assert lock.confirms(print_, clip(0.4, *ASKER), RATE, names_friday=False) is False


def test_confirms_short_clip_with_the_name_and_a_match_is_accepted():
    lock = locked_lock()
    print_ = lock.snapshot()
    assert lock.confirms(print_, clip(0.4, *ASKER), RATE, names_friday=True) is True


def test_confirms_long_clip_that_matches_is_accepted():
    lock = locked_lock()
    print_ = lock.snapshot()
    assert lock.confirms(print_, clip(1.5, *ASKER), RATE) is True


def test_confirms_long_clip_from_another_voice_is_refused():
    lock = locked_lock()
    print_ = lock.snapshot()
    assert lock.confirms(print_, clip(1.5, *OTHER), RATE) is False


def test_confirms_still_works_after_the_lock_ends():
    lock = locked_lock()
    print_ = lock.snapshot()
    lock.end()
    assert lock.confirms(print_, clip(1.5, *ASKER), RATE) is True
    assert lock.confirms(print_, clip(1.5, *OTHER), RATE) is False


# ---------------------------------------------------------------------------
# server: the guard on a spoken yes
# ---------------------------------------------------------------------------
def friday_lines(state, needle):
    return [m for m in state.sent if m.get("type") == "transcript" and m.get("who") == "friday"
            and needle in m.get("text", "")]


def capture_handle(j):
    answered = []

    async def handle(text, source="typed", label=None):
        answered.append(text)
    j.handle = handle
    return answered


def capture_listen_again(j):
    again = []

    async def listen_again(why):
        again.append(why)
    j._listen_again_in_window = listen_again
    return again


def open_claude_question(j):
    """A search question opened while the caller's lock holds: it keeps the print."""
    ask_id = j._open_ask("Should I search the web for X?", "claude", "X")
    assert j.asks.current()["id"] == ask_id
    return ask_id


def test_another_voices_short_yes_is_refused_and_the_question_stays_open(env):
    j = env.j
    j.voice_lock = locked_lock()
    open_claude_question(j)
    answered = capture_handle(j)
    again = capture_listen_again(j)

    async def body():
        await j._followup_heard("yes", clip(0.4, *OTHER))
        await j._followup_heard("yes", clip(0.4, *OTHER))
    run(env, body)

    assert answered == [], "a yes from another voice reached handle()"
    assert j.asks.current() is not None, "the question was taken"
    assert len(friday_lines(env, "Say 'Friday, yes', or tap Yes.")) == 1, "the line was not said once"
    assert len(again) == 2, "the follow-up window did not stay open"


def test_another_voices_friday_yes_is_refused(env):
    j = env.j
    j.voice_lock = locked_lock()
    open_claude_question(j)
    answered = capture_handle(j)
    capture_listen_again(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("Friday yes", clip(0.5, *OTHER)), TIMEOUT))

    assert answered == []
    assert j.asks.current() is not None


def test_the_askers_friday_yes_reaches_handle_as_yes(env):
    j = env.j
    j.voice_lock = locked_lock()
    open_claude_question(j)
    answered = capture_handle(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("Friday yes", clip(0.5, *ASKER)), TIMEOUT))

    assert answered == ["yes"]


def test_the_askers_long_yes_please_is_accepted(env):
    j = env.j
    j.voice_lock = locked_lock()
    open_claude_question(j)
    answered = capture_handle(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("yes please", clip(1.5, *ASKER)), TIMEOUT))

    assert answered == ["yes please"]


def test_no_from_anyone_is_accepted(env):
    j = env.j
    j.voice_lock = locked_lock()
    open_claude_question(j)
    answered = capture_handle(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("no", clip(0.4, *OTHER)), TIMEOUT))

    assert answered == ["no"]


def test_without_a_kept_print_a_short_yes_behaves_as_before(env):
    j = env.j
    j.voice_lock = locked_lock()
    j.asks.open({"text": "Should I search?", "kind": "claude", "query": "", "context": "", "pending": None})
    answered = capture_handle(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("yes", clip(0.4, *OTHER)), TIMEOUT))

    assert answered == ["yes"]


def test_a_talk_button_listen_round_is_accepted(env):
    j = env.j
    j.voice_lock = locked_lock()
    open_claude_question(j)
    j._round_trigger = "talk"

    refused = run(env, lambda: asyncio.wait_for(j._refused_yes("yes", clip(0.4, *OTHER), listen_round=True), TIMEOUT))

    assert refused is False, "the Talk button's own listen round was refused"


def test_the_talk_exemption_is_not_used_by_a_follow_up_window(env):
    j = env.j
    j.voice_lock = locked_lock()
    open_claude_question(j)
    answered = capture_handle(j)
    capture_listen_again(j)
    j._round_trigger = "talk"

    run(env, lambda: asyncio.wait_for(j._followup_heard("yes", clip(0.4, *OTHER)), TIMEOUT))

    assert answered == [], "a follow-up window used the Talk exemption"


def test_a_forget_question_is_guarded(env):
    j = env.j
    j.voice_lock = locked_lock()
    j.memory_book._pending = ([], time.time(), [])          # "Forget this?" is waiting for yes or no
    j._memory_print = j._print_for()
    answered = capture_handle(j)
    capture_listen_again(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("yes", clip(0.4, *OTHER)), TIMEOUT))

    assert answered == []
    assert j.memory_book.answers("yes") is True, "the forget question was dropped"
    assert len(friday_lines(env, "Say 'Friday, yes'.")) == 1


def test_a_named_yes_over_the_reply_is_guarded(env):
    j = env.j
    j.voice_lock = locked_lock()
    open_claude_question(j)
    j.state = "speaking"
    j.current_sentence = "Here is what I found."
    interrupted = []
    j._interrupt_with = lambda core: interrupted.append(core)

    result = run(env, lambda: asyncio.wait_for(j._heard_during_reply("Friday yes", clip(0.5, *OTHER)), TIMEOUT))

    assert result is False
    assert interrupted == [], "a named yes from another voice interrupted the reply"
    assert j.asks.current() is not None


def test_a_talk_round_flag_does_not_exempt_a_later_talk_over(env):
    """_round_trigger stays "talk" after a Talk round: a named yes from another voice over a later reply is still refused."""
    j = env.j
    j.voice_lock = locked_lock()
    open_claude_question(j)
    j.state = "speaking"
    j.current_sentence = "Here is what I found."
    j._round_trigger = "talk"
    interrupted = []
    j._interrupt_with = lambda core: interrupted.append(core)

    run(env, lambda: asyncio.wait_for(j._heard_during_reply("Friday yes", clip(0.5, *OTHER)), TIMEOUT))

    assert interrupted == [], "the Talk round's exemption reached a later talk-over"


def test_one_breath_flag_does_not_make_a_short_unnamed_yes_count_as_named(env):
    """A one-breath round's flag counts as named only for that listen round, not for a later talk-over capture.
    Called on the guard directly: a talk-over capture with no name never reaches it (classify ignores it)."""
    j = env.j
    j.voice_lock = locked_lock()
    open_claude_question(j)
    j.one_breath_round = True
    refused = run(env, lambda: asyncio.wait_for(j._refused_yes("yes", clip(0.4, *ASKER)), TIMEOUT))

    assert refused is True, "a short unnamed yes was taken as named because of the one-breath flag"


# ---------------------------------------------------------------------------
# portfolio: "Do you mean X?" is an open question too (v0.2.64 confirm question)
# ---------------------------------------------------------------------------
from test_google_server import ask  # noqa: E402
from test_portfolio_server import BEL, portfolio  # noqa: E402,F401  (the portfolio fixture)


def test_another_voices_short_yes_to_do_you_mean_does_not_save_the_company(env, portfolio):
    j = env.j
    portfolio["listed"] = [BEL]
    j.voice_lock = locked_lock()
    ask(env, "BEL")                                           # typed: opens "Do you mean ...?" with the print kept
    assert j.asks.current()["kind"] == "portfolio_confirm"
    capture_listen_again(j)

    run(env, lambda: asyncio.wait_for(j._followup_heard("yes", clip(0.4, *OTHER)), TIMEOUT))

    assert portfolio["saved"] == [], "another voice's yes saved the company"
    assert j.asks.current() is not None, "the question was taken"


def test_the_askers_long_yes_to_do_you_mean_saves_the_company(env, portfolio):
    j = env.j
    portfolio["listed"] = [BEL]
    j.voice_lock = locked_lock()
    ask(env, "BEL")
    run(env, lambda: asyncio.wait_for(j._followup_heard("yes please", clip(1.5, *ASKER)), TIMEOUT))

    assert [item.symbol for item in portfolio["saved"]] == ["NSE:BEL"]
