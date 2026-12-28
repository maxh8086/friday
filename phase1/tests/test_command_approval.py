"""
Owner approval of shell commands that background tasks want to run (commandapproval.py and the Bash path of brain.py).
Checked with fakes only: no HUD, no SDK process, no network.

- A yes runs the command. A no, no answer in time, no HUD, or a HUD that disconnects denies it.
- The whole command is sent to the HUD, never cut.
- A second question waits in a queue until the first is answered.
- Only the Yes or No button, or a typed yes or no, answers. Other words, and a spoken yes, do nothing.
- In brain.py the background hook awaits the owner's answer; a settings allow rule cannot skip it, and the
  hook's own timeout is longer than the 120 s the owner has.
"""

import asyncio
import concurrent.futures
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain           # noqa: E402
import commandapproval # noqa: E402


class Recorder:
    """Stands in for the server: what the HUD is sent, what Friday says, and whether a HUD is connected."""

    def __init__(self, connected=True):
        self.connected = connected
        self.sent = []
        self.spoken = []

    def approvals(self, seconds=120.0):
        return commandapproval.CommandApprovals(connected=lambda: self.connected, send=self.sent.append,
                                                speak=self.spoken.append, seconds=seconds)


def questions(rec):
    return [m for m in rec.sent if m.get("type") == "command_question"]


def test_no_hud_means_denied_at_once():
    rec = Recorder(connected=False)
    future = rec.approvals().request("task 1", "ls")
    assert future.done() and future.result() is False
    assert questions(rec) == []


def test_the_yes_button_runs_the_command():
    rec = Recorder()
    approvals = rec.approvals()
    future = approvals.request("task 1", "python -c 'print(1)'")
    assert not future.done()
    assert approvals.answer(questions(rec)[0]["id"], True) is True
    assert future.result(timeout=1) is True


def test_the_no_button_denies():
    rec = Recorder()
    approvals = rec.approvals()
    future = approvals.request("task 1", "rm notes.txt")
    approvals.answer(questions(rec)[0]["id"], False)
    assert future.result(timeout=1) is False


def test_no_answer_in_time_denies_and_closes_the_question():
    rec = Recorder()
    future = rec.approvals(seconds=0.05).request("task 1", "ls")
    assert future.result(timeout=2) is False
    assert any(m.get("type") == "command_question_end" for m in rec.sent)


def test_a_hud_disconnect_denies_every_question():
    rec = Recorder()
    approvals = rec.approvals()
    first = approvals.request("task 1", "ls")
    second = approvals.request("task 2", "dir")
    approvals.deny_all()
    assert first.result(timeout=1) is False
    assert second.result(timeout=1) is False


def test_the_whole_command_and_the_task_name_are_shown():
    rec = Recorder()
    command = "echo " + "x" * 600 + " && echo end"
    rec.approvals().request("task 1", command)
    shown = questions(rec)[0]
    assert shown["command"] == command          # never cut
    assert shown["task"] == "task 1"


def test_friday_says_a_background_task_wants_a_command():
    rec = Recorder()
    rec.approvals().request("task 1", "ls")
    assert rec.spoken == ["A background task wants to run a command. Check the screen."]
    assert commandapproval.COMMAND_LINE == rec.spoken[0]


def test_a_second_question_waits_for_the_first():
    rec = Recorder()
    approvals = rec.approvals()
    first = approvals.request("task 1", "ls")
    second = approvals.request("task 2", "dir")
    assert len(questions(rec)) == 1
    approvals.answer(questions(rec)[0]["id"], True)
    assert first.result(timeout=1) is True
    assert len(questions(rec)) == 2 and not second.done()
    approvals.answer(questions(rec)[1]["id"], False)
    assert second.result(timeout=1) is False


def test_a_yes_covers_one_call_only():
    rec = Recorder()
    approvals = rec.approvals()
    first = approvals.request("task 1", "ls")
    approvals.answer(questions(rec)[0]["id"], True)
    assert first.result(timeout=1) is True
    again = approvals.request("task 1", "ls")          # the same command asked again is a new question
    assert not again.done() and len(questions(rec)) == 2


def test_a_typed_yes_answers_the_open_question():
    rec = Recorder()
    approvals = rec.approvals()
    future = approvals.request("task 1", "ls")
    assert approvals.typed_answer(" Yes ", questions(rec)[0]["id"]) is True
    assert future.result(timeout=1) is True


def test_other_words_do_not_answer_and_no_open_question_is_not_consumed():
    rec = Recorder()
    approvals = rec.approvals()
    assert approvals.typed_answer("yes", "cmd1") is False      # nothing open: the text goes on as a normal request
    future = approvals.request("task 1", "ls")
    cmd = questions(rec)[0]["id"]
    assert approvals.typed_answer("sure, go ahead", cmd) is False
    assert approvals.typed_answer("ok", cmd) is False
    assert not future.done()


def test_a_typed_yes_without_the_card_id_or_with_another_id_does_nothing():
    rec = Recorder()
    approvals = rec.approvals()
    future = approvals.request("task 1", "ls")
    assert approvals.typed_answer("yes", None) is False        # a client that was never shown the card
    assert approvals.typed_answer("yes", "cmd999") is False    # a card that is not the one on screen
    assert not future.done()
    approvals.answer(questions(rec)[0]["id"], False)
    assert future.result(timeout=1) is False


def test_a_cancelled_wait_closes_the_card_and_shows_the_next_one():
    rec = Recorder()
    approvals = rec.approvals()
    first = approvals.request("task 1", "ls")
    second = approvals.request("task 2", "dir")
    first.cancel()                                          # the hook timed out or was torn down
    assert any(m.get("type") == "command_question_end" and m.get("id") == "cmd1" for m in rec.sent)
    assert len(questions(rec)) == 2 and questions(rec)[1]["id"] == "cmd2"
    assert approvals.typed_answer("yes", "cmd1") is False   # a late Yes for the cancelled card does nothing
    approvals.answer("cmd2", True)
    assert second.result(timeout=1) is True


def test_a_cancelled_queued_wait_is_dropped_without_a_card():
    rec = Recorder()
    approvals = rec.approvals()
    approvals.request("task 1", "ls")
    queued = approvals.request("task 2", "dir")
    queued.cancel()
    approvals.answer("cmd1", False)
    assert len(questions(rec)) == 1                         # the cancelled one was never shown


def test_a_full_queue_denies_at_once():
    rec = Recorder()
    approvals = rec.approvals()
    for n in range(commandapproval.MAX_QUEUE + 1):
        approvals.request(f"task {n}", "ls")
    overflow = approvals.request("task extra", "ls")
    assert overflow.done() and overflow.result() is False


def test_the_open_question_is_resent_to_a_new_client():
    rec = Recorder()
    approvals = rec.approvals()
    assert approvals.current_message() is None
    approvals.request("task 1", "ls such as this")
    message = approvals.current_message()
    assert message["type"] == "command_question" and message["command"] == "ls such as this"
    assert message["id"] == questions(rec)[0]["id"]


def test_the_hook_wait_covers_the_whole_queue():
    assert brain.COMMAND_WAIT_SECONDS >= commandapproval.APPROVAL_SECONDS * (commandapproval.MAX_QUEUE + 1)
    assert brain.HOOK_TIMEOUT_SECONDS > brain.COMMAND_WAIT_SECONDS


def test_an_unknown_or_old_answer_changes_nothing():
    rec = Recorder()
    approvals = rec.approvals()
    first = approvals.request("task 1", "ls")
    approvals.answer(questions(rec)[0]["id"], True)
    assert first.result(timeout=1) is True
    second = approvals.request("task 2", "dir")
    assert approvals.answer(questions(rec)[0]["id"], True) is False     # the old question's id
    assert approvals.answer("cmd999", True) is False
    assert not second.done()


# ---- brain.py: the background hook waits for the owner --------------------------------------

def _background_hook(b, name="task 1"):
    options = b._options(None, model="haiku", background=True, task_name=name)
    return options.hooks["PreToolUse"][0]


def _bash(b, command, name="task 1"):
    matcher = _background_hook(b, name)
    out = asyncio.run(matcher.hooks[0]({"tool_name": "Bash", "tool_input": {"command": command}}, None, None))
    return out["hookSpecificOutput"]["permissionDecision"]


def _answered(value):
    future = concurrent.futures.Future()
    future.set_result(value)
    return future


def test_bash_without_an_approver_is_denied(tmp_path):
    b = brain.Brain(model="haiku", web_mode="off", session_file=tmp_path / "s.json")
    assert _bash(b, "ls") == "deny"


def test_bash_runs_when_the_owner_says_yes_and_the_approver_sees_the_task_and_full_command(tmp_path):
    seen = []

    def approver(name, command):
        seen.append((name, command))
        return _answered(True)

    b = brain.Brain(model="haiku", web_mode="off", session_file=tmp_path / "s.json", command_approver=approver)
    command = "dir " + "a" * 300
    assert _bash(b, command, name="task 7") == "allow"
    assert seen == [("task 7", command)]


def test_bash_is_denied_when_the_owner_says_no(tmp_path):
    b = brain.Brain(model="haiku", web_mode="off", session_file=tmp_path / "s.json",
                    command_approver=lambda name, command: _answered(False))
    assert _bash(b, "rm -rf x") == "deny"


def test_the_background_hook_timeout_outlasts_the_owners_120_seconds(tmp_path):
    b = brain.Brain(model="haiku", web_mode="off", session_file=tmp_path / "s.json")
    assert _background_hook(b).timeout is not None
    assert _background_hook(b).timeout > commandapproval.APPROVAL_SECONDS + 5
    chat = b._options(None, model="haiku").hooks["PreToolUse"][0]
    assert chat.timeout is None                       # chat turns keep the SDK default
