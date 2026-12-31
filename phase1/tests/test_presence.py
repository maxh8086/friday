"""presence.idle_seconds: the time since the last keyboard or mouse input, read through GetLastInputInfo."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import presence  # noqa: E402


def test_idle_seconds_is_a_non_negative_number():
    value = presence.idle_seconds()
    assert isinstance(value, float) and value >= 0.0


def test_idle_seconds_converts_milliseconds_to_seconds(monkeypatch):
    monkeypatch.setattr(presence, "_read_idle_ms", lambda: 4000)
    assert presence.idle_seconds() == 4.0


def test_idle_seconds_is_zero_when_the_call_fails(monkeypatch):
    def broken():
        raise OSError("GetLastInputInfo failed")
    monkeypatch.setattr(presence, "_read_idle_ms", broken)
    assert presence.idle_seconds() == 0.0


def test_present_window_is_five_minutes():
    assert presence.PRESENT_SECONDS == 300
