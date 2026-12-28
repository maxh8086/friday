"""
The Hinglish reply helpers in hindi.py: when a question counts as Hinglish, the preamble strip, the address fix,
the romanised-reply check and the cleaned history. Pure functions, no Ollama.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hinglish_prompts.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import hindi   # noqa: E402


# -- which questions are Hinglish -------------------------------------------------

@pytest.mark.parametrize("text", ["आज मौसम कैसा है", "और आप?"])
def test_devanagari_question_is_hinglish(text):
    assert hindi.wants_hinglish(text) is True


def test_a_short_follow_up_after_a_hindi_reply_is_hinglish():
    assert hindi.wants_hinglish("and now?", "यह ठीक है") is True


def test_a_longer_follow_up_is_not_hinglish_even_after_a_hindi_reply():
    assert hindi.wants_hinglish("and can you explain the difference", "यह ठीक है") is False


@pytest.mark.parametrize("text, previous", [
    ("what is sklearn", ""),
    ("answer in English please", "आज मौसम साफ़ है"),
    ("", ""),
    (None, None),
])
def test_english_questions_are_not_hinglish(text, previous):
    assert hindi.wants_hinglish(text, previous) is False


def test_the_chat_prompt_names_the_assistant_and_ends_with_the_rules_when_formatted():
    text = hindi.HINGLISH_PROMPT.format(name="Friday")
    assert "तुम Friday हो" in text
    assert "female voice assistant" in text
    assert hindi.HINGLISH_RULES.startswith("बोलने के नियम")


def test_the_rewrite_instruction_ends_with_a_blank_line_before_the_text():
    assert hindi.REWRITE.endswith("\n\n")


# -- preamble strip -----------------------------------------------------------------

def test_a_devanagari_preamble_sentence_is_removed():
    assert hindi.strip_preamble("मैं समझ गई। मौसम साफ़ है।") == "मौसम साफ़ है।"


def test_an_english_preamble_is_removed():
    assert hindi.strip_preamble("Friday here. The weather is sunny.") == "The weather is sunny."


def test_a_reply_without_a_preamble_is_unchanged():
    assert hindi.strip_preamble("मौसम साफ़ है।") == "मौसम साफ़ है।"
    assert hindi.strip_preamble("Sure. Here is the answer.") == "Sure. Here is the answer."


# -- address fix ----------------------------------------------------------------------

def test_the_feminine_verb_for_the_user_becomes_masculine():
    assert hindi.fix_address("आप चाहती हैं") == "आप चाहते हैं"


def test_the_feminine_progressive_for_the_user_becomes_masculine():
    assert hindi.fix_address("आप रही हैं") == "आप रहे हैं"


def test_a_speaker_form_that_is_not_about_the_user_is_left_alone():
    assert hindi.fix_address("मैं चाहती हूँ") == "मैं चाहती हूँ"


# -- romanised reply check ----------------------------------------------------------

@pytest.mark.parametrize("text", [
    "mausam saaf hai.",
    "Yeh kya hai, batao aap.",
    "लिस्ट में तीन items हैं",            # a transliterated English word (लिस्ट)
])
def test_romanised_hindi_or_transliterated_english_needs_a_rewrite(text):
    assert hindi.needs_rewrite(text) is True


@pytest.mark.parametrize("text", [
    "मौसम साफ़ है।",
    "Sunny today, 24 degrees.",
    "Use this:\n```\nkya hai\n```\nसब ठीक है।",       # romanised words inside code are ignored
])
def test_a_clean_reply_or_a_code_block_needs_no_rewrite(text):
    assert hindi.needs_rewrite(text) is False


# -- cleaned history ------------------------------------------------------------------

def test_an_exchange_with_a_romanised_reply_is_dropped_with_its_question():
    newer = [{"role": "user", "content": "और"}, {"role": "assistant", "content": "ठीक है।"}] * hindi.RECENT_EXCHANGES
    history = [
        {"role": "user", "content": "hello"},
        {"role": "assistant", "content": "kya haal hai batao aap"},
    ] + newer
    assert hindi.clean_history(history) == newer


def test_kept_history_loses_its_preamble_and_gets_the_address_fixed():
    history = [{"role": "assistant", "content": "मैं समझ गई। आप चाहती हैं कि मैं मदद करूँ।"}]
    assert hindi.clean_history(history) == [{"role": "assistant", "content": "आप चाहते हैं कि मैं मदद करूँ।"}]


def test_english_history_is_unchanged():
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello there."}]
    assert hindi.clean_history(history) == history


def test_the_newest_exchange_is_kept_even_when_its_reply_is_romanised():
    history = [{"role": "user", "content": "hello"}, {"role": "assistant", "content": "kya haal hai batao aap"}]
    assert hindi.clean_history(history) == history


def test_a_hindi_reply_with_one_transliterated_word_is_kept():
    history = [
        {"role": "user", "content": "डेटा क्या है?"},
        {"role": "assistant", "content": "डेटा एक सूची है।"},
        {"role": "user", "content": "और?"},
        {"role": "assistant", "content": "ठीक है।"},
    ]
    assert hindi.clean_history(history) == history


def test_an_english_reply_with_a_few_short_romanised_words_is_kept():
    history = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "Use the data, ka ki ko."},
        {"role": "user", "content": "और"},
        {"role": "assistant", "content": "ठीक है।"},
    ]
    assert hindi.clean_history(history) == history


# -- preamble: answers are never stripped ----------------------------------------

@pytest.mark.parametrize("text", [
    "Friday, 27 December. Anything else?",
    "No, I will not recommend that. It deletes your data.",
    "I will remind you at 5. Anything else?",
    "I will explain 3 ways. Sunny today.",
])
def test_an_answer_that_starts_like_a_preamble_is_kept(text):
    assert hindi.strip_preamble(text) == text


def test_a_confirmation_is_not_stripped_as_a_preamble():
    assert hindi.strip_preamble("I will remind you tomorrow. Anything else?") == "I will remind you tomorrow. Anything else?"


def test_an_english_apology_preamble_is_stripped():
    assert hindi.strip_preamble("I will explain. Sunny today.") == "Sunny today."


# -- address: a clause word stops the feminine fix --------------------------------

def test_a_verb_about_another_subject_after_a_clause_word_is_not_changed():
    text = "आप जानते हैं कि बिल्लियाँ देख सकती हैं"
    assert hindi.fix_address(text) == text
