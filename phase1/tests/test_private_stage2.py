"""Stage 2 fixes: action lines, memory-command gating, the locked suffix, the Hello watch, the leak check and the
transcript order. No test runs the real Windows Hello check: the verifier and the PowerShell hook are fakes."""

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain          # noqa: E402
import conversations  # noqa: E402
import kb_commands    # noqa: E402
import kb_store       # noqa: E402
import local_chat     # noqa: E402
import private_items  # noqa: E402
import server         # noqa: E402
import winhello       # noqa: E402
from test_kb_commands import FakeAsk, parsed, RAVI    # noqa: E402

SAVED = time.time() - 3600


class FakeGate:
    """Stands in for the gate in kb_commands: open or closed, and the answer of the Hello check."""

    def __init__(self, open_, answer="verified"):
        self.open = open_
        self.answer = answer
        self.asked = 0

    def unlocked(self):
        return self.open

    def unlock(self, message):
        self.asked += 1
        if self.answer == "verified":
            self.open = True
        return self.answer


# --- winhello: the PowerShell call -------------------------------------------------------------
def test_powershell_is_started_with_a_command_not_an_encoded_one(monkeypatch):
    seen = {}

    def fake_run(args, **kwargs):
        seen["args"] = args
        seen["env"] = kwargs.get("env", {})
        return SimpleNamespace(stdout="Verified\n", returncode=0)
    monkeypatch.setattr(winhello.subprocess, "run", fake_run)
    message = 'Friday "private" items'
    output = winhello.run_powershell({"FRIDAY_HELLO_MESSAGE": message}, 60)
    assert output.strip() == "Verified"
    args = seen["args"]
    assert "-Command" in args
    assert "-EncodedCommand" not in args
    assert not any("Bypass" in str(a) for a in args)
    assert not any(message in str(a) for a in args)          # the message never goes on the command line
    script = args[args.index("-Command") + 1]
    assert "RequestVerificationAsync" in script and "\n" not in script


# --- private_items: action lines --------------------------------------------------------------
def test_one_mail_names_the_sender_and_the_change():
    assert private_items.action_text("moved to Trash", 1, "Meera <m@x.com>") == \
        "Mail from Meera <m@x.com>: moved to Trash."


def test_several_mails_name_no_one():
    assert private_items.action_text("archived", 3, "Meera") == "3 mails: archived."


def test_nothing_done_gives_no_line():
    assert private_items.action_text("archived", 0, "Meera") is None
    assert private_items.undo_text(0) is None


def test_sender_is_cleaned_and_cut_to_forty_characters():
    dirty = "Bob\n\tSmith\x07 " + "x" * 80
    text = private_items.action_text("marked read", 1, dirty)
    name = text[len("Mail from "):text.index(": marked read")]
    assert "\n" not in name and "\x07" not in name and "\t" not in name
    assert len(name) <= 40


def test_a_single_mail_without_a_sender_is_still_counted():
    assert private_items.action_text("skipped", 1, "") == "1 mail: skipped."


def test_tag_and_undo_wording():
    assert private_items.what_for("tag", "Bills") == "tagged Bills"
    assert private_items.what_for("trash") == "moved to Trash"
    assert private_items.undo_text(1) == "1 mail: undone."
    assert private_items.undo_text(4) == "4 mails: undone."


def test_locked_note_english_and_hindi():
    assert private_items.locked_note(False) == ' Some private items are locked. Say "unlock private items".'
    assert "प्राइवेट खोलो" in private_items.locked_note(True)


# --- conversations and history: the action mark ------------------------------------------------
def test_append_keeps_the_action_mark_and_the_private_mark():
    conversations.create()
    conversations.append({"role": "assistant", "engine": "instant", "private": True, "action": True,
                          "text": "3 mails: archived."})
    turn = conversations.current()["turns"][-1]
    assert turn["action"] is True and turn["private"] is True


def test_action_lines_never_reach_the_model_even_when_unlocked():
    conversations.create()
    conversations.append({"role": "user", "text": "archive them"})
    conversations.append({"role": "assistant", "engine": "instant", "private": True, "action": True,
                          "text": "3 mails: archived."})
    conversations.append({"role": "assistant", "engine": "local", "text": "Done."})
    conv = conversations.current()
    texts = [m["content"] for m in local_chat._messages(conv, unlocked=True)]
    assert "3 mails: archived." not in texts
    assert texts == ["archive them", "Done."]


# --- the locked suffix from the Local engine ---------------------------------------------------
def test_local_reply_gets_the_suffix_only_when_something_was_left_out():
    state = local_chat.Pending(text="x", model="m", messages=[], hinglish=False, hidden=True)
    local = local_chat.LocalChat.__new__(local_chat.LocalChat)
    turn = local._finish(state, "Here is the answer.")
    assert turn.reply.endswith('Say "unlock private items".')
    state2 = local_chat.Pending(text="x", model="m", messages=[], hinglish=False, hidden=False)
    assert local._finish(state2, "Here is the answer.").reply == "Here is the answer."


# --- memory commands: gating ------------------------------------------------------------------
def _memory(gate):
    return kb_commands.Memory(FakeAsk(RAVI), lambda: "test-model", now=lambda: SAVED + 10, gate=gate)


def _save_mail_fact():
    kb_store.remember(parsed("Sam", "note", "SVM project", o_type="Topic"),
                      "Sam sent the mail about the SVM project.", source_kind="mail", now=SAVED)
    kb_store.remember(RAVI, "Priya helps with the SVM project.", now=SAVED)


def test_locked_memory_answer_leaves_the_private_fact_out_and_says_so():
    _save_mail_fact()
    gate = FakeGate(open_=False, answer="cancelled")
    reply = _memory(gate).handle("what do you know about Sam")
    assert "Sam sent the mail" not in (reply or "")
    assert reply.endswith(private_items.locked_note(False))
    assert gate.asked == 1


def test_verified_memory_answer_shows_the_private_fact_in_full():
    _save_mail_fact()
    gate = FakeGate(open_=False, answer="verified")
    book = _memory(gate)
    reply = book.handle("what do you know about Sam")
    assert "Sam sent the mail" in reply
    assert book.last_private is True


def test_open_gate_shows_private_facts_without_asking_again():
    _save_mail_fact()
    gate = FakeGate(open_=True)
    book = _memory(gate)
    reply = book.handle("what do you know about Sam")
    assert "Sam sent the mail" in reply
    assert gate.asked == 0                              # open: no Hello check at all


def test_a_public_only_answer_is_not_private():
    kb_store.remember(RAVI, "Priya helps with the SVM project.", now=SAVED)
    book = _memory(FakeGate(open_=False))
    reply = book.handle("what do you know about Priya")
    assert "Priya helps" in reply
    assert book.last_private is False
    assert private_items.locked_note(False).strip() not in reply


def test_correct_of_a_locked_private_fact_changes_nothing():
    _save_mail_fact()
    gate = FakeGate(open_=True)                         # open while the fact is mentioned
    book = _memory(gate)
    book.handle("what do you know about Sam")           # the one fact about Sam is now the last mentioned
    fact = kb_store.search("Sam", limit=5)[0]
    before = kb_store.get(fact.id).note
    gate.open, gate.answer = False, "cancelled"         # the gate closes; the Hello check is cancelled
    reply = book.handle("that's wrong, Sam sent the invoice instead")
    assert kb_store.get(fact.id).note == before
    assert reply is not None and "sent the mail" not in reply


# --- the transcript order for a phrase in a turn -----------------------------------------------
def test_gate_change_during_a_turn_is_resent_before_the_reply_line(monkeypatch):
    sent = []
    friday = server.Friday.__new__(server.Friday)
    friday.busy = True
    friday.loop = None
    friday._private_pending = False

    async def send(message):
        sent.append(("send", message.get("type")))

    async def say_line(who, text, **_):
        sent.append(("say", who, text))
    friday.send = send
    friday.say_line = say_line
    friday._private_changed(True)                       # the gate opened during the turn
    assert friday._private_pending is True
    assert sent == []                                   # nothing sent from inside the turn

    asyncio.run(friday._resend_for_private("unlock private items"))
    assert sent == [("send", "conversation"), ("say", "you", "unlock private items")]
    assert friday._private_pending is False


# --- the Hello watch -------------------------------------------------------------------------
def test_start_watch_starts_one_daemon_thread_and_a_lock_closes_the_gate():
    locked = {"value": False}
    clock = {"now": 1000.0}
    gate = winhello.Gate(clock=lambda: clock["now"], verifier=lambda m: "verified",
                         locked_screen=lambda: locked["value"])
    gate.start_watch()
    gate.start_watch()                                  # a second call starts nothing new
    assert gate._watching is True
    gate.unlock("a")
    assert gate.unlocked() is True
    locked["value"] = True
    assert gate.watch_once() is True                    # what the 2-second loop does
    assert gate.unlocked() is False


# --- the leak: a Local reply made with private material is private -----------------------------
def test_prompt_privacy_for_each_source():
    # private facts in the prompt while open: the reply is private
    assert local_chat.prompt_privacy(True, True, False, False, False) == (True, False)
    # private facts left out while locked: the reply says so, and is public (it has none of them)
    assert local_chat.prompt_privacy(False, True, False, False, False) == (False, True)
    # private turns in the recall block while open
    assert local_chat.prompt_privacy(True, False, True, False, False) == (True, False)
    # private turns in the chat history while open
    assert local_chat.prompt_privacy(True, False, False, False, True) == (True, False)
    # recall block differs while locked: hidden, not used
    assert local_chat.prompt_privacy(False, False, False, True, False) == (False, True)
    # nothing private at all
    assert local_chat.prompt_privacy(True, False, False, False, False) == (False, False)
    assert local_chat.prompt_privacy(False, False, False, False, False) == (False, False)


def test_a_reply_made_with_private_material_is_stored_private_and_not_caught_up():
    conversations.create()
    conversations.append({"role": "user", "text": "what is the status of the SVM project?"})
    local = local_chat.LocalChat.__new__(local_chat.LocalChat)
    state = local_chat.Pending(text="what is the status of the SVM project?", model="m", messages=[],
                               conv_id=conversations.current()["id"], private=True)
    turn = local._finish(state, "Sam's mail says the SVM project is due Friday.")
    assert turn.private is True
    stored = conversations.current()["turns"][-1]
    assert stored["role"] == "assistant" and stored.get("private") is True
    assert "Sam's mail says" not in brain.catch_up(conversations.current()["turns"], 0)


# --- a voice phrase is a normal turn: spoken, the window logic runs, nothing stored ----------
from test_listening import env, run, silence, TIMEOUT, _until   # noqa: E402,F401
from test_followup import follow_on                             # noqa: E402,F401


def test_voice_unlock_phrase_is_a_normal_turn_and_is_not_stored(follow_on, monkeypatch):
    env = follow_on
    env.blocks = silence(10.0)
    j = env.j
    monkeypatch.setattr(private_items.GATE, "_verifier", lambda message: "cancelled")
    monkeypatch.setattr(private_items.GATE, "_until", 0.0)
    monkeypatch.setattr(private_items.GATE, "_last", False)
    monkeypatch.setattr(private_items.GATE, "on_change", None)
    conversations.create()
    before = len(conversations.current()["turns"])

    async def body():
        await asyncio.wait_for(j.handle("unlock private items", source="voice"), TIMEOUT)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)

    run(env, body)
    replies = [line["text"] for line in j.history if line.get("who") == "friday"]
    assert "Private items stay locked." in replies
    assert len(conversations.current()["turns"]) == before           # not stored


# --- action lines: written by the hooks, private, sender-naming only for one mail ---------------
def _bare():
    return server.Friday.__new__(server.Friday)


def test_one_mail_action_line_is_private_and_names_the_sender():
    conversations.create()
    _bare()._record_mail_change("archived", [{"sender": "Meera <m@x.com>"}], 1)
    turn = conversations.current()["turns"][-1]
    assert turn["text"] == "Mail from Meera <m@x.com>: archived."
    assert turn["action"] is True and turn["private"] is True and turn["role"] == "assistant"


def test_several_mails_action_line_names_no_one():
    conversations.create()
    _bare()._record_mail_change("moved to Trash", [{"sender": "A"}, {"sender": "B"}], 2)
    assert conversations.current()["turns"][-1]["text"] == "2 mails: moved to Trash."


def test_a_change_that_failed_for_every_mail_writes_no_line():
    conversations.create()
    _bare()._record_mail_change("archived", [{"sender": "A"}], 0)
    assert conversations.current()["turns"] == []


def test_a_work_computer_writes_no_action_line(monkeypatch):
    conversations.create()
    monkeypatch.setattr(server.settings, "is_personal", lambda: False)
    _bare()._record_mail_change("archived", [{"sender": "A"}], 1)
    assert conversations.current()["turns"] == []


def test_undo_line_counts_only():
    conversations.create()
    _bare()._store_private_action(private_items.undo_text(3))
    assert conversations.current()["turns"][-1]["text"] == "3 mails: undone."


# --- second review: four fixes -------------------------------------------------------------------
def test_resumed_private_local_reply_is_not_logged(follow_on, monkeypatch):
    """Fix 1: a yes that resumes a private Local search answer must not reach the daily note or request log."""
    env = follow_on
    env.blocks = silence(10.0)
    j = env.j
    logged = []
    monkeypatch.setattr(j, "log", lambda *args, **kwargs: logged.append(args), raising=False)
    pending = SimpleNamespace(private=True)

    async def fake_answer(asked, answer):
        return "Private search answer.", "Local", None
    monkeypatch.setattr(j, "_answer_ask", fake_answer)
    j.asks.open({"text": "x", "kind": "local", "query": "q", "context": "", "pending": pending})

    async def body():
        await asyncio.wait_for(j.handle("yes", source="typed"), TIMEOUT)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)
    run(env, body)
    assert logged == []


def test_public_resumed_local_reply_is_still_logged(follow_on, monkeypatch):
    env = follow_on
    env.blocks = silence(10.0)
    j = env.j
    logged = []
    monkeypatch.setattr(j, "log", lambda *args, **kwargs: logged.append(args), raising=False)

    async def fake_answer(asked, answer):
        return "Public search answer.", "Local", None
    monkeypatch.setattr(j, "_answer_ask", fake_answer)
    j.asks.open({"text": "x", "kind": "local", "query": "q", "context": "", "pending": SimpleNamespace(private=False)})

    async def body():
        await asyncio.wait_for(j.handle("yes", source="typed"), TIMEOUT)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)
    run(env, body)
    assert len(logged) == 1


def test_why_about_a_private_fact_is_locked_when_closed(monkeypatch):
    """Fix 2: "how do you know that" does not reveal a closed private fact."""
    _save_mail_fact()
    gate = FakeGate(open_=True)
    book = _memory(gate)
    book.handle("what do you know about Sam")          # the one private fact is now the last mentioned
    gate.open, gate.answer = False, "cancelled"
    reply = book.handle("how do you know that")
    assert "Sam sent the mail" not in reply
    assert "locked" in reply


def test_why_about_an_open_private_fact_sets_last_private(monkeypatch):
    _save_mail_fact()
    gate = FakeGate(open_=True)
    book = _memory(gate)
    book.handle("what do you know about Sam")
    book.last_private = False
    reply = book.handle("how do you know that")
    assert "Sam sent the mail" in reply
    assert book.last_private is True


def test_unlock_phrase_while_a_yes_or_no_is_open_is_not_sent_to_a_model(follow_on, monkeypatch):
    """Fix 3: the phrase is handled even when the open question takes the text (answer None)."""
    env = follow_on
    env.blocks = silence(10.0)
    j = env.j
    monkeypatch.setattr(private_items.GATE, "_verifier", lambda message: "cancelled")
    monkeypatch.setattr(private_items.GATE, "_until", 0.0)
    monkeypatch.setattr(private_items.GATE, "_last", False)
    monkeypatch.setattr(private_items.GATE, "on_change", None)
    called = []

    async def no_answer(asked, answer):
        called.append(answer)
        return "should not happen", None, None
    monkeypatch.setattr(j, "_answer_ask", no_answer)
    j.asks.open({"text": "x", "kind": "claude", "query": "q", "context": "", "pending": None})

    async def body():
        await asyncio.wait_for(j.handle("unlock private items", source="typed"), TIMEOUT)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)
    run(env, body)
    assert called == []
    assert "Private items stay locked." in [line["text"] for line in j.history if line.get("who") == "friday"]


def _flush_friday(busy):
    friday = server.Friday.__new__(server.Friday)
    friday.busy = busy
    friday._private_pending = False
    sent = []

    async def send(message):
        if message.get("type") != "private_state":      # the Memory panel's own message: not what these tests check
            sent.append(message.get("type"))

    async def say_line(who, text, **_):
        pass
    friday.send = send
    friday.say_line = say_line
    return friday, sent


def test_a_change_during_a_turn_is_flushed_once_when_the_turn_ends_without_a_reply_line():
    async def body():
        friday, sent = _flush_friday(busy=True)
        friday.loop = asyncio.get_running_loop()
        friday._private_changed(False)                 # relock during a turn; the turn ends with no reply line
        await asyncio.sleep(0.1)
        assert sent == []                              # still busy: waits
        friday.busy = False
        await asyncio.sleep(1.2)                       # the flush checks every 0.5 s
        assert sent == ["conversation"]
        await asyncio.sleep(1.2)
        assert sent == ["conversation"]                # no second resend
    asyncio.run(body())


def test_a_change_flushed_by_the_reply_line_is_not_resent_again():
    async def body():
        friday, sent = _flush_friday(busy=True)
        friday.loop = asyncio.get_running_loop()
        friday._private_changed(True)
        await friday._resend_for_private("unlock private items")   # the reply line path flushes it
        assert sent == ["conversation"]
        friday.busy = False
        await asyncio.sleep(1.2)
        assert sent == ["conversation"]                # the scheduled flush finds nothing pending
    asyncio.run(body())
