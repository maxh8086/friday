"""
Tests for Friday's preferences (settings.py): the wake name, the chat engine (Claude or Local), the Claude
model, the Local model and the research models. Nothing holds a key any more.
conftest.py points settings.PREFERENCES_FILE at a temporary folder, so nothing touches data\\.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_settings.py
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import settings  # noqa: E402


# ---------------------------------------------------------------------------
# Wake name: always Friday; a saved wake_name preference is ignored
# ---------------------------------------------------------------------------
def test_wake_name_is_friday_with_no_file():
    settings.PREFERENCES_FILE.unlink(missing_ok=True)   # the conftest saves a profile; this test is about no file at all
    assert not settings.PREFERENCES_FILE.exists()
    assert settings.wake_name() == "Friday"


def test_wake_name_is_friday_when_file_is_corrupt():
    settings.PREFERENCES_FILE.write_text("{not json", encoding="utf-8")
    assert settings.wake_name() == "Friday"


def test_old_wake_name_preference_is_ignored():
    settings.PREFERENCES_FILE.write_text(json.dumps({"wake_name": "Victor"}), encoding="utf-8")
    assert settings.wake_name() == "Friday"


# ---------------------------------------------------------------------------
# Engine, Claude model and Local model
# ---------------------------------------------------------------------------
def test_engine_is_local_by_default_and_an_old_value_is_ignored():
    assert settings.engine() == "local"
    settings.PREFERENCES_FILE.write_text(json.dumps({"engine": "gemini"}), encoding="utf-8")
    assert settings.engine() == "local"


def test_saved_claude_engine_is_kept():
    settings.save_engine("claude")
    assert settings.engine() == "claude"


def test_engine_choice_is_saved_and_kept_with_the_wake_name():
    settings.save_engine("local")
    assert settings.engine() == "local"
    assert settings.wake_name() == "Friday"


def test_claude_model_defaults_to_haiku_and_is_saved():
    assert settings.claude_model() == "haiku"
    settings.save_claude_model("sonnet")
    assert settings.claude_model() == "sonnet"
    with pytest.raises(ValueError):
        settings.save_claude_model("opus")


def test_local_model_has_a_default_and_a_saved_choice():
    assert settings.local_model() == settings.DEFAULT_LOCAL_MODEL
    settings.save_local_model("hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M")
    assert settings.local_model() == "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"
    with pytest.raises(ValueError):
        settings.save_local_model("  ")


def test_research_models_can_be_overridden_in_preferences():
    assert settings.research_search_model() == settings.DEFAULT_RESEARCH_SEARCH_MODEL
    settings.PREFERENCES_FILE.write_text(json.dumps({"research_refine_model": "my-refiner"}), encoding="utf-8")
    assert settings.research_refine_model() == "my-refiner"


# ---------------------------------------------------------------------------
# Speech speed and follow-up
# ---------------------------------------------------------------------------
def test_speech_speed_defaults_to_one_and_a_quarter():
    assert settings.speech_speed() == 1.25


def test_speech_speed_refuses_unknown_values():
    settings.save_speech_speed(1.5)
    assert settings.speech_speed() == 1.5
    with pytest.raises(ValueError):
        settings.save_speech_speed(2.0)
    with pytest.raises(ValueError):
        settings.save_speech_speed(True)


def test_sentence_pause_defaults_to_point_seven_and_saves():
    assert settings.sentence_pause() == 0.7
    assert settings.save_sentence_pause(1.0) == 1.0
    assert settings.sentence_pause() == 1.0


def test_sentence_pause_refuses_other_values_and_bools():
    for bad in (0.6, 2, True, "0.5"):
        with pytest.raises(ValueError):
            settings.save_sentence_pause(bad)


def test_sentence_pause_ignores_a_bad_stored_value():
    settings.PREFERENCES_FILE.write_text(json.dumps({"sentence_pause": True}), encoding="utf-8")
    assert settings.sentence_pause() == 0.7


def test_talk_interrupt_is_on_unless_switched_off():
    assert settings.talk_interrupt() is True
    settings.save_talk_interrupt(False)
    assert settings.talk_interrupt() is False


def test_follow_up_is_on_unless_switched_off():
    assert settings.follow_up() is True
    settings.save_follow_up(False)
    assert settings.follow_up() is False
