"""
The mail first look in the server (server.py): when it runs (connect, the first tick, "look at my mail again"), the
reading and the ready or failed messages, the screen the HUD gets (no Gmail ids), the saved choices, dismiss, the
trash, archive and tag buttons with their confirm and undo, stale looks, and a read-only sign-in. The reads of mail
are canned or come from a made-up Gmail (example.com only); no network, no real data folder, and no thread is left
running: every worker is joined inside the test's own event loop.
"""

import asyncio
import hashlib
import re
import threading

import pytest

import google_auth
import kb_store
import mail_first_look as fl
import server
from google_fakes import json_reply
from test_listening import env, run, TIMEOUT   # noqa: F401
from test_google_server import no_model, friday_lines   # noqa: F401
from test_mail_first_look import gmail, mk, many, API   # noqa: F401

LOOK_REPLY = "I'm reading your last 30 days of mail. Nothing will be changed."
NOT_CONNECTED = "Google isn't connected. Open Settings and press Connect Google."
STALE = "That list is out of date. Open your mail again."
NOTHING = "Nothing to change."
ADDRESS = "me@example.com"


@pytest.fixture(autouse=True)
def changeable(monkeypatch):
    """The buttons need a sign-in that may change mail; the read-only tests put it back to False themselves."""
    monkeypatch.setattr(google_auth, "can_change_mail", lambda: True)
    yield


def canned(monkeypatch, rows, replied=(), tags=None, capped=False, missed=0, error=None):
    """Replaces the read of Gmail with a made-up mailbox result. Returns the list of calls."""
    calls = []

    def read(should_stop=None):
        calls.append(1)
        if error is not None:
            raise error
        return {"rows": rows, "replied": set(replied), "tags": dict(tags or {}), "capped": capped, "missed": missed}
    monkeypatch.setattr(fl, "read", read)
    return calls


def url_safe(rows):
    """Made-up mail ids shaped like Gmail's (16 hex characters): mail.fetch and google_auth.post only take those."""
    for row in rows:
        row["id"] = hashlib.md5(row["id"].encode("utf-8")).hexdigest()[:16]
    return rows


def trash_rows():
    """12 promotions over 10 days, all trashed: the TRASH group, ticked at the start."""
    return url_safe(many("deals@example.com", 12, span=10.0, state="trash", category="promotions"))


def usual_rows():
    """4 mails from a sender you usually trash: a row that starts unticked."""
    return url_safe(many("news@example.com", 4, span=2.0, state="trash"))


def in_inbox(gmail_, rows):
    """The made-up Gmail holds the same mails as the canned read, still in the inbox (so a button keeps them)."""
    for row in rows:
        gmail_.add(row["id"], labels=["INBOX", "CATEGORY_PROMOTIONS"], sender="Deals <deals@example.com>")


def sent(env_, kind):
    return [m for m in env_.sent if m.get("type") == kind]


def last(env_, kind):
    return sent(env_, kind)[-1]


def held_look(env_, monkeypatch, rows=None, tags=None):
    """Runs the first look once (canned read) and returns the held look's id."""
    canned(monkeypatch, rows if rows is not None else trash_rows() + usual_rows(), tags=tags or {"Label_1": "Clients"})
    run(env_, lambda: asyncio.to_thread(env_.j._first_look_run))
    return env_.j.first_look["id"]


def ticked_keys(env_):
    return [row["key"] for group in env_.j.first_look["screen"]["groups"] for row in group["rows"] if row["ticked"]]


# ---------------------------------------------------------------------------
# When it runs
# ---------------------------------------------------------------------------
def test_a_connect_runs_the_look_only_when_one_waits(env, monkeypatch):
    started = []
    monkeypatch.setattr(server.Friday, "start_first_look", lambda self: started.append(1))
    monkeypatch.setattr(fl, "on_connected", lambda: False)
    env.j._after_connect()
    assert started == []
    monkeypatch.setattr(fl, "on_connected", lambda: True)
    env.j._after_connect()
    assert started == [1]


def test_a_connect_failure_logs_the_type_only(env, monkeypatch, caplog):
    def boom():
        raise RuntimeError("a sender's name must not be logged")
    monkeypatch.setattr(fl, "on_connected", boom)
    with caplog.at_level("ERROR"):
        env.j._after_connect()
    assert "RuntimeError" in caplog.text
    assert "sender's name" not in caplog.text


def test_the_first_tick_runs_a_waiting_look_and_no_later_tick_does(env, monkeypatch):
    started = []
    monkeypatch.setattr(server.Friday, "start_first_look", lambda self: started.append(1))
    monkeypatch.setattr(fl, "pending", lambda: True)
    run(env, lambda: env.j.first_look_at_start())
    assert started == [1]
    monkeypatch.setattr(fl, "pending", lambda: False)
    run(env, lambda: env.j.first_look_at_start())
    assert started == [1]


@pytest.mark.parametrize("text", ["look at my mail again", "Look at my emails again.", "learn from my mail",
                                  "learn from my emails!", "Friday, look at my mail again", "learn from my mail please"])
def test_look_again_is_answered_at_once_without_a_model(env, monkeypatch, no_model, text):
    started = []
    monkeypatch.setattr(server.Friday, "start_first_look", lambda self: started.append(1))
    monkeypatch.setattr(google_auth, "status", lambda: "connected")
    run(env, lambda: asyncio.wait_for(env.j.handle(text, source="typed"), TIMEOUT))
    assert LOOK_REPLY in friday_lines(env)
    assert started == [1]


@pytest.mark.parametrize("text", ["look at my mail", "look at my mail again tomorrow", "check my mail again"])
def test_other_mail_words_are_not_the_look(env, monkeypatch, text):
    # not a command Friday knows, so it goes to the model, faked here
    monkeypatch.setattr(server.settings, "engine", lambda: "local")
    monkeypatch.setattr(server.Friday, "_ask_local", lambda self, *a, **k: (None, "All good."))
    started = []
    monkeypatch.setattr(server.Friday, "start_first_look", lambda self: started.append(1))
    monkeypatch.setattr(server.Friday, "_google_reply", lambda self, *a: (NOT_CONNECTED, None))
    run(env, lambda: asyncio.wait_for(env.j.handle(text, source="typed"), TIMEOUT))
    assert started == []


def test_look_again_when_not_connected_gives_the_usual_text(env, monkeypatch, no_model):
    started = []
    monkeypatch.setattr(server.Friday, "start_first_look", lambda self: started.append(1))
    monkeypatch.setattr(google_auth, "status", lambda: "signed_out")
    run(env, lambda: asyncio.wait_for(env.j.handle("look at my mail again", source="typed"), TIMEOUT))
    assert NOT_CONNECTED in friday_lines(env)
    assert started == []


def test_a_second_request_while_reading_starts_nothing_new(env, monkeypatch):
    reads = canned(monkeypatch, trash_rows())
    assert env.j.first_look_lock.acquire(blocking=False)     # a run is already going
    try:
        assert env.j.start_first_look() is None
    finally:
        env.j.first_look_lock.release()
    assert reads == []


# ---------------------------------------------------------------------------
# The run and its messages
# ---------------------------------------------------------------------------
def test_a_run_sends_reading_then_ready_without_gmail_ids(env, monkeypatch):
    canned(monkeypatch, trash_rows() + usual_rows(), tags={"Label_1": "Clients"}, capped=True, missed=2)
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))
    states = [m["state"] for m in sent(env, "first_look")]
    assert states == ["reading", "ready"]
    ready = last(env, "first_look")
    assert re.fullmatch(r"[0-9a-f]{32}", ready["look"])
    assert ready["capped"] is True and ready["missed"] == 2
    assert ready["can_change"] == google_auth.can_change_mail()
    rows = [row for group in ready["screen"]["groups"] for row in group["rows"]]
    assert rows and all("ids" not in row for row in rows)
    assert "ids" in env.j.first_look["screen"]["groups"][0]["rows"][0]     # held on the server only


def test_the_ready_message_is_not_spoken_when_no_hud_is_open(env, monkeypatch):
    canned(monkeypatch, trash_rows())
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))
    assert env.j.announcements == []


def test_the_look_is_spoken_once_when_a_hud_is_open(env, monkeypatch):
    env.j.clients.add(FakeSocket())
    canned(monkeypatch, trash_rows() + usual_rows())
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))
    assert len(env.j.announcements) == 1
    text = env.j.announcements[0][1]
    assert text == ("I looked at your last 30 days of mail: 16 mails from 2 senders. Nothing has been changed. "
                    "My suggestions are on the screen.")


def test_a_failure_says_why_and_stays_pending(env, monkeypatch):
    kb_store.meta_set("first_look_pending", ADDRESS)
    from google_auth import GoogleError
    canned(monkeypatch, [], error=GoogleError("Friday could not read 9 of 10 mails, so the first look stopped."))
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))
    assert last(env, "first_look") == {"type": "first_look", "state": "failed",
                                       "message": "Friday could not read 9 of 10 mails, so the first look stopped."}
    assert kb_store.meta_get("first_look_pending") == ADDRESS
    assert env.j.first_look is None


def test_an_unknown_failure_gives_the_plain_text(env, monkeypatch):
    canned(monkeypatch, [], error=ValueError("sender text must not show"))
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))
    assert last(env, "first_look")["message"] == "I couldn't read your mail."


def test_a_stop_during_the_read_is_a_failure_that_stays_pending(env, monkeypatch):
    canned(monkeypatch, [], error=fl.Stopped())
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))
    assert last(env, "first_look")["state"] == "failed"
    assert env.j.first_look is None


def test_a_hud_that_connects_gets_the_held_look_again_not_spoken(env, monkeypatch):
    look = held_look(env, monkeypatch)
    message = env.j.first_look_message()
    assert message["type"] == "first_look" and message["state"] == "ready" and message["look"] == look
    assert all("ids" not in row for group in message["screen"]["groups"] for row in group["rows"])


# ---------------------------------------------------------------------------
# What the HUD may send
# ---------------------------------------------------------------------------
def test_a_run_request_from_the_hud_starts_a_look(env, monkeypatch):
    started = []
    monkeypatch.setattr(server.Friday, "start_first_look", lambda self: started.append(1))
    run(env, lambda: env.j.first_look_hud({"type": "first_look_run"}))
    assert started == [1]


def test_a_run_request_while_already_reading_preserves_existing_look_or_sends_reading(env, monkeypatch):
    reads = canned(monkeypatch, trash_rows())
    assert env.j.first_look_lock.acquire(blocking=False)
    try:
        run(env, lambda: env.j.first_look_hud({"type": "first_look_run"}))
        assert last(env, "first_look") == {"type": "first_look", "state": "reading"}
    finally:
        env.j.first_look_lock.release()
    assert reads == []

    look = held_look(env, monkeypatch)
    env.sent.clear()
    assert env.j.first_look_lock.acquire(blocking=False)
    try:
        run(env, lambda: env.j.first_look_hud({"type": "first_look_run"}))
        msg = last(env, "first_look")
        assert msg["state"] == "ready" and msg["look"] == look
        assert env.j.first_look is not None and env.j.first_look["id"] == look
    finally:
        env.j.first_look_lock.release()


def test_a_stale_look_id_gets_the_stale_text(env, monkeypatch):
    held_look(env, monkeypatch)
    for message in ({"type": "first_look_save", "look": "0" * 32, "ticked": []},
                    {"type": "first_look_dismiss", "look": "0" * 32},
                    {"type": "first_look_act", "look": "0" * 32, "kind": "trash", "ticked": []}):
        run(env, lambda message=message: env.j.first_look_hud(message))
        assert last(env, "google_result")["message"] == STALE
    assert env.j.first_look is not None


def test_save_keeps_ticked_rows_confirmed_and_unticked_start_rows_refused(env, monkeypatch):
    look = held_look(env, monkeypatch)
    kb_store.meta_set("first_look_pending", ADDRESS)
    ticked = ["usually_trash:news@example.com"]               # the start-ticked trash row is unticked: refused
    run(env, lambda: env.j.first_look_hud({"type": "first_look_save", "look": look, "ticked": ticked + ["junk", 7]}))
    assert last(env, "first_look") == {"type": "first_look", "state": "saved", "message": "Saved your choices."}
    assert kb_store.choices() == {("news@example.com", "trash"): "confirmed",
                                  ("deals@example.com", "trash"): "refused"}
    assert env.j.first_look is not None and env.j.first_look["id"] == look     # still usable for the buttons
    assert kb_store.meta_get("first_look_done") == ADDRESS
    assert kb_store.meta_get("first_look_pending") is None


def test_dismiss_closes_the_look_and_ends_it(env, monkeypatch):
    look = held_look(env, monkeypatch)
    kb_store.meta_set("first_look_pending", ADDRESS)
    run(env, lambda: env.j.first_look_hud({"type": "first_look_dismiss", "look": look}))
    assert last(env, "first_look") == {"type": "first_look", "state": "closed"}
    assert env.j.first_look is None
    assert kb_store.choices() == {}
    assert kb_store.meta_get("first_look_done") == ADDRESS


def test_a_button_with_nothing_ticked_changes_nothing(env, monkeypatch):
    look = held_look(env, monkeypatch)
    run(env, lambda: env.j.first_look_hud({"type": "first_look_act", "look": look, "kind": "trash", "ticked": []}))
    assert last(env, "google_result")["message"] == NOTHING
    assert sent(env, "first_look_confirm") == []


def test_an_unknown_button_kind_is_ignored(env, monkeypatch):
    look = held_look(env, monkeypatch)
    run(env, lambda: env.j.first_look_hud({"type": "first_look_act", "look": look, "kind": "delete",
                                           "ticked": ticked_keys(env)}))
    assert sent(env, "first_look_confirm") == []


def test_a_read_only_sign_in_refuses_the_buttons(env, monkeypatch):
    look = held_look(env, monkeypatch)
    monkeypatch.setattr(google_auth, "can_change_mail", lambda: False)
    run(env, lambda: env.j.first_look_hud({"type": "first_look_act", "look": look, "kind": "trash",
                                           "ticked": ticked_keys(env)}))
    assert last(env, "google_result")["message"] == google_auth.CHANGE_TEXT
    assert sent(env, "first_look_confirm") == []


def test_the_confirm_message_counts_per_sender_and_holds_the_batch(env, gmail, monkeypatch):
    in_inbox(gmail, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows() + usual_rows())
    before = len(gmail.google.calls)
    run(env, lambda: env.j.first_look_hud({"type": "first_look_act", "look": look, "kind": "trash",
                                           "ticked": ticked_keys(env)}))
    confirm = last(env, "first_look_confirm")
    assert confirm["kind"] == "trash" and confirm["total"] == 12
    assert confirm["senders"] == [{"sender": "Deals", "count": 12}]
    changes = [c for c in gmail.google.calls[before:] if c[0] != "GET" and c[1] != google_auth.TOKEN_URL]
    assert changes == []                                                       # reads only before Confirm
    assert env.j.first_look_confirm["token"] == confirm["token"]


def test_confirm_moves_the_mail_once_and_offers_undo(env, gmail, monkeypatch):
    posted = []

    def responder(method, url, headers, body=None, timeout=20):
        if method == "POST":
            posted.append(url)
            return json_reply({})
        return gmail._route(method, url, headers, body)
    gmail.google.routes.insert(0, (API + "/messages/", responder))
    in_inbox(gmail, trash_rows())
    look = held_look(env, monkeypatch, rows=trash_rows())
    run(env, lambda: env.j.first_look_hud({"type": "first_look_act", "look": look, "kind": "trash",
                                           "ticked": ticked_keys(env)}))
    token = last(env, "first_look_confirm")["token"]
    run(env, lambda: env.j.first_look_hud({"type": "first_look_confirm_yes", "token": token}))
    result = last(env, "google_result")
    assert result["message"] == "Moved 12 mails to Trash." and result["undo"] is True
    assert result["first_look"] is True
    assert len(posted) == 12 and all(url.endswith("/trash") for url in posted)
    run(env, lambda: env.j.first_look_hud({"type": "first_look_confirm_yes", "token": token}))
    assert last(env, "google_result")["message"] == STALE           # one use
    assert len(posted) == 12


def test_a_busy_mail_job_is_not_started_twice(env, monkeypatch):
    look = held_look(env, monkeypatch)
    assert env.j.mail_job_lock.acquire(blocking=False)
    try:
        run(env, lambda: env.j.first_look_hud({"type": "first_look_act", "look": look, "kind": "trash",
                                               "ticked": ticked_keys(env)}))
    finally:
        env.j.mail_job_lock.release()
    assert sent(env, "first_look_confirm") == []
    assert "I'm still working on the last mail action." in last(env, "google_result")["message"]


def test_a_look_run_in_a_thread_is_joined_inside_the_loop(env, monkeypatch):
    canned(monkeypatch, trash_rows())

    async def body():
        thread = env.j.start_first_look()
        assert isinstance(thread, threading.Thread)
        await asyncio.to_thread(thread.join, TIMEOUT)
        assert not thread.is_alive()
    run(env, body)
    assert [m["state"] for m in sent(env, "first_look")] == ["reading", "ready"]


# ---------------------------------------------------------------------------
# Review fixes: the spoken line is never stored; a Stop left over from the mail table does not stop a look
# ---------------------------------------------------------------------------
class FakeSocket:
    """A HUD connection that takes whatever is sent (the server's send() writes to each client)."""
    async def send_json(self, message):
        pass


def test_the_spoken_line_is_said_and_shown_but_stored_in_no_conversation(env, monkeypatch):
    stored, spoken = [], []
    monkeypatch.setattr(server.conversations, "append", lambda turn, *a, **k: stored.append(turn))
    env.j.speak_reply = lambda text: spoken.append(text)     # the fixture's instance no-op, replaced here
    monkeypatch.setattr(server.Friday, "is_idle", lambda self: True)
    env.j.clients.add(FakeSocket())
    canned(monkeypatch, trash_rows() + usual_rows())
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))

    real_sleep = asyncio.sleep

    async def stop_at_the_idle_wait(seconds):
        if seconds == 0.5:                      # the loop's wait when nothing is queued: end the test here
            raise asyncio.CancelledError
        await real_sleep(seconds)
    monkeypatch.setattr(asyncio, "sleep", stop_at_the_idle_wait)
    with pytest.raises(asyncio.CancelledError):
        run(env, lambda: env.j.announce_loop())
    assert any("mails from" in text for text in spoken)                       # said
    assert any("mails from" in m.get("text", "") for m in sent(env, "transcript"))   # shown
    assert not any("mails from" in str(turn) for turn in stored)              # stored nowhere
    assert sent(env, "toast") == []                                           # and no "Background task" toast


def test_a_stop_left_over_from_the_mail_table_does_not_fail_a_first_look(env, monkeypatch):
    seen = []
    rows, tags = trash_rows() + usual_rows(), {"Label_1": "Clients"}

    def read(should_stop=None):
        seen.append(should_stop())
        return {"rows": rows, "replied": set(), "tags": tags, "capped": False, "missed": 0}
    monkeypatch.setattr(fl, "read", read)
    env.j.mail_stop.set()                       # a HUD Stop from an earlier mail job, not yet cleared
    run(env, lambda: asyncio.to_thread(env.j._first_look_run))
    assert seen == [False]
    assert [m["state"] for m in sent(env, "first_look")] == ["reading", "ready"]
    assert env.j.mail_stop.is_set()             # the first look does not clear it either
