"""
Tests for the name Friday calls you (settings.py): the saved "user_name", the Windows first name as the fallback,
the refusals, the settings message, voice_save and the HUD box. The Windows lookup is faked here (conftest.py
fakes it to "" for every test), so the tests do not depend on the account of the machine they run on.
Nothing reads or writes data\\.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_user_name.py
"""

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import settings  # noqa: E402
from test_listening import env  # noqa: F401,E402  (the real server.Friday with fakes; used by the settings message test)

SERVER = Path(__file__).parent.parent / "server.py"
PAGE = Path(__file__).parent.parent / "hud" / "index.html"


def _fake_windows_name(monkeypatch, value):
    monkeypatch.setattr(settings, "_windows_full_name_raw", lambda: value)


def _raise_os_error():
    raise OSError("no account")


# ---------------------------------------------------------------------------
# Saving and reading the name
# ---------------------------------------------------------------------------
def test_no_saved_name_reads_as_empty():
    assert settings.user_name() == ""


def test_saved_name_is_read_back_and_kept_in_the_file():
    assert settings.save_user_name("Asha") == "Asha"
    assert settings.user_name() == "Asha"
    data = json.loads(settings.PREFERENCES_FILE.read_text(encoding="utf-8"))
    assert data["user_name"] == "Asha" and data["profile"] == "personal"   # the other preferences stay


def test_spaces_are_trimmed_and_collapsed():
    assert settings.save_user_name("  Asha   Kumar  ") == "Asha Kumar"


def test_hindi_name_is_kept():
    hindi = "आशा कुमार"
    assert settings.save_user_name(hindi) == hindi
    assert settings.user_name() == hindi


def test_apostrophe_hyphen_and_full_stop_are_allowed():
    for name in ("O'Brien", "Anne-Marie", "J. R."):
        assert settings.save_user_name(name) == name


@pytest.mark.parametrize("bad", ["Asha1", "<b>Asha</b>", "Asha@home", "Asha!", "A" * 41, 42, None, ["Asha"]])
def test_refused_names_raise_and_save_nothing(bad):
    settings.save_user_name("Kiran")
    with pytest.raises(ValueError):
        settings.save_user_name(bad)
    assert settings.user_name() == "Kiran"


def test_forty_characters_is_allowed():
    assert settings.save_user_name("A" * 40) == "A" * 40


def test_empty_name_clears_it():
    settings.save_user_name("Asha")
    assert settings.save_user_name("") == ""
    assert settings.user_name() == ""


def test_an_invalid_saved_value_reads_as_empty():
    settings.PREFERENCES_FILE.write_text(json.dumps({"user_name": 42}), encoding="utf-8")
    assert settings.user_name() == ""
    settings.PREFERENCES_FILE.write_text(json.dumps({"user_name": "Asha1"}), encoding="utf-8")
    assert settings.user_name() == ""


def test_a_saved_value_with_spaces_is_cleaned_on_read():
    settings.PREFERENCES_FILE.write_text(json.dumps({"user_name": "  Asha  "}), encoding="utf-8")
    assert settings.user_name() == "Asha"


# ---------------------------------------------------------------------------
# The Windows first name
# ---------------------------------------------------------------------------
def test_windows_first_name_is_the_first_word_of_the_full_name(monkeypatch):
    _fake_windows_name(monkeypatch, "Ravi Shah")
    assert settings.windows_first_name() == "Ravi"


def test_windows_last_first_name_gives_the_first_name(monkeypatch):
    _fake_windows_name(monkeypatch, "Sharma, Asha Kumar")
    assert settings.windows_first_name() == "Asha"


def test_no_windows_full_name_gives_empty(monkeypatch):
    _fake_windows_name(monkeypatch, "")
    assert settings.windows_first_name() == ""


def test_a_failed_windows_lookup_gives_empty(monkeypatch):
    monkeypatch.setattr(settings, "_windows_full_name_raw", _raise_os_error)
    assert settings.windows_first_name() == ""


def test_a_windows_name_that_cannot_be_cleaned_gives_empty(monkeypatch):
    _fake_windows_name(monkeypatch, "(Ravi) Shah")
    assert settings.windows_first_name() == ""


def test_the_login_name_is_never_used_as_a_fallback(monkeypatch):
    _fake_windows_name(monkeypatch, "")
    monkeypatch.setenv("USERNAME", "vaibh")
    assert settings.windows_first_name() == ""


# ---------------------------------------------------------------------------
# call_name: saved name first, then the Windows first name
# ---------------------------------------------------------------------------
def test_call_name_prefers_the_saved_name(monkeypatch):
    _fake_windows_name(monkeypatch, "Ravi Shah")
    settings.save_user_name("Asha")
    assert settings.call_name() == "Asha"


def test_call_name_uses_the_windows_first_name_when_nothing_is_saved(monkeypatch):
    _fake_windows_name(monkeypatch, "Ravi Shah")
    assert settings.call_name() == "Ravi"


def test_call_name_is_empty_when_neither_is_there(monkeypatch):
    _fake_windows_name(monkeypatch, "")
    assert settings.call_name() == ""


def test_clearing_the_saved_name_goes_back_to_the_windows_name(monkeypatch):
    _fake_windows_name(monkeypatch, "Ravi Shah")
    settings.save_user_name("Asha")
    settings.save_user_name("")
    assert settings.call_name() == "Ravi"


# ---------------------------------------------------------------------------
# The settings message, voice_save and the HUD box
# ---------------------------------------------------------------------------
def test_settings_message_carries_the_name_and_the_windows_name(env, monkeypatch):
    _fake_windows_name(monkeypatch, "Ravi Shah")
    message = env.j.settings_message()
    assert message["user_name"] == "" and message["windows_name"] == "Ravi"

    settings.save_user_name("Asha")
    assert env.j.settings_message()["user_name"] == "Asha"


def test_voice_save_stores_user_name_and_empty_clears_it():
    text = SERVER.read_text(encoding="utf-8")

    assert re.search(r'if msg\.get\("user_name"\) is not None:\s*settings\.save_user_name\(msg\["user_name"\]\)', text)


def test_hud_has_the_name_box_above_web_search_and_is_wired():
    text = PAGE.read_text(encoding="utf-8")

    label = '<label for="set-user-name">What should I call you?</label>'
    assert label in text
    assert '<input type="text" id="set-user-name" maxlength="40">' in text
    assert text.index(label) < text.index('<label for="web-search">Web search</label>')
    assert "document.activeElement !== $('set-user-name')" in text          # no overwrite while typing
    assert "$('set-user-name').value = m.user_name" in text
    assert "$('set-user-name').placeholder = m.windows_name" in text
    assert "$('set-user-name').onchange = e => send({ type: 'voice_save', user_name: e.target.value });" in text
