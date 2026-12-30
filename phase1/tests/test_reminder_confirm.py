"""
Every new reminder is read back and stored only on yes (reminders.handle -> Draft, confirm; server.Friday asks).
Timers and the list and cancel commands stay immediate. The clock the reminder code reads is pinned to
NOON, so "in 10 minutes" never falls on the next day however late the tests run.
"""

import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import reminders   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, friday_lines   # noqa: F401,E402

NOON = time.mktime((2026, 12, 28, 12, 0, 0, 0, 0, -1))
PASSED = "That time has passed, so I didn't set it."


@pytest.fixture(autouse=True)
def noon(monkeypatch):
    # only the reminder module's clock: the server's own timers keep the real one
    monkeypatch.setattr(reminders, "time", SimpleNamespace(time=lambda: NOON))


def stored():
    return reminders._load()


def test_a_new_reminder_asks_first_and_stores_nothing(env):
    ask(env, "remind me to call the bank in 20 minutes")
    assert friday_lines(env)[-1].startswith("Set a reminder at ")
    assert friday_lines(env)[-1].endswith(": call the bank. Yes or no?")
    assert reminders._load() == []


def test_yes_stores_it(env):
    ask(env, "remind me to call the bank in 20 minutes")
    ask(env, "yes")
    assert [r["text"] for r in reminders._load()] == ["call the bank"]
    assert friday_lines(env)[-1].startswith("I'll remind you to call the bank at ")


@pytest.mark.parametrize("reply", ["no", "nahi"])
def test_no_stores_nothing(env, reply):
    ask(env, "remind me to call the bank in 20 minutes")
    ask(env, reply)
    assert friday_lines(env)[-1] == "Not set."
    assert reminders._load() == []


def test_a_second_request_replaces_the_first(env):
    ask(env, "remind me to drink tea in 5 minutes")
    ask(env, "remind me to buy milk in 5 minutes")
    ask(env, "yes")
    assert [r["text"] for r in reminders._load()] == ["buy milk"]


def test_a_late_yes_stores_nothing():
    late = reminders.Draft("call the bank", NOON - 1)
    assert reminders.confirm(late) == PASSED
    assert reminders._load() == []


def test_a_timer_is_still_immediate(env):
    ask(env, "set a timer for 10 minutes")
    assert [r["text"] for r in reminders._load()] == [reminders.TIMER_TEXT]
    assert friday_lines(env)[-1].startswith("Timer set.")
    assert "Yes or no?" not in friday_lines(env)[-1]


def test_hindi_request_gets_a_hindi_question_and_reply(env, monkeypatch):
    # the clock is frozen at NOON: the Hindi question says "आज" (today), which is false in the last minutes of a day
    class FrozenClock:
        def __getattr__(self, name):
            return getattr(time, name)

        def time(self):
            return NOON
    monkeypatch.setattr(reminders, "time", FrozenClock())
    ask(env, "10 मिनट बाद chai याद दिलाना")
    assert friday_lines(env)[-1].startswith("आज ")
    assert "reminder लगाऊँ: chai. हाँ या नहीं?" in friday_lines(env)[-1]
    assert reminders._load() == []
    ask(env, "हाँ")
    assert [r["text"] for r in reminders._load()] == ["chai"]
    assert "लग गया: chai." in friday_lines(env)[-1]


def test_the_question_is_logged_as_said(env, monkeypatch):
    calls = []
    monkeypatch.setattr(env.j, "log", lambda *args, **kwargs: calls.append(args))
    ask(env, "remind me to call the bank in 20 minutes")
    assert calls and calls[-1][1].endswith("Yes or no?")
    assert "Asked before searching the web." not in calls[-1][1]


def test_no_words_question_has_no_colon(env):
    ask(env, "remind me in 20 minutes")
    assert re.fullmatch(r"Set a reminder at \d{1,2}:\d{2} (am|pm) (today|tomorrow)\. Yes or no\?",
                        friday_lines(env)[-1])


def test_a_readable_request_returns_a_draft_and_stores_nothing():
    out = reminders.handle("remind me to call the bank in 20 minutes", now=NOON)
    assert isinstance(out, reminders.Draft)
    assert (out.text, out.due) == ("call the bank", NOON + 1200)
    assert reminders._load() == []


def test_an_unreadable_new_reminder_is_refused_as_unread():
    out = reminders.handle("remind me to call", now=NOON)
    assert isinstance(out, reminders.Unread)
    assert out.startswith("I couldn't set that.")


def test_an_alarm_refusal_is_not_unread():
    out = reminders.handle("set an alarm for 7", now=NOON)
    assert isinstance(out, str) and not isinstance(out, reminders.Unread)
