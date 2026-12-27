"""
Tests for the local voice preferences (settings.py): which Kokoro voice speaks and whether autotune is on.
Saving keeps every other preference (wake name, engine). Nothing reads or writes data\\.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_voice_prefs.py
conftest.py points settings.PREFERENCES_FILE at a temporary folder.
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import settings  # noqa: E402
import talk      # noqa: E402


def test_defaults_are_the_indian_voice_with_autotune_off():
    assert settings.local_voice() == "hf_alpha"
    assert settings.voice_effect() == "off"


def test_saved_voice_and_effect_are_read_back():
    settings.save_local_voice("hf_beta")
    settings.save_voice_effect("off")
    assert settings.local_voice() == "hf_beta"
    assert settings.voice_effect() == "off"


def test_unknown_values_fall_back_to_the_defaults(tmp_path):
    settings.PREFERENCES_FILE.write_text(json.dumps({"local_voice": "xx", "voice_effect": "loud"}),
                                         encoding="utf-8")
    assert settings.local_voice() == "hf_alpha"
    assert settings.voice_effect() == "off"


def test_bad_values_are_refused_on_save():
    with pytest.raises(ValueError):
        settings.save_local_voice("bm_daniel")
    with pytest.raises(ValueError):
        settings.save_voice_effect("reverb")


def test_saving_keeps_the_other_preferences():
    settings.save_engine("local")

    settings.save_local_voice("bm_george")
    settings.save_voice_effect("off")

    assert settings.wake_name() == "Friday"
    assert settings.engine() == "local"
    data = json.loads(settings.PREFERENCES_FILE.read_text(encoding="utf-8"))
    assert data["local_voice"] == "bm_george" and data["voice_effect"] == "off"


@pytest.mark.parametrize("voice, lang", [("hf_alpha", "en-us"), ("hf_beta", "en-us"), ("bm_george", "en-gb")])
def test_each_voice_has_its_language(voice, lang):
    assert talk.voice_lang(voice) == lang
