"""
The check-first offer in the server (server.py): when the time of the last read is kept for each service (the
`checked_mail` and `checked_calendar` rows of the meta table), and the question, the yes and the no (Task 3).
Made-up senders only (Sam, the bank). No network: google_fakes.py answers every Google call, and the memory store
is a temporary file (conftest.py).
"""

import asyncio
import json
import sqlite3
import urllib.parse

import pytest

import calendar_read
import google_auth
import intent
import kb_store
import mail
import mail_habits
import server
import settings
import websearch
from test_listening import env, run, TIMEOUT   # noqa: F401
from test_google_server import events, inbox, no_model, friday_lines, views, ask   # noqa: F401
from test_google_server import folders, every_file_text   # noqa: F401
from google_fakes import connect   # noqa: F401


def checked(service):
    return kb_store.meta_get("checked_" + service)


# ---------------------------------------------------------------------------
# Task 2: the time of the last read, per service
# ---------------------------------------------------------------------------
def test_a_mail_command_marks_mail_only(env, inbox, no_model):
    ask(env, "check my mail")
    assert checked("mail") is not None
    assert checked("calendar") is None


def test_a_calendar_command_marks_calendar_only(env, events, no_model):
    ask(env, "what's on my calendar")
    assert checked("calendar") is not None
    assert checked("mail") is None


def test_the_daily_summary_marks_both(env, inbox, no_model):
    ask(env, "daily summary")
    assert checked("mail") is not None and checked("calendar") is not None


def test_a_failed_mail_read_marks_nothing(env, inbox, monkeypatch, no_model):
    def broken(*args, **kwargs):
        raise google_auth.GoogleError("Google returned error 500.")
    monkeypatch.setattr(mail, "page", broken)
    ask(env, "check my mail")
    assert friday_lines(env) == ["Google returned error 500."]
    assert checked("mail") is None and checked("calendar") is None


def test_the_mail_habit_count_marks_nothing(env, inbox, no_model):
    mail_habits.sync()
    assert checked("mail") is None and checked("calendar") is None


def test_a_store_that_cannot_be_written_still_gives_the_mail_reply(env, inbox, monkeypatch, no_model):
    def locked(key, value):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(kb_store, "meta_set", locked)
    ask(env, "check my mail")
    assert len(views(env)) == 1
    assert friday_lines(env) and "disk" not in friday_lines(env)[-1]


def test_next_group_shows_held_mail_and_marks_nothing(env, events, monkeypatch, no_model):
    monkeypatch.setattr(env.j, "_group_next", lambda hindi=False: ("Next group.", None))
    env.j._google_reply("group", "next")
    assert checked("mail") is None


def test_a_successful_connect_clears_both_times(env, monkeypatch):
    kb_store.meta_set("checked_mail", "1000.0")
    kb_store.meta_set("checked_calendar", "1000.0")
    captured = {}
    monkeypatch.setattr(google_auth, "start_sign_in", lambda open_url, on_done: captured.update(done=on_done))
    monkeypatch.setattr(env.j, "send_from_thread", lambda message: None)
    monkeypatch.setattr(env.j, "_after_connect", lambda: None)
    env.j.google_connect()
    captured["done"](True, "Connected.")
    assert checked("mail") is None and checked("calendar") is None


def test_a_failed_connect_keeps_the_times(env, monkeypatch):
    kb_store.meta_set("checked_mail", "1000.0")
    captured = {}
    monkeypatch.setattr(google_auth, "start_sign_in", lambda open_url, on_done: captured.update(done=on_done))
    monkeypatch.setattr(env.j, "send_from_thread", lambda message: None)
    env.j.google_connect()
    captured["done"](False, "Sign-in stopped.")
    assert checked("mail") == "1000.0"


# ---------------------------------------------------------------------------
# Task 3: the offer, and the yes or no to it
# ---------------------------------------------------------------------------
NEVER_CHECKED = "I haven't checked your mail yet. Shall I check now?"


def offer_turn(state, text, wait=0.0):
    """One request, then (optionally) a wait, so a 30-second question can run out inside the test."""
    async def body():
        await asyncio.wait_for(state.j.handle(text, source="typed"), TIMEOUT)
        if wait:
            await asyncio.sleep(wait)
    run(state, body)


def open_question(state):
    return state.j.asks.current()


@pytest.fixture
def no_picker(monkeypatch):
    """The offer comes before the picker: the picker must not run for an offered question."""
    def refuse(*args, **kwargs):
        raise AssertionError("the picker ran for a question that was offered")
    monkeypatch.setattr(intent, "pick", refuse)


def test_an_unclear_mail_question_asks_once_and_checks_nothing(env, inbox, no_model, no_picker):
    offer_turn(env, "anything from the bank?")
    assert friday_lines(env) == [NEVER_CHECKED]
    assert open_question(env)["kind"] == "check_google"
    assert open_question(env)["service"] == "mail" and open_question(env)["word"] == "bank"
    assert views(env) == [] and inbox.gets(mail.LIST_URL) == []


def test_a_yes_searches_the_inbox_for_the_word_and_shows_the_table(env, inbox, no_model, no_picker):
    offer_turn(env, "anything from the bank?")
    ask(env, "yes")
    assert friday_lines(env)[-1] == 'I found 2 mails in your inbox for "bank". They\'re on the screen.'
    [view] = views(env)
    assert view["kind"] == "mail" and view["filter"] == "search" and view["query"] == "bank"
    assert any('in:inbox "bank"' in urllib.parse.unquote_plus(call[1]) for call in inbox.gets(mail.LIST_URL))
    assert open_question(env) is None


def test_a_no_says_okay_and_checks_nothing(env, inbox, no_model, no_picker):
    offer_turn(env, "anything from the bank?")
    ask(env, "no")
    assert friday_lines(env)[-1] == "Okay."
    assert views(env) == [] and inbox.gets(mail.LIST_URL) == []
    assert open_question(env) is None


def test_a_new_request_closes_the_question_and_is_handled(env, inbox, no_model, no_picker):
    offer_turn(env, "anything from the bank?")
    ask(env, "check my mail")
    assert open_question(env) is None
    [view] = views(env)
    assert view["filter"] == "today"


def test_thirty_seconds_without_an_answer_closes_the_question(env, inbox, monkeypatch, no_model, no_picker):
    monkeypatch.setattr(websearch, "ANSWER_SECONDS", 0.01)
    offer_turn(env, "anything from the bank?", wait=0.2)
    assert open_question(env) is None
    assert views(env) == [] and inbox.gets(mail.LIST_URL) == []


def test_not_connected_gives_the_line_and_no_question(env, no_model, no_picker):
    offer_turn(env, "anything from the bank?")
    assert friday_lines(env) == ["Google isn't connected. Open Settings and press Connect Google."]
    assert open_question(env) is None


def test_an_expired_sign_in_gives_its_line_and_no_question(env, events, no_model, no_picker):
    connect()
    google_auth._write_protected(google_auth.TOKEN_FILE, json.dumps({"expired": True}).encode())
    offer_turn(env, "anything from the bank?")
    assert friday_lines(env) == ["Your Google sign-in has expired. Open Settings and connect Google again."]
    assert open_question(env) is None


def test_another_day_on_the_calendar_gets_the_today_only_line(env, events, no_model, no_picker):
    offer_turn(env, "am I busy on Friday?")
    assert friday_lines(env) == ["I can only read today's calendar for now."]
    assert open_question(env) is None and events.gets(calendar_read.CALENDAR_URL) == []


def test_a_work_computer_is_never_offered(env, monkeypatch):
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    assert env.j._check_offer("anything from the bank?", False) is None


def test_a_hinglish_question_gets_hindi_lines_and_haan_answers(env, inbox, no_model, no_picker):
    offer_turn(env, "bank se koi mail aaya?")
    [line] = friday_lines(env)     # the transcript writes the Hindi full stop as a plain stop
    assert line.startswith("मैंने अभी तक आपका मेल नहीं देखा") and line.endswith("अभी देखूँ?")
    ask(env, "haan")
    assert friday_lines(env)[-1].startswith('"bank" के लिए') and "मेल मिले" in friday_lines(env)[-1]


def test_the_question_and_the_word_are_stored_nowhere(env, inbox, folders, no_model, no_picker):
    offer_turn(env, "anything from the bank?")
    ask(env, "yes")
    for path, text in every_file_text(folders, "google"):
        assert "bank" not in text and "anything from" not in text, path


def test_check_my_mail_still_checks_at_once(env, inbox, no_model, no_picker):
    ask(env, "check my mail")
    assert open_question(env) is None and len(views(env)) == 1
