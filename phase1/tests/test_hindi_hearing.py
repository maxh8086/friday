"""
Hindi and Hinglish listening: the Devanagari name in a talk-over request, the Hindi command words, and the
setting that turns Hinglish on or off. The hearing model itself (Gemma, then small.en) is in test_hinglish_gemma.py.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hindi_hearing.py
No model is loaded and no audio is used.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import bargein    # noqa: E402
import brain      # noqa: E402
import hearing    # noqa: E402
import portfolio_store  # noqa: E402
import server     # noqa: E402
import settings   # noqa: E402
from instruments import Instrument  # noqa: E402
import wake       # noqa: E402
import websearch  # noqa: E402


# ----- wake check ------------------------------------------------------------

def test_wake_name_matching_is_unchanged():
    assert wake.heard_wake_word("Friday, what time is it")
    assert wake.heard_wake_word("Hey Friday")
    assert wake.strip_name("Friday, what time is it") == "what time is it"
    assert wake.strip_name("what happened on Friday") == "what happened on Friday"


# ----- Hindi name in a talk-over request --------------------------------------

def test_devanagari_name_then_stop_word_is_a_stop():
    assert wake.strip_name("फ्राइडे रुको") == "रुको"
    assert bargein.classify("फ्राइडे रुको", "", False, False) == "stop"


def test_devanagari_name_alone_opens_a_listen():
    assert bargein.classify("फ्राइडे", "", False, False) == "name"


def test_devanagari_name_closes_a_follow_up():
    assert server.is_closing("फ्राइडे, रुको")


# ----- Hindi command words ---------------------------------------------------

@pytest.mark.parametrize("word", ["ruko", "रुको", "bas", "बस", "chup", "चुप"])
def test_hindi_stop_words_stop_talking_over_friday(word):
    assert bargein.classify(word, "", False, False) == "stop"
    assert bargein.classify("Friday " + word, "", False, False) == "stop"


@pytest.mark.parametrize("word", ["ruko", "रुको", "bas", "बस", "chup", "चुप", "रुको।"])
def test_hindi_stop_words_close_a_follow_up(word):
    assert server.is_closing(word)


@pytest.mark.parametrize("phrase", ["band karo", "बंद करो", "बंद करो।", "बातचीत बंद करो"])
def test_hindi_close_conversation(phrase):
    assert brain.is_close_command(phrase)


@pytest.mark.parametrize("phrase", ["लाइट बंद करो", "Wi-Fi कैसे बंद करो", "बंद करोगे", "light band karo"])
def test_hindi_close_needs_the_whole_request(phrase):
    assert not brain.is_close_command(phrase)


@pytest.mark.parametrize("word", ["haan", "हाँ", "हां", "हाँ।"])
def test_hindi_yes_answers_the_search_question(word):
    assert websearch.answer_kind(word) == "yes"


@pytest.mark.parametrize("word", ["nahi", "नहीं", "नहीं।"])
def test_hindi_no_answers_the_search_question(word):
    assert websearch.answer_kind(word) == "no"


def test_devanagari_is_not_deleted_before_matching():
    assert bargein.normalize("हाँ, नहीं!") == ["हाँ", "नहीं"]
    assert bargein.normalize("रुको।") == ["रुको"]
    assert len(bargein._tokens("हाँ रुको")) == 2
    assert bargein.request_text("Friday रुको", "", False) == "रुको"


def test_english_commands_are_unchanged():
    assert bargein.classify("stop", "", False, False) == "stop"
    assert bargein.classify("Friday stop", "", False, False) == "stop"
    assert server.is_closing("thanks")
    assert not server.is_closing("what time is it")
    assert brain.is_close_command("close the conversation")
    assert websearch.answer_kind("yes") == "yes"
    assert websearch.answer_kind("no") == "no"
    assert websearch.answer_kind("maybe") is None


# ----- the setting -----------------------------------------------------------

def test_listen_language_defaults_to_english_and_hindi():
    assert settings.listen_language() == "en+hi"


def test_listen_language_saves_only_the_choices():
    settings.save_listen_language("en")
    assert settings.listen_language() == "en"
    with pytest.raises(ValueError):
        settings.save_listen_language("fr")
    assert settings.listen_language() == "en"


# ----- spelling list: Sensex, Nifty and the confirmed companies (v0.2.74) ------

def test_prompt_names_sensex_and_nifty():
    assert "Sensex, Nifty" in hearing.PROMPT


def test_prompt_adds_confirmed_company_names_when_personal(monkeypatch, tmp_path):
    monkeypatch.setattr(hearing, "WORDS_FILE", tmp_path / "none.txt")
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(portfolio_store, "known", lambda: [
        Instrument("INE1", "NSE:BEL", "Bharat Electronics Limited"),
        Instrument("INE2", "NSE:RELIANCE", "Reliance Industries Ltd")])
    text = hearing.prompt()
    assert "Bharat Electronics" in text and "Reliance Industries" in text
    assert "Limited" not in text and "Ltd" not in text
    assert text.endswith("Output only the transcript.")


def test_prompt_is_plain_when_the_store_cannot_be_read(monkeypatch, tmp_path):
    monkeypatch.setattr(hearing, "WORDS_FILE", tmp_path / "none.txt")
    monkeypatch.setattr(settings, "is_personal", lambda: True)

    def broken():
        raise portfolio_store.StoreError("unreadable")

    monkeypatch.setattr(portfolio_store, "known", broken)
    assert hearing.prompt() == hearing.PROMPT


def test_prompt_names_no_company_when_not_personal(monkeypatch, tmp_path):
    monkeypatch.setattr(hearing, "WORDS_FILE", tmp_path / "none.txt")
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    monkeypatch.setattr(portfolio_store, "known", lambda: [Instrument("INE1", "NSE:BEL", "Bharat Electronics Limited")])
    assert hearing.prompt() == hearing.PROMPT
