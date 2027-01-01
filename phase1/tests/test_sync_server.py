"""The server's memory sync messages (server.py, kb_sync.py): each button reaches kb_sync and answers the asking page
only; a mismatched passphrase is refused; the passphrase never reaches a log, a reply or the conversation store; a
failed check is logged by its type and the loop goes on; a copy is read-only before the mail loop starts, and the
copy's mail rules and first-look buttons change nothing. Made-up data only: the passphrase is invented, the OneDrive
folder is temporary, and Google and the model are not reached."""

import asyncio
import json
import logging
import time
from pathlib import Path

import pytest

import google_auth
import kb_commands
import kb_store
import kb_sync
import mail_rules
import server
import settings
from kb_sync import SyncError
from test_listening import env, run, TIMEOUT   # noqa: F401

PASSPHRASE = "Tiger-Lily-42x"          # made-up
SERVER_SOURCE = (Path(__file__).parent.parent / "server.py").read_text(encoding="utf-8")
ACME = "deals@example.com"
NOW = time.time() - 7200


def _xor(raw):
    return bytes(b ^ 0x5A for b in raw)


@pytest.fixture(autouse=True)
def fake_dpapi(monkeypatch):
    """The saved sync state is protected by Windows in the app; the tests use a reversible stand-in."""
    monkeypatch.setattr(google_auth, "protect", _xor)
    monkeypatch.setattr(google_auth, "unprotect", _xor)
    yield
    kb_store.set_read_only(False)


class FakeWS:
    """The asking page's socket: it records what is sent to it, and nothing else."""

    def __init__(self):
        self.sent = []

    async def send_json(self, message):
        self.sent.append(message)


class Recorder:
    """Replaces one kb_sync call: records its arguments and answers with a status, or raises the given error."""

    def __init__(self, answer=None, error=None):
        self.calls = []
        self.answer = answer or {"type": "sync", "on": True, "role": "primary", "name": "Desk", "message": "ok"}
        self.error = error

    def __call__(self, *args):
        self.calls.append(args)
        if self.error is not None:
            raise self.error
        return dict(self.answer)


# ---------------------------------------------------------------------------
# The buttons reach kb_sync, and the answer goes to the asking page
# ---------------------------------------------------------------------------
def test_each_button_calls_kb_sync_and_answers_that_page(env, monkeypatch):
    turn_on = Recorder()
    make_primary = Recorder()
    new_passphrase = Recorder()
    turn_off = Recorder(answer={})
    status = Recorder(answer={"type": "sync", "on": False})
    monkeypatch.setattr(kb_sync, "turn_on", turn_on)
    monkeypatch.setattr(kb_sync, "make_primary", make_primary)
    monkeypatch.setattr(kb_sync, "new_passphrase", new_passphrase)
    monkeypatch.setattr(kb_sync, "turn_off", turn_off)
    monkeypatch.setattr(kb_sync, "status", status)
    ws = FakeWS()
    run(env, lambda: env.j.sync_message(ws, "sync_on", {"passphrase": PASSPHRASE, "repeat": PASSPHRASE,
                                                        "name": "Desk"}))
    assert turn_on.calls == [(PASSPHRASE, "Desk")]
    run(env, lambda: env.j.sync_message(ws, "sync_primary", {"passphrase": PASSPHRASE}))
    assert make_primary.calls == [(PASSPHRASE,)]
    run(env, lambda: env.j.sync_message(ws, "sync_passphrase", {"passphrase": PASSPHRASE, "repeat": PASSPHRASE,
                                                                "name": "Desk"}))
    assert new_passphrase.calls == [(PASSPHRASE, "Desk")]    # a PC with sync off needs its name here
    run(env, lambda: env.j.sync_message(ws, "sync_off", {}))
    assert turn_off.calls == [()]
    run(env, lambda: env.j.sync_message(ws, "sync_status", {}))
    assert len(status.calls) == 2              # once after sync_off, once for sync_status
    assert [m["type"] for m in ws.sent] == ["sync"] * 5
    assert ws.sent[0]["role"] == "primary" and "error" not in ws.sent[0]
    assert env.sent == []                       # nothing is broadcast to the other pages


def test_a_refusal_comes_back_with_the_status_and_its_sentence(env, monkeypatch):
    monkeypatch.setattr(kb_sync, "turn_on", Recorder(error=SyncError(kb_sync.SHORT)))
    monkeypatch.setattr(kb_sync, "status", lambda: {"type": "sync", "on": False, "role": None})
    ws = FakeWS()
    run(env, lambda: env.j.sync_message(ws, "sync_on", {"passphrase": "short", "repeat": "short", "name": "Desk"}))
    assert ws.sent == [{"type": "sync", "on": False, "role": None, "error": kb_sync.SHORT}]


def test_mismatched_passphrases_are_refused_before_kb_sync(env, monkeypatch):
    turn_on = Recorder()
    monkeypatch.setattr(kb_sync, "turn_on", turn_on)
    monkeypatch.setattr(kb_sync, "status", lambda: {"type": "sync", "on": False, "role": None})
    ws = FakeWS()
    run(env, lambda: env.j.sync_message(ws, "sync_on", {"passphrase": PASSPHRASE, "repeat": PASSPHRASE + "!",
                                                        "name": "Desk"}))
    run(env, lambda: env.j.sync_message(ws, "sync_passphrase", {"passphrase": PASSPHRASE, "repeat": "other-one-1"}))
    assert turn_on.calls == []
    assert [m["error"] for m in ws.sent] == [server.SYNC_MISMATCH, server.SYNC_MISMATCH]


def test_an_unexpected_error_is_logged_by_type_and_answered_plainly(env, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(kb_sync, "turn_on", Recorder(error=RuntimeError("path C:\\secret " + PASSPHRASE)))
    monkeypatch.setattr(kb_sync, "status", lambda: {"type": "sync", "on": False, "role": None})
    ws = FakeWS()
    run(env, lambda: env.j.sync_message(ws, "sync_on", {"passphrase": PASSPHRASE, "repeat": PASSPHRASE, "name": "D"}))
    assert ws.sent[0]["error"] == kb_sync.MEMORY
    assert "Memory sync action failed (RuntimeError)" in caplog.text


# ---------------------------------------------------------------------------
# Review focus 5: the passphrase is in no log, reply, message or conversation
# ---------------------------------------------------------------------------
def test_passphrase_in_no_log_reply_or_store(env, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    stored = []
    monkeypatch.setattr(server.conversations, "append", lambda turn, *a, **k: stored.append(turn))
    monkeypatch.setattr(kb_sync, "turn_on", Recorder(error=SyncError(kb_sync.WRONG)))
    monkeypatch.setattr(kb_sync, "new_passphrase", Recorder(error=RuntimeError(PASSPHRASE)))
    monkeypatch.setattr(kb_sync, "status", lambda: {"type": "sync", "on": False, "role": None})
    ws = FakeWS()
    run(env, lambda: env.j.sync_message(ws, "sync_on", {"passphrase": PASSPHRASE, "repeat": PASSPHRASE, "name": "D"}))
    run(env, lambda: env.j.sync_message(ws, "sync_passphrase", {"passphrase": PASSPHRASE, "repeat": PASSPHRASE}))
    everything = caplog.text + json.dumps(ws.sent) + json.dumps(env.sent, default=str) + json.dumps(stored, default=str)
    assert PASSPHRASE not in everything
    assert stored == []


# ---------------------------------------------------------------------------
# The check loop: a notice is a toast; a failure is logged by type and the loop goes on
# ---------------------------------------------------------------------------
def test_a_check_notice_is_shown_as_a_toast(env, monkeypatch):
    monkeypatch.setattr(kb_sync, "tick", lambda now=None: "Another PC is now primary, so this PC has a copy of the memory.")
    real_sleep = asyncio.sleep

    async def stop_after_one_wait(seconds):
        if seconds == kb_sync.CHECK_SECONDS:
            raise asyncio.CancelledError
        await real_sleep(0)
    monkeypatch.setattr(asyncio, "sleep", stop_after_one_wait)
    with pytest.raises(asyncio.CancelledError):
        run(env, lambda: env.j.sync_loop())
    toasts = [m for m in env.sent if m.get("type") == "toast"]
    assert toasts == [{"type": "toast", "text": "Another PC is now primary, so this PC has a copy of the memory."}]


def test_a_failed_check_is_logged_by_type_and_the_loop_goes_on(env, monkeypatch, caplog):
    caplog.set_level(logging.WARNING)
    calls = []

    def tick(now=None):
        calls.append(now)
        raise RuntimeError("C:\\Users\\someone\\OneDrive " + PASSPHRASE)
    monkeypatch.setattr(kb_sync, "tick", tick)
    waits = []
    real_sleep = asyncio.sleep

    async def two_checks(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            raise asyncio.CancelledError
        await real_sleep(0)
    monkeypatch.setattr(asyncio, "sleep", two_checks)
    with pytest.raises(asyncio.CancelledError):
        run(env, lambda: env.j.sync_loop())
    assert len(calls) == 2                       # the second check ran after the first one failed
    assert waits == [kb_sync.CHECK_SECONDS, kb_sync.CHECK_SECONDS]
    assert "Memory sync check failed (RuntimeError)" in caplog.text
    assert PASSPHRASE not in caplog.text and "OneDrive" not in caplog.text


# ---------------------------------------------------------------------------
# A copy is read-only from the start, and the copy's buttons change nothing
# ---------------------------------------------------------------------------
def test_a_secondary_is_read_only_from_the_start(monkeypatch, tmp_path):
    kb_store.set_read_only(False)
    kb_sync._save({"device": "dev-b", "name": "Laptop", "passphrase": PASSPHRASE, "role": "secondary",
                   "generation": 1, "copy": "x", "digest": "d"})
    kb_sync.apply_at_start()
    assert kb_store.read_only() is True


def test_the_read_only_switch_is_set_before_the_mail_loop_starts():
    lifespan = SERVER_SOURCE[SERVER_SOURCE.index("async def lifespan(app):"):]
    assert lifespan.index("kb_sync.apply_at_start()") < lifespan.index("friday.mail_task = asyncio.create_task")


def test_a_copy_refuses_rule_answers_without_changing_a_rule(env, monkeypatch):
    kb_store.set_read_only(True)
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(google_auth, "status", lambda: "connected")
    monkeypatch.setattr(mail_rules, "asks", lambda: (_ for _ in ()).throw(AssertionError("no question is read")))
    run(env, lambda: env.j.mail_rules_send("mail_rules_answer", {"key": "1:trash:promotions", "yes": True}))
    panels = [m for m in env.sent if m.get("type") == "mail_rules"]
    assert panels and panels[-1]["message"] == kb_commands.READ_ONLY_TEXT


def test_a_copy_marks_no_rule_shown(env, monkeypatch):
    kb_store.set_read_only(True)
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(google_auth, "status", lambda: "connected")
    monkeypatch.setattr(mail_rules.mail, "replied_threads", lambda: set())
    monkeypatch.setattr(mail_rules, "candidates", lambda rule, replied: [])
    monkeypatch.setattr(kb_store, "rules", lambda now: [{"sender_id": 1, "address": ACME, "name": "Deals",
                                                       "action": "trash", "categories": {"promotions"},
                                                       "since": NOW, "shown": None}])
    monkeypatch.setattr(kb_store, "mark_rules_shown", lambda *a: (_ for _ in ()).throw(AssertionError("no mark")))
    run(env, lambda: env.j.mail_rules_send("mail_rules_open", {}))
    assert [m for m in env.sent if m.get("type") == "mail_rules"]


def test_a_copy_refuses_a_first_look_save_and_saves_nothing(env, monkeypatch):
    kb_store.set_read_only(True)
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    monkeypatch.setattr(kb_store, "save_choices", lambda items: (_ for _ in ()).throw(AssertionError("no save")))
    env.j.first_look = {"id": "look-1", "screen": {"groups": []}, "replied": set(), "tags": {}}
    run(env, lambda: env.j.first_look_hud({"type": "first_look_save", "look": "look-1", "ticked": []}))
    assert kb_commands.READ_ONLY_TEXT in json.dumps(env.sent)


def test_checked_times_are_not_kept_on_a_copy(caplog):
    caplog.set_level(logging.WARNING)
    kb_store.set_read_only(True)
    server.mark_checked("mail")
    server.forget_checked()
    assert kb_store.meta_get("checked_mail") is None
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []
