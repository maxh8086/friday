"""Full, short or silent: the saved type, office hours, others in the room, and changing it by voice."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import broker_style   # noqa: E402
import settings       # noqa: E402

FRIDAY = datetime(2027, 1, 1, 11, 0)        # a Friday, inside 09:00 to 18:00
EVENING = datetime(2027, 1, 1, 20, 0)
SATURDAY = datetime(2027, 1, 2, 11, 0)


def test_defaults():
    assert settings.broker_reply() == "full"
    assert settings.office_hours() == (False, "09:00", "18:00")
    assert settings.silent_with_others() is False and settings.trigger_news() is True


def test_bad_saved_values_fall_back():
    settings._save_preference(settings.BROKER_REPLY_KEY, "loud")
    settings._save_preference(settings.OFFICE_HOURS_KEY, {"on": True, "start": "25:00", "end": "x"})
    assert settings.broker_reply() == "full"
    assert settings.office_hours() == (True, "09:00", "18:00")
    with pytest.raises(ValueError):
        settings.save_broker_reply("loud")
    with pytest.raises(ValueError):
        settings.save_office_hours(True, "9", "18:00")


@pytest.mark.parametrize("text, want", [
    ("broker replies short", ("style", "short")), ("Broker replies silent.", ("style", "silent")),
    ("broker replies full", ("style", "full")), ("broker ke jawab chhote", ("style", "short")),
    ("broker ke jawab chup", ("style", "silent")), ("ब्रोकर के जवाब पूरे", ("style", "full")),
    ("silent in office hours", ("office", True)), ("office hours silent band karo", ("office", False)),
    ("ऑफिस में चुप रहो", ("office", True)), ("don't be silent in office hours", ("office", False)),
    ("silent when others are here", ("others", True)), ("log ho to chup raho", ("others", True)),
    ("don't be silent when others are here", ("others", False)),
    ("be silent", None), ("short", None), ("broker replies", None),
])
def test_voice_commands(text, want):
    assert broker_style.command(text) == want


@pytest.mark.parametrize("text, rest, style", [
    ("upstox funds silent", "upstox funds", "silent"), ("upstox funds short.", "upstox funds", "short"),
    ("zerodha positions chup", "zerodha positions", "silent"), ("upstox funds", "upstox funds", None),
    ("full margin", "full margin", None), ("silent", "silent", None),
])
def test_a_word_at_the_end_holds_for_one_answer(text, rest, style):
    assert broker_style.strip_one_off(text) == (rest, style)


def test_the_saved_type_is_used():
    style = broker_style.Style()
    assert style.current(EVENING, 0) == "full"
    settings.save_broker_reply("short")
    assert style.current(EVENING, 0) == "short"


@pytest.mark.parametrize("moment, want", [(FRIDAY, "silent"), (EVENING, "full"), (SATURDAY, "full")])
def test_office_hours_are_silent_on_weekdays(moment, want):
    settings.save_office_hours(True, "09:00", "18:00")
    assert broker_style.Style().current(moment, 0) == want


@pytest.mark.parametrize("hour, want", [(23, "silent"), (5, "silent"), (12, "full")])
def test_office_hours_may_cross_midnight(hour, want):
    settings.save_office_hours(True, "22:00", "06:00")
    assert broker_style.Style().current(datetime(2027, 1, 5, hour), 0) == want


def test_equal_start_and_end_are_never_silent():
    settings.save_office_hours(True, "09:00", "09:00")
    assert broker_style.Style().current(FRIDAY, 0) == "full"


def test_another_voice_is_silent_for_ten_minutes_when_switched_on():
    style = broker_style.Style()
    style.note_other_voice(1000)
    assert style.current(EVENING, 1001) == "full"           # switched off
    settings.save_silent_with_others(True)
    assert style.current(EVENING, 1599) == "silent"
    assert style.current(EVENING, 1601) == "full"


def test_a_spoken_change_holds_while_the_reason_to_be_silent_lasts():
    settings.save_office_hours(True, "09:00", "18:00")
    style = broker_style.Style()
    style.choose("full", FRIDAY, 0)
    assert style.current(FRIDAY, 10) == "full"
    assert style.current(datetime(2027, 1, 4, 11), 99999) == "silent"   # Monday: the change has ended

    settings.save_office_hours(False, "09:00", "18:00")
    settings.save_silent_with_others(True)
    style = broker_style.Style()
    style.note_other_voice(0)
    style.choose("short", EVENING, 10)
    assert style.current(EVENING, 20) == "short"
    style.note_other_voice(5000)                            # ten minutes passed, then another voice again
    assert style.current(EVENING, 5001) == "silent"


def test_one_off_beats_the_rules_and_mute_beats_everything():
    settings.save_office_hours(True, "09:00", "18:00")
    style = broker_style.Style()
    assert style.current(FRIDAY, 0, one_off="full") == "full"
    assert style.current(FRIDAY, 0, one_off="full", muted=True) == "silent"


def test_a_change_made_in_an_overnight_window_holds_past_midnight():
    settings.save_office_hours(True, "22:00", "06:00")
    style = broker_style.Style()
    style.choose("full", datetime(2027, 1, 5, 23), 0)
    assert style.current(datetime(2027, 1, 6, 1), 10) == "full"
    assert style.current(datetime(2027, 1, 6, 23), 99999) == "silent"


@pytest.mark.parametrize("text, want", [
    ("office hours 9 to 6", ("hours", ("09:00", "18:00"))),
    ("set office hours from 10 to 7.30", ("hours", ("10:00", "19:30"))),
    ("office hours 9:30 se 6 tak", ("hours", ("09:30", "18:00"))),
    ("office hours 10 pm to 6 am", ("hours", ("22:00", "06:00"))),
    ("ऑफिस का समय ९ से ६ तक", ("hours", ("09:00", "18:00"))),
    ("office hours 25 to 6", None), ("office hours 9 to 9", None), ("office hours", None),
    ("tell me when triggers execute", ("triggers", True)), ("trigger news on", ("triggers", True)),
    ("trigger news off", ("triggers", False)), ("stop telling me about triggers", ("triggers", False)),
    ("trigger ki khabar do", ("triggers", True)), ("ट्रिगर की खबर बंद करो", ("triggers", False)),
])
def test_times_and_trigger_news_by_voice(text, want):
    assert broker_style.command(text) == want


@pytest.mark.parametrize("text, want", [
    ("office hours 9 am to 9 pm", ("09:00", "21:00")),
    ("office hours 9 am to 6", ("09:00", "18:00")),
    ("office hours 10 pm to 6", ("22:00", "06:00")),
])
def test_am_and_pm_are_read_as_said(text, want):
    assert broker_style.command(text) == ("hours", want)
