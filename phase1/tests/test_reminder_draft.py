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
