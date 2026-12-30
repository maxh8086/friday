"""
A reminder read from a local model's words and time (reminders.draft_from). Pure: nothing is stored until a yes.
"""

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import reminders   # noqa: E402

NOW = datetime(2026, 12, 29, 14, 5).timestamp()


def at(h, m=0, day=29):
    return datetime(2026, 12, day, h, m).timestamp()


@pytest.mark.parametrize("what, when, said, expected", [
    ("paani peene", "at 6", "mujhe 6 baje paani peene ka yaad dilana", ("paani peene", at(18))),
    ("दवा लेने", "tomorrow at 9 am", "कल सुबह नौ बजे दवा लेने की याद दिलाना", ("दवा लेने", at(9, day=30))),
    ("call the bank", "in 20 minutes", "nudge me in 20 minutes to call the bank", ("call the bank", at(14, 25))),
    ("", "at 6 pm", "shaam 6 baje yaad dilana", ("reminder", at(18))),
])
def test_a_good_reply_becomes_a_draft(what, when, said, expected):
    d = reminders.draft_from(what, when, said, NOW)
    assert (d.text, d.due) == expected
    assert reminders._load() == []


@pytest.mark.parametrize("what, when, said", [
    ("chai", "now", "6 baje chai"),
    ("chai", "on monday at 6", "monday 6 baje chai"),
    ("chai", "today at 9 am", "9 baje chai"),                       # passed
    ("chai", "in 9000 hours", "9000 ghante baad chai"),             # over a year
    ("chai", "at 6 pm", "chai ka yaad dilana"),                     # no number: the model invented it
    ("the dishes", "at 6 pm", "remind me to do the dishes"),        # "do" is not 2 here
    ("call the doctor", "at 6", "6 baje chai"),                     # words not said
])
def test_a_bad_reply_is_refused(what, when, said):
    assert reminders.draft_from(what, when, said, NOW) is None


NOW9 = datetime(2026, 12, 29, 9, 0).timestamp()
NOW19 = datetime(2026, 12, 29, 19, 0).timestamp()
NOW22 = datetime(2026, 12, 29, 22, 0).timestamp()


@pytest.mark.parametrize("what, when, said, expected", [
    ("दवा खाना", "at 6", "6 बजे दवा खाने की याद दिलाना", ("दवा खाना", at(18))),           # rule 1: ना/ने
    ("bhejna", "at 6 pm", "6 pm pe bhejne ka yaad dilana", ("bhejna", at(18))),           # rule 1: na/ne
    ("chai", "tonight at 9", "raat 9 baje chai", ("chai", at(21))),                        # rule 2: 5 to 11 is pm
    ("chai", "tonight at 12", "raat 12 baje chai", ("chai", at(0, day=30))),               # rule 2: the coming midnight
    ("chai", "tonight at 2", "raat 2 baje chai", ("chai", at(2, day=30))),                 # rule 2: early morning, next day
    ("chai", "at 6 am", "6 am chai", ("chai", at(6, day=30))),                             # rule 3: passed, so tomorrow
])
def test_the_verb_ending_tonight_and_passed_am_pm_rules_are_accepted(what, when, said, expected):
    d = reminders.draft_from(what, when, said, NOW)
    assert (d.text, d.due) == expected


@pytest.mark.parametrize("now, what, when, said, expected", [
    (NOW9, "chai", "at 6 am", "6 am chai", ("chai", at(6, day=30))),                       # rule 3 at 9 am
    (NOW19, "chai", "at 6 pm", "6 pm chai", ("chai", at(18, day=30))),                     # rule 3 at 7 pm
])
def test_a_passed_am_pm_clock_with_no_day_word_is_tomorrow(now, what, when, said, expected):
    d = reminders.draft_from(what, when, said, now)
    assert (d.text, d.due) == expected


@pytest.mark.parametrize("now, what, when, said", [
    (NOW, "bhejna", "at 6 pm", "6 pm pe bhejte ka yaad dilana"),       # rule 1: bhejte is not a verb ending of bhejna
    (NOW, "ana", "at 6 pm", "6 pm ko ane ka yaad dilana"),             # rule 1: Latin under 4 letters
    (NOW, "ghar", "at 6 pm", "6 pm ghare ka yaad dilana"),             # rule 1: e is not na or ne
    (NOW, "chai", "tonight at 9 am", "raat 9 am chai"),                # rule 2: explicit am wins, and it has passed
    (NOW22, "chai", "tonight at 9", "raat 9 baje chai"),               # rule 2: 9 pm has passed
    (NOW9, "chai", "today at 9 am", "9 am chai"),                      # rule 3: today never moves to tomorrow
])
def test_a_reply_that_breaks_the_new_rules_is_refused(now, what, when, said):
    assert reminders.draft_from(what, when, said, now) is None
