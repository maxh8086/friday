"""Pause words: "wait", "ruko", "arey ruko", "sorry", "no" and their Hindi forms pause Friday over a reply or in the
follow-up window. A pause stops the speech and keeps the window open; it never mutes. "no"/"nahi" pause only when no
yes/no question or pick is open. The resume phrases are a fast path while paused.

Pure functions: no microphone, model or thread. Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_pause_words.py
"""

import pytest

import pause_words


@pytest.mark.parametrize("text", [
    "wait", "hold on", "stop", "ruko", "arey ruko", "are ruko", "ek minute", "ek second", "one second", "sorry",
    "रुको", "अरे रुको", "एक मिनट", "Friday, wait", "hey Friday stop",
    "no wait", "arey sorry ruko", "stop stop", "wait wait",
])
def test_pause_words_pause(text):
    assert pause_words.is_pause(text) is True


@pytest.mark.parametrize("text", ["no", "no no", "nahi", "नहीं"])
def test_no_pauses_only_when_no_question_is_open(text):
    assert pause_words.is_pause(text, question_open=False) is True
    assert pause_words.is_pause(text, question_open=True) is False


@pytest.mark.parametrize("text", [
    "bas", "chup", "thanks", "never mind", "bye", "that's all",
    "what time is it", "wait, what time is it", "mute yourself", "", None,
])
def test_other_words_do_not_pause(text):
    assert pause_words.is_pause(text) is False


def test_the_silence_before_resume_is_one_named_constant():
    assert pause_words.PAUSE_SILENCE_SECONDS == 3.0


@pytest.mark.parametrize("text", [
    "continue", "carry on", "go on", "go ahead", "please continue", "resume", "keep going",
    "as you were saying", "aage bolo", "aage batao", "bolo", "haan bolo", "boliye", "jaari rakho",
    "chalu rakho", "theek hai bolo", "आगे बोलो", "आगे बताओ", "बोलो", "हाँ बोलो", "जारी रखो",
    "sorry, continue", "ok carry on", "haan bolo", "Friday, continue",
])
def test_resume_phrases(text):
    assert pause_words.is_resume(text) is True


@pytest.mark.parametrize("text", ["no no, carry on", "what is the time", "continue with my mail", "", None])
def test_other_words_are_not_the_fast_resume(text):
    assert pause_words.is_resume(text) is False
