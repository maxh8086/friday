"""
Tests for the end-of-turn wait (end_wait): settings.py, the listening rounds in server.py, the settings message,
voice_save, and the HUD select in hud/index.html. Fakes only: the listening fixtures come from
test_listening.py and test_listen_until_quiet.py.
Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_end_wait.py -q -p no:cacheprovider
"""

import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server     # noqa: E402
import settings   # noqa: E402
from test_listening import env, speech, silence   # noqa: F401,E402  (env is a fixture)
from test_listen_until_quiet import _fresh_listen, _feed   # noqa: E402

PAGE = Path(__file__).parent.parent / "hud" / "index.html"
SERVER = Path(__file__).parent.parent / "server.py"
README = Path(__file__).parent.parent.parent / "README.md"


REAL_SILENCE = server.SILENCE_SECONDS       # captured before the env fixture patches it


def _ends_after(env, quiet_seconds, follow=False):
    """Two seconds of speech, then this much quiet: the end reason, or None when the round is still open."""
    _fresh_listen(env.j, follow)
    return _feed(env.j, speech(2.0) + silence(quiet_seconds))


# ---------------------------------------------------------------------------
# settings.py: the saved value
# ---------------------------------------------------------------------------
def test_end_wait_is_unset_by_default_and_round_trips():
    assert settings.end_wait() is None
    assert settings.save_end_wait(2) == 2.0
    assert settings.end_wait() == 2.0
    assert settings.save_end_wait(1.5) == 1.5
    assert settings.end_wait() == 1.5


def test_end_wait_refuses_other_values_and_bools_and_keeps_the_saved_one():
    settings.save_end_wait(3)
    for bad in (1, 4, 0, 2.5, 6, "3", True, None):
        assert settings.save_end_wait(bad) is None
    assert settings.end_wait() == 3.0, "a refused value is not written"


def test_end_wait_ignores_a_bad_stored_value():
    for bad in (True, 4, "2", None):
        settings.PREFERENCES_FILE.write_text(json.dumps({"end_wait": bad}), encoding="utf-8")
        assert settings.end_wait() is None


# ---------------------------------------------------------------------------
# server.py: a listening round ends at the chosen wait, and not before
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("wait", [1.5, 2, 3, 5])
def test_a_round_ends_at_the_chosen_wait_and_not_before(env, wait):
    settings.save_end_wait(wait)
    assert _ends_after(env, wait - 0.3) is None
    assert _ends_after(env, wait + 0.3) == "silence"


def test_the_saved_wait_overrides_the_constant(env, monkeypatch):
    monkeypatch.setattr(server, "SILENCE_SECONDS", 5.0)
    settings.save_end_wait(1.5)
    assert _ends_after(env, 2.0) == "silence"


def test_unset_wait_uses_the_constant(env, monkeypatch):
    monkeypatch.setattr(server, "SILENCE_SECONDS", 5.0)
    assert settings.end_wait() is None
    assert _ends_after(env, 4.5) is None
    assert _ends_after(env, 5.3) == "silence"


def test_the_default_wait_is_two_seconds():
    assert REAL_SILENCE == 2.0


@pytest.mark.parametrize("wait", [1.5, 3, 5])
def test_a_follow_up_ends_at_the_same_wait(env, wait):
    settings.save_end_wait(wait)
    assert _ends_after(env, wait - 0.3, follow=True) is None
    assert _ends_after(env, wait + 0.3, follow=True) == "silence"


# ---------------------------------------------------------------------------
# settings message and voice_save
# ---------------------------------------------------------------------------
def test_settings_message_carries_end_wait(env):
    assert env.j.settings_message()["end_wait"] is None
    settings.save_end_wait(3)
    assert env.j.settings_message()["end_wait"] == 3.0


def test_voice_save_stores_end_wait():
    text = SERVER.read_text(encoding="utf-8")

    assert re.search(r'if msg\.get\("end_wait"\) is not None:\s*settings\.save_end_wait\(msg\["end_wait"\]\)', text)


# ---------------------------------------------------------------------------
# HUD select and README
# ---------------------------------------------------------------------------
def test_hud_has_the_end_wait_select_and_is_wired():
    text = PAGE.read_text(encoding="utf-8")

    assert '<label for="set-end-wait">End my turn after quiet of</label>' in text
    assert '<select id="set-end-wait">' in text
    assert '<option value="1.5">1.5 s</option>' in text
    assert '<option value="2">2 s (default)</option>' in text
    assert '<option value="3">3 s</option>' in text
    assert '<option value="5">5 s</option>' in text
    assert "if (m.end_wait) $('set-end-wait').value = String(m.end_wait);" in text
    assert "$('set-end-wait').onchange = e => send({ type: 'voice_save', end_wait: parseFloat(e.target.value) });" in text


def test_readme_settings_mention_the_end_wait():
    text = README.read_text(encoding="utf-8")
    settings_lines = [line for line in text.splitlines() if line.startswith("- **Settings screen**")]

    assert settings_lines and "End my turn" in settings_lines[0]
