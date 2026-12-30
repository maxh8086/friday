"""Pause words in the talk-over and the follow-up window: a pause cuts the speech and keeps the window open; "bas",
"chup", "thanks", "never mind" and "bye" still end as before. "no" pauses only when no question is open.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_pause_server.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import bargein   # noqa: E402
import server    # noqa: E402
import settings  # noqa: E402
from test_listening import env, run   # noqa: F401,E402  (env is a fixture)

SPOKEN = "Here is what I found about the meeting notes from today"


def test_wait_or_sorry_over_the_reply_is_a_stop_that_cuts_it():
    assert bargein.classify("sorry", SPOKEN, False, False, in_reply=True) == "stop"
    assert bargein.classify("arey sorry ruko", SPOKEN, False, False, in_reply=True) == "stop"


def test_no_over_the_reply_pauses_when_no_question_is_open():
    assert bargein.classify("no", SPOKEN, False, False, in_reply=True) == "stop"


def test_no_over_the_reply_is_ignored_while_a_question_is_open():
    assert bargein.classify("no", SPOKEN, True, False, in_reply=True) == "ignore"


def test_closing_words_still_end_over_the_reply_as_before():
    # "bas" and "never mind" are stop phrases today (STOP_PHRASES): the same result as before
    assert bargein.classify("bas", SPOKEN, False, False, in_reply=True) == "stop"
    assert bargein.classify("never mind", SPOKEN, False, False, in_reply=True) == "stop"


def test_a_pause_in_the_follow_up_window_keeps_the_window_open(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "follow_up", lambda: True)
    reasons = []

    async def listen_again(why):
        reasons.append(why)
    monkeypatch.setattr(j, "_listen_again_in_window", listen_again)

    run(env, lambda: j._followup_heard("arey ruko", None))

    assert reasons == ["pause"]
    assert j.muted is False


def test_a_closing_word_in_the_window_still_closes_it(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "follow_up", lambda: True)
    reasons = []

    async def listen_again(why):
        reasons.append(why)
    monkeypatch.setattr(j, "_listen_again_in_window", listen_again)

    run(env, lambda: j._followup_heard("bas", None))

    assert "pause" not in reasons
