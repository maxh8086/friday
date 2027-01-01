"""What a secondary PC (a copy from OneDrive, read-only memory) must not do: no memory write, no yes or no question
about a write, no rule run, no summary rebuild. Reads still work, and a mail button still works (its undo too).
Made-up data only: example.com addresses, a fake Gmail, no model, no network."""

import logging
import time
from datetime import datetime

import pytest

import kb_calendar
import kb_commands
import kb_store
import kb_summaries
import mail
import mail_actions
import mail_first_look
import mail_habits
import mail_rules
import save_items
from google_fakes import connect, install, json_reply
from kb_commands import Memory, READ_ONLY_TEXT
import google_auth

START = datetime(2026, 12, 29, 10, 0).timestamp()
NOW = time.time() - 7200
RAVI = {"subject": {"name": "Ravi", "type": "Person", "other_names": []}, "link": "helps_with",
        "object": {"name": "SVM project", "type": "Project", "other_names": []}}
ID_A, ID_B = "18c0a1b2c3d4e5f6", "18c0a1b2c3d4e5f7"


class FakeAsk:
    """Stands in for the model: it answers one fact, and counts the calls."""

    def __init__(self):
        self.calls = 0

    def __call__(self, path, body=None, timeout=10):
        import json
        self.calls += 1
        return {"choices": [{"message": {"role": "assistant", "content": json.dumps(RAVI)}}], "usage": {}}


class Clock:
    def __call__(self):
        return START


@pytest.fixture(autouse=True)
def writable_again():
    """The read-only switch is a process-wide flag: every test starts and ends writable."""
    kb_store.set_read_only(False)
    yield
    kb_store.set_read_only(False)


@pytest.fixture
def secondary():
    """Turns the memory read-only (a secondary PC) for the rest of the test."""
    kb_store.set_read_only(True)
    yield
    kb_store.set_read_only(False)


def _memory():
    ask = FakeAsk()
    return Memory(ask, lambda: "test-model", now=Clock()), ask


def _saved_fact():
    """One fact written while the memory is still writable (the copy this PC received)."""
    return kb_store.remember(RAVI, "Ravi helps with the SVM project", now=START)


# ---------------------------------------------------------------------------
# Memory commands
# ---------------------------------------------------------------------------
def test_remember_is_refused_with_the_copy_sentence_and_no_model_call(secondary):
    memory, ask = _memory()
    assert memory.handle("remember that Ravi helps with the SVM project") == READ_ONLY_TEXT
    assert ask.calls == 0
    assert kb_store.search("SVM") == []


def test_forget_is_refused_and_asks_no_question():
    _saved_fact()
    kb_store.set_read_only(True)
    memory, _ = _memory()
    assert memory.handle("forget about Ravi") == READ_ONLY_TEXT
    assert len(kb_store.search("SVM")) == 1


def test_correct_is_refused_and_nothing_changes():
    memory, _ = _memory()
    memory.handle("remember that Ravi helps with the SVM project")
    kb_store.set_read_only(True)
    assert memory.handle("that's wrong, Priya is helping me with the SVM project") == READ_ONLY_TEXT
    assert kb_store.search("Priya") == []
    assert len(kb_store.search("Ravi")) == 1


def test_save_question_is_not_asked_on_a_copy(secondary):
    memory, ask = _memory()
    reply = memory.propose([save_items.Item("said", "Ravi likes tea", ())], False)
    assert reply == READ_ONLY_TEXT
    assert memory._save_pending is None
    assert ask.calls == 0


def test_suggestion_question_is_not_asked_on_a_copy():
    kb_store.suggest({"kind": "type", "name": "Vehicle", "description": "a car or bike"})
    kb_store.set_read_only(True)
    memory, _ = _memory()
    assert memory.handle("what did you want to ask me") == READ_ONLY_TEXT
    assert memory._suggest_pending is None
    # the question is still there, unanswered
    assert kb_store.next_suggestion()["name"] == "Vehicle"


def test_questions_still_answer_on_a_copy(secondary):
    kb_store.set_read_only(False)
    _saved_fact()
    kb_store.set_read_only(True)
    memory, _ = _memory()
    reply = memory.handle("what do you know about Ravi")
    assert reply is not None and "SVM" in reply


# ---------------------------------------------------------------------------
# Background work: nothing starts, nothing is stamped
# ---------------------------------------------------------------------------
def test_mail_habits_does_nothing_on_a_copy(secondary, monkeypatch):
    monkeypatch.setitem(mail_habits.BACKGROUND, "at", None)
    assert mail_habits.due(NOW) is False
    assert mail_habits.start_background(NOW) is False
    assert mail_habits.BACKGROUND["at"] is None
    assert mail_habits.sync(NOW) is None         # before any Google call (google_auth.request would fail the test)


def test_calendar_does_nothing_on_a_copy(secondary, monkeypatch):
    monkeypatch.setitem(kb_calendar.BACKGROUND, "at", None)
    assert kb_calendar.due(NOW) is False
    assert kb_calendar.start_background(NOW) is False
    assert kb_calendar.BACKGROUND["at"] is None
    assert kb_calendar.sync(NOW) is None


def test_mail_rules_due_is_false_on_a_copy(secondary):
    assert mail_rules.due(NOW) is False           # a run was never saved, so it would be due on a writable PC


def test_mail_rules_run_moves_nothing_on_a_copy(secondary, monkeypatch):
    rule = {"sender_id": 1, "address": "deals@example.com", "name": "Deals", "action": "archive",
            "categories": {"promotions"}, "category": "promotions", "since": NOW - 30 * 86400, "shown": NOW - 30 * 86400}
    monkeypatch.setattr(kb_store, "rules", lambda now: [rule])
    monkeypatch.setattr(mail, "replied_threads", lambda: set())
    monkeypatch.setattr(mail_rules, "candidates", lambda rule, replied: [{"id": ID_A, "thread": ID_A}])
    monkeypatch.setattr(mail_rules, "check_restored", lambda now: 0)

    def no_move(*args, **kwargs):
        raise AssertionError("a copy moves no mail")

    def no_record(*args, **kwargs):
        raise AssertionError("a copy records no move")

    monkeypatch.setattr(mail_actions, "apply", no_move)
    monkeypatch.setattr(kb_store, "add_moved", no_record)
    result = mail_rules.run(NOW, move=True)
    assert result["moved"] == 0 and result["failed"] == 0
    assert result["preview"][0]["mails"] == [{"id": ID_A, "thread": ID_A}]
    assert kb_store.meta_get(mail_rules.RUN_KEY) is None     # the run is not stamped


def test_first_look_does_not_start_on_a_copy():
    kb_store.meta_set("first_look_pending", "user@example.com")
    kb_store.set_read_only(True)
    assert mail_first_look.pending() is False


def test_first_look_answer_is_not_written_on_a_copy():
    kb_store.meta_set("first_look_pending", "user@example.com")
    kb_store.set_read_only(True)
    mail_first_look.answered()                    # must not raise
    assert kb_store.meta_get("first_look_pending") is not None
    assert kb_store.meta_get("first_look_done") is None


def test_summaries_are_not_rebuilt_on_a_copy(secondary):
    assert kb_summaries.due(NOW) is False
    kb_summaries.recompute(NOW)                   # nothing is written
    assert kb_store.meta_get("summaries_run_at") is None


def test_saved_rules_are_still_read_on_a_copy(secondary):
    kb_store.set_read_only(False)
    kb_store.save_choices([{"address": "deals@example.com", "name": "Deals", "action": "archive",
                            "status": "confirmed", "seen": 12, "matched": 12}])
    kb_store.set_read_only(True)
    rules = kb_store.rules(NOW)                   # the store adds a missing rule row: a copy keeps no row
    assert [(r["address"], r["action"]) for r in rules] == [("deals@example.com", "archive")]


# ---------------------------------------------------------------------------
# A mail button on a copy: Archive works, Undo works, nothing is logged as an error
# ---------------------------------------------------------------------------
@pytest.fixture
def gmail(monkeypatch, tmp_path):
    monkeypatch.setattr(mail_actions, "LOG_FILE", tmp_path / "google" / "google_actions.bin")
    monkeypatch.setattr(google_auth, "RETRY_WAITS", (0, 0, 0))
    fake = install(monkeypatch)
    connect()
    labels = {ID_A: {"INBOX", "UNREAD"}, ID_B: {"INBOX"}}

    def meta_or_post(method, url, headers, body):
        if method == "POST":
            mid = url.rpartition("/")[0].rpartition("/")[2]
            action = url.rpartition("/")[2]
            import json
            payload = json.loads(body) if body else {}
            if action == "trash":
                labels[mid] = (labels[mid] | {"TRASH"}) - {"INBOX"}
            else:
                labels[mid] = (labels[mid] | set(payload.get("addLabelIds", []))) - set(
                    payload.get("removeLabelIds", []))
            return json_reply({"id": mid})
        return json_reply({"id": ID_A})

    fake.route(mail.LIST_URL + "/", meta_or_post)
    return labels


def _box(labels, mid):
    return {"id": mid, "inbox": "INBOX" in labels[mid], "unread": "UNREAD" in labels[mid],
            "starred": False, "important": False, "thread": mid}


def test_archive_button_and_undo_work_on_a_copy(secondary, gmail, caplog):
    caplog.set_level(logging.ERROR)
    done, failed = mail_actions.apply("archive", [_box(gmail, ID_B)], "b1")
    assert done == [ID_B] and failed == []
    assert gmail[ID_B] == set()
    count, failed = mail_actions.undo("last")
    assert count == 1 and failed == 0
    assert gmail[ID_B] == {"INBOX"}
    assert [r for r in caplog.records if r.levelno >= logging.ERROR] == []
