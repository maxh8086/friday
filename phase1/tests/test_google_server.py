"""
Calendar and mail in the HUD (server.py, hud\\index.html): the view message, the replies when Google is not connected,
the privacy rule (mail and calendar text goes to no model, log, daily note, store or turn log), the Settings sign-in
messages, and the pop-up's page structure. No network: google_fakes.py answers every Google call.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_google_server.py
"""

import asyncio
import json
import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server          # noqa: E402
import google_auth     # noqa: E402
import calendar_read   # noqa: E402
import mail            # noqa: E402
import llama           # noqa: E402
import local_chat      # noqa: E402
import turnlog         # noqa: E402
import usage_log       # noqa: E402
import google_fakes    # noqa: E402
from google_fakes import install, connect, json_reply   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402

SENTINEL = "ZEBRA-SENTINEL-4471"
PAGE = Path(__file__).parent.parent / "hud" / "index.html"
CALENDAR_URL = calendar_read.CALENDAR_URL
TODAY = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)   # the server reads the real today


def friday_lines(state):
    return [m["text"] for m in state.sent if m.get("type") == "transcript" and m.get("who") == "friday"]


def views(state):
    return [m for m in state.sent if m.get("type") == "google_view"]


def ask(state, text):
    run(state, lambda: asyncio.wait_for(state.j.handle(text, source="typed"), TIMEOUT))


@pytest.fixture
def no_model(monkeypatch):
    """A Google request must never reach a model, the request log's model, or the Local chat."""
    def refuse(*args, **kwargs):
        raise AssertionError("a Google request reached a model")
    monkeypatch.setattr(server.Friday, "_ask_claude", refuse)
    monkeypatch.setattr(server.Friday, "_ask_local", refuse)
    monkeypatch.setattr(local_chat, "request", refuse, raising=False)
    monkeypatch.setattr(llama, "stream_chat", refuse, raising=False)


@pytest.fixture
def events(monkeypatch):
    fake = install(monkeypatch)
    connect()
    items = [
        {"summary": f"Design review {SENTINEL}", "location": f"Room {SENTINEL}",
         "start": {"dateTime": TODAY.replace(hour=9).astimezone().isoformat()},
         "end": {"dateTime": TODAY.replace(hour=10).astimezone().isoformat()}},
        {"summary": "Offsite", "start": {"date": f"{TODAY:%Y-%m-%d}"}, "end": {"date": f"{TODAY + timedelta(days=1):%Y-%m-%d}"}},
    ]
    fake.route(CALENDAR_URL, lambda m, u, h, b: json_reply({"items": items}))
    return fake


@pytest.fixture
def inbox(monkeypatch, events):
    listing = {"messages": [{"id": "m1"}, {"id": "m2"}]}
    mails = {
        "m1": {"id": "m1", "labelIds": ["UNREAD"], "payload": {"headers": [
            {"name": "From", "value": f"Sam <sam-{SENTINEL}@example.com>"},
            {"name": "Subject", "value": f"Lunch {SENTINEL}"}]}},
        "m2": {"id": "m2", "labelIds": ["CATEGORY_SOCIAL"], "payload": {"headers": [
            {"name": "From", "value": "LinkedIn <messages-noreply@linkedin.com>"},
            {"name": "Subject", "value": f"Profile {SENTINEL}"}]}},
    }
    events.route(mail.LIST_URL + "?", lambda m, u, h, b: json_reply(listing))
    events.route(mail.LIST_URL + "/", lambda m, u, h, b: json_reply(mails[u.split("/")[-1].split("?")[0]]))
    return events


# ---------------------------------------------------------------------------
# The view and the replies
# ---------------------------------------------------------------------------
def test_calendar_request_sends_the_view_and_speaks_counts(env, events, no_model):
    ask(env, "what's on my calendar")
    assert friday_lines(env) == ["You have 2 events today, at 9:00 am, and 1 all day. Their names are on the screen."]
    [view] = views(env)
    assert set(view) == {"type", "kind", "title", "rows", "more"}
    assert view["kind"] == "calendar" and view["title"] == "Calendar today" and view["more"] is False
    assert view["rows"][0] == {"left": "9:00 am to 10:00 am", "main": f"Design review {SENTINEL}",
                               "sub": f"Room {SENTINEL}", "unread": False, "linkedin": False}


def test_mail_request_sends_rows_with_linkedin_and_unread(env, inbox, no_model):
    ask(env, "check my mail")
    [view] = views(env)
    assert view["kind"] == "mail" and view["title"] == "Mail today"
    assert view["rows"][0]["unread"] is True and view["rows"][0]["sub"] == ""
    assert view["rows"][1]["linkedin"] is True and view["rows"][1]["sub"] == "Social"
    assert all(set(row) == {"key", "left", "main", "sub", "unread", "linkedin", "keep", "at"} for row in view["rows"])
    assert "m1" not in [row["main"] for row in view["rows"]]   # mail ids are never sent to the HUD


def test_linkedin_request_sends_only_linkedin_rows(env, inbox, no_model):
    ask(env, "show my linkedin mail")
    [view] = views(env)
    assert [row["linkedin"] for row in view["rows"]] == [True]
    assert friday_lines(env) == ["You have 1 LinkedIn mail in your inbox. It is on the screen."]


def test_other_days_are_refused_without_a_call(env, events, no_model):
    ask(env, "what's on my calendar tomorrow")
    assert friday_lines(env) == ["I can only read today's calendar for now."]
    assert events.gets(CALENDAR_URL) == [] and views(env) == []


def test_not_connected_says_so(env, monkeypatch, no_model):
    ask(env, "check my mail")
    assert friday_lines(env) == ["Google isn't connected. Open Settings and press Connect Google."]
    assert views(env) == []


def test_an_expired_sign_in_says_so(env, events, no_model):
    connect()
    google_auth._write_protected(google_auth.TOKEN_FILE, json.dumps({"expired": True}).encode())
    ask(env, "what's on my calendar")
    assert friday_lines(env) == [
        "Your Google sign-in has expired. Open Settings and connect Google again."]


def test_a_google_error_is_spoken_as_it_is_and_another_error_is_generic(env, events, monkeypatch, no_model, caplog):
    def broken(now=None):
        raise google_auth.GoogleError("Google returned error 500.")
    monkeypatch.setattr(calendar_read, "today", broken)
    ask(env, "what's on my calendar")
    assert friday_lines(env) == ["Google returned error 500."]

    def crash(now=None):
        raise RuntimeError(f"boom {SENTINEL}")
    monkeypatch.setattr(calendar_read, "today", crash)
    caplog.set_level(logging.ERROR)
    ask(env, "what's on my calendar")
    assert friday_lines(env)[-1] == "I couldn't read that from Google."
    assert "Google request failed: RuntimeError" in caplog.text and SENTINEL not in caplog.text


def test_a_google_request_is_not_kept_as_the_last_question(env, events, no_model):
    env.j.last_question = "earlier question"
    ask(env, "what's on my calendar")
    assert env.j.last_question == "earlier question"


# ---------------------------------------------------------------------------
# Privacy: no mail or calendar text in any file, the request log, the daily note, the store or the logs
# ---------------------------------------------------------------------------
def every_file_text(root, skip):
    for path in Path(root).rglob("*"):
        if path.is_file() and skip not in path.parts:
            yield path, path.read_bytes().decode("utf-8", errors="ignore")


@pytest.fixture
def folders(env, tmp_path, monkeypatch):
    monkeypatch.setattr(turnlog, "DIR", tmp_path / "turns")
    monkeypatch.setattr(usage_log, "DIR", tmp_path / "usage")
    assert str(server.LOG_FILE).startswith(str(tmp_path)), "the test log is not in the temporary folder"
    return tmp_path


def test_calendar_and_mail_text_is_stored_nowhere(env, inbox, folders, caplog, no_model):
    caplog.set_level(logging.DEBUG)
    ask(env, "what's on my calendar")
    ask(env, "show my linkedin mail")
    ask(env, "check my mail")
    for path, text in every_file_text(folders, "google"):
        assert SENTINEL not in text, path
        assert "what's on my calendar" not in text and "check my mail" not in text, path
    assert SENTINEL not in caplog.text


def test_the_same_check_finds_an_ordinary_request_in_each_place(env, folders, no_model):
    ask(env, "what time is it")
    hits = [str(path) for path, text in every_file_text(folders, "google") if "what time is it" in text]
    assert any(h.endswith("log.jsonl") for h in hits), hits
    assert any("vault" in h for h in hits), hits
    assert any("conversations" in h for h in hits), hits


def test_an_error_that_holds_the_text_is_logged_by_type_only(env, monkeypatch, caplog, no_model):
    install(monkeypatch)
    connect()

    def crash(*args, **kwargs):
        raise ValueError(f"contains {SENTINEL} and a title")
    monkeypatch.setattr(mail, "page", crash)
    caplog.set_level(logging.DEBUG)
    ask(env, "check my mail")
    assert SENTINEL not in caplog.text
    assert friday_lines(env) == ["I couldn't read that from Google."]


# ---------------------------------------------------------------------------
# Settings: the WebSocket messages, tested through the functions they call
# ---------------------------------------------------------------------------
def test_google_status_reports_the_state(env, monkeypatch):
    sent = []
    env.j.send_from_thread = sent.append
    assert google_auth.status() == "not_set_up"
    install(monkeypatch)
    connect()
    assert google_auth.status() == "connected"


def test_google_connect_without_a_client_says_how_to_set_it_up(env, monkeypatch):
    sent = []
    env.j.send_from_thread = sent.append
    env.j.google_connect()
    assert sent == [{"type": "google", "state": "not_set_up", "message": (
        "Save your Google client file as data\\google_client.json, then press Connect Google.")}]


def test_google_connect_reports_signing_in_then_the_answer_and_never_the_url(env, monkeypatch):
    install(monkeypatch)
    connect()
    sent, opened = [], []
    env.j.send_from_thread = sent.append
    monkeypatch.setattr(google_auth, "start_sign_in", lambda open_url, on_done: (
        open_url("https://accounts.google.com/o/oauth2/v2/auth?state=SECRET-STATE"),
        on_done(True, "Connected to Google.")))
    monkeypatch.setattr(server.webbrowser, "open", opened.append)
    env.j.google_connect()
    assert sent[0] == {"type": "google", "state": "connected", "message": "Connected to Google."}
    assert sent[1] == {"type": "google", "state": "signing_in"}
    assert all("SECRET-STATE" not in json.dumps(m) and "accounts.google" not in json.dumps(m) for m in sent)


# ---------------------------------------------------------------------------
# HUD page, as text
# ---------------------------------------------------------------------------
def test_the_pop_up_and_settings_have_their_ids():
    page = PAGE.read_text(encoding="utf-8")
    for needle in ('id="google-state"', 'id="google-connect"', 'id="google-popup"', 'role="dialog"',
                   'aria-labelledby="google-popup-title"', 'id="google-table"', 'id="google-close"',
                   "Friday reads your calendar and mail, and changes mail only when you press a button, say yes to a "
                   "question Friday asks you, or through a mail rule while \"Clean up mail by my rules\" is on."):
        assert needle in page, needle


def test_the_google_rendering_never_writes_html_from_a_message():
    page = PAGE.read_text(encoding="utf-8")
    start = page.index("/* ---------- Google")
    block = page[start:page.index("/* ---------- wake name")]
    assert "function renderGoogle" in block and "function googleRow" in block
    assert "innerHTML" not in block and "insertAdjacentHTML" not in block
    assert "document.createElement" in block and "textContent" in block


# ---------------------------------------------------------------------------
# Review fixes: the Google helpers sit with the other module-level helpers, not between the page path and DATA
# ---------------------------------------------------------------------------
def test_the_google_helpers_are_not_between_the_page_path_and_data():
    source = Path(server.__file__).read_text(encoding="utf-8")
    assert source.index("HUD_PAGE = HERE") < source.index('DATA = HERE / "data"')
    assert source.index("def google_request") < source.index("class ReplyStream")
    assert source.index("GOOGLE_SETUP_TEXT = ") < source.index("class ReplyStream")
    assert not (source.index("HUD_PAGE = HERE") < source.index("def google_request") < source.index('DATA = HERE / "data"'))


def test_a_calendar_request_starts_the_calendar_memory_sync(env, events, no_model, monkeypatch):
    import kb_calendar
    started = []
    monkeypatch.setattr(kb_calendar, "start_background", lambda now=None: started.append(1) or True)
    ask(env, "what's on my calendar")
    assert started == [1]
