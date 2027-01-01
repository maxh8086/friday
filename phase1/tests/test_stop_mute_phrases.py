"""
Hindi and Hinglish stop, hold and mute phrases (bargein.py, pause_words.py, server.py, mute_command.py).

"ruk jao" or "बस करो" said over a reply stops it; "अपने आप को म्यूट करो" mutes Friday. A word such as "रुको" inside a
longer question still does not stop an unnamed reply (the whole-utterance rule).

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_stop_mute_phrases.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import bargein       # noqa: E402
import mute_command  # noqa: E402
import pause_words   # noqa: E402
import server        # noqa: E402

STOP_HOLD_OVER_REPLY = ["रुक जाओ", "रुक जा", "रुक", "ruk", "ruk jao", "ruk ja", "अरे रुको यार", "ruko yaar"]
STOP_CLOSING_OVER_REPLY = ["बस करो", "bas karo", "चुप हो जाओ", "chup ho jao", "चुप रहो", "chup raho"]
MUTE_OVER_REPLY = [
    "अपने आप को म्यूट करो", "अपने आप को म्यूट कर लो", "अपने आप को mute करो", "apne aap ko mute karo",
    "mute हो जाओ", "म्यूट हो जा", "आप म्यूट हो जाओ",
]


@pytest.mark.parametrize("text", STOP_HOLD_OVER_REPLY + STOP_CLOSING_OVER_REPLY)
def test_stop_phrases_over_a_reply_are_a_stop(text):
    assert bargein.classify(text, "", False, False, in_reply=True) == "stop"


@pytest.mark.parametrize("text", ["रुक जाओ", "रुक जा", "रुक", "ruk", "ruk jao", "ruk ja", "अरे रुको यार"])
def test_hold_words_pause_and_keep_the_window(text):
    assert pause_words.is_pause(text, question_open=False)


@pytest.mark.parametrize("text", ["बस करो", "bas karo", "चुप हो जाओ", "chup ho jao", "चुप रहो", "chup raho"])
def test_closing_phrases_end_the_conversation(text):
    assert server.is_closing(text)


@pytest.mark.parametrize("text", ["रुक", "रुक जाओ", "रुक जा", "ruk", "ruk jao", "ruk ja"])
def test_hold_phrases_cut_the_reply_and_keep_the_window(text):
    assert server.is_hold(text)
    assert server.is_closing(text)


def test_yaar_and_ab_are_fillers_around_a_pause_word():
    assert pause_words.is_pause("यार रुको")
    assert pause_words.is_pause("yaar ruko")
    assert pause_words.is_pause("अब रुको")
    assert pause_words.is_pause("ab wait")


@pytest.mark.parametrize("text", MUTE_OVER_REPLY)
def test_mute_phrases_are_requests_not_stops(text):
    assert mute_command.phrase(text) is not None
    assert bargein.classify(text, "", False, False, in_reply=True) == "request"


def test_a_named_mute_request_over_the_reply_is_a_request():
    assert bargein.classify("Friday mute हो जाओ", "", False, False, in_reply=True) == "request"


def test_mute_phrases_are_hindi_or_not_by_their_form():
    assert mute_command.phrase("अपने आप को म्यूट करो") is True
    assert mute_command.phrase("apne aap ko mute karo") is True
    assert mute_command.phrase("mute हो जाओ") is True
    assert mute_command.phrase("mute yourself") is False


@pytest.mark.parametrize("text", ["रुको बताओ python क्या है", "ruko batao python kya hai"])
def test_a_hold_word_inside_a_longer_question_does_not_stop_an_unnamed_reply(text):
    assert bargein.classify(text, "", False, False, in_reply=True) != "stop"
    assert not pause_words.is_pause(text)
    assert not server.is_closing(text)
