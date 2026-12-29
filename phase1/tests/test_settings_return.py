"""Each save function in settings.py returns the value it saved (the pair follow-up and daily summary were mixed up)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import settings   # noqa: E402


def test_save_follow_up_returns_the_saved_flag():
    assert settings.save_follow_up(True) is True
    assert settings.save_follow_up(False) is False
    assert settings.follow_up() is False


def test_save_daily_summary_returns_the_saved_flag():
    assert settings.save_daily_summary(False) is False
    assert settings.save_daily_summary(True) is True
    assert settings.daily_summary() is True
