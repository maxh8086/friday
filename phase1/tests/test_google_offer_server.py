"""
The check-first offer in the server (server.py): when the time of the last read is kept for each service (the
`checked_mail` and `checked_calendar` rows of the meta table), and the question, the yes and the no (Task 3).
Made-up senders only (Sam, the bank). No network: google_fakes.py answers every Google call, and the memory store
is a temporary file (conftest.py).
"""

import asyncio
import sqlite3

import pytest

import google_auth
import kb_store
import mail
import mail_habits
import server
from test_listening import env, run, TIMEOUT   # noqa: F401
from test_google_server import events, inbox, no_model, friday_lines, views, ask   # noqa: F401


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
