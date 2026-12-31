"""Medicines in the HUD (server.py): the turn branch, the Yes and No question, the records unlock, the reminder order,
the announce loop (asks, news, missed news, the 15-second pace), the barge-in rule, and the terminal line in talk.py.
Nothing here reaches a model, the request log, the daily note, the conversation store or the turn log; every
test that handles a medicine sentence checks that. The clock is fixed by `clock` (time.time is replaced).

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_medicines_server.py
"""

import asyncio
import logging
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server          # noqa: E402
import medicines       # noqa: E402
import presence        # noqa: E402
import private_items   # noqa: E402
import reminders       # noqa: E402
import talk            # noqa: E402
import turnlog         # noqa: E402
import usage_log       # noqa: E402
import intent          # noqa: E402
import llama           # noqa: E402
from medicines import Change   # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, friday_lines, every_file_text   # noqa: F401,E402

MORNING = datetime(2026, 12, 31, 8, 0).timestamp()
NINE = datetime(2026, 12, 31, 9, 0).timestamp()
PAPA = "add medicine BP ki goli for Papa at 9 am"
ADVICE = medicines.ADVICE
ALARM = medicines.ALARM
UNREADABLE = "I couldn't read the medicines file."


@pytest.fixture
def clock(monkeypatch):
    """time.time() returns box["now"]: every medicine call in the test uses this clock."""
    box = {"now": MORNING}
    monkeypatch.setattr(time, "time", lambda: box["now"])
    return box


@pytest.fixture
def here(monkeypatch):
    """Someone is at the computer: input 0 seconds ago. Tests that need nobody here set idle to 10000."""
    box = {"idle": 0.0}
    monkeypatch.setattr(presence, "idle_seconds", lambda: box["idle"])
    return box


@pytest.fixture
def folders(env, tmp_path, monkeypatch):
    monkeypatch.setattr(turnlog, "DIR", tmp_path / "turns")
    monkeypatch.setattr(usage_log, "DIR", tmp_path / "usage")
    assert str(server.LOG_FILE).startswith(str(tmp_path)), "the test log is not in the temporary folder"
    return tmp_path


@pytest.fixture
def no_model(monkeypatch):
    """A medicine sentence never reaches the picker, Local, Claude or the cloud engines."""
    def refuse(*args, **kwargs):
        raise AssertionError("a medicine sentence reached a model")
    monkeypatch.setattr(intent, "pick", refuse)
    monkeypatch.setattr(server.Friday, "_ask_local", refuse)
    monkeypatch.setattr(server.Friday, "_ask_claude", refuse)
    monkeypatch.setattr(llama, "stream_chat", refuse, raising=False)
    monkeypatch.setattr(server.brain.Brain, "ask", refuse, raising=False)
    monkeypatch.setattr(server.brain.Brain, "ask_once", refuse, raising=False)


@pytest.fixture
def spoken(env):
    said = []
    env.j.speak_reply = said.append
    return said


@pytest.fixture
def gate(monkeypatch):
    """Private items: locked, and Hello answers the test's result (set box["result"])."""
    box = {"unlocked": False, "result": "verified", "calls": 0}
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: box["unlocked"])

    def unlock(prompt):
        box["calls"] += 1
        if box["result"] == "verified":
            box["unlocked"] = True
        return box["result"]
    monkeypatch.setattr(private_items.GATE, "unlock", unlock)
    return box


def stored_text(folders):
    """Every file under the temporary folder except the encrypted medicines store."""
    return [(path, text) for path, text in every_file_text(folders, "medicines")]


def assert_no_medicine_text(folders, caplog, *words):
    for path, text in stored_text(folders):
        for word in words:
            assert word not in text, (path, word)
    for word in words:
        assert word not in caplog.text, word


SAY_Q = "When I remind you, should I say the name, the reason, or something else? Say skip for the time of day, like 'dopahar wali dawai'."
DIALOG_ANSWERS = {"What is it for? Say skip to leave it out.": "skip",
                  "Shall I follow up after each reminder, or only if you miss it?": "each",
                  "When I remind you, should I say the name, the reason, or something else? Say skip for the time of day, like 'dopahar wali dawai'.": "skip"}


def add_asked(env, text):
    """An add: the dialog's questions are answered "skip" (reason) and "each" (follow-up); the read-back is then up."""
    ask(env, text)
    while friday_lines(env)[-1] in DIALOG_ANSWERS:
        ask(env, DIALOG_ANSWERS[friday_lines(env)[-1]])


def set_up_papa(env):
    """Papa's BP tablet at 9 am, added at 8 am (the owner's clock is MORNING)."""
    reply = medicines.handle(PAPA, MORNING)
    while reply.wait is not None:
        reply = medicines.answer(reply.wait, {"reason": "skip", "say": "skip"}.get(reply.wait.step, "each"),
                                 MORNING)
    return medicines.confirm(reply.confirm, MORNING)


# ---------------------------------------------------------------------------
# The turn: add, stop, records, advice, and the private rule
# ---------------------------------------------------------------------------
def test_add_asks_first_and_stores_nothing(env, clock, folders, no_model):
    ask(env, PAPA)
    assert friday_lines(env)[-1] == "What is it for? Say skip to leave it out."
    assert medicines.load()["medicines"] == []
    ask(env, "skip")
    assert friday_lines(env)[-1] == FOLLOW_Q
    ask(env, "each")
    assert friday_lines(env)[-1] == SAY_Q
    ask(env, "skip")
    line = friday_lines(env)[-1]
    assert line == "Add BP ki goli for Papa at 9 am, follow up after each reminder, and say 'the time of day'? Yes or no. " + ALARM
    assert medicines.load()["medicines"] == []
    assert env.j.asks.current()["kind"] == "medicine"


def test_yes_stores_it_and_says_so(env, clock, folders, no_model):
    add_asked(env, PAPA)
    ask(env, "yes")
    assert [m["name"] for m in medicines.load()["medicines"]] == ["BP ki goli"]
    assert friday_lines(env)[-1].startswith("Added BP ki goli for Papa at 9 am.")


def test_the_button_path_yes_stores_it_too(env, clock, folders, no_model):
    # the HUD's Yes button sends handle("yes", label="Yes") (server.py web_answer)
    add_asked(env, PAPA)
    run(env, lambda: asyncio.wait_for(env.j.handle("yes", source="typed", label="Yes"), TIMEOUT))
    assert len(medicines.load()["medicines"]) == 1
    assert env.j.asks.current() is None


@pytest.mark.parametrize("reply", ["no", "nahi"])
def test_no_stores_nothing_and_says_not_added(env, clock, folders, no_model, reply):
    add_asked(env, PAPA)
    ask(env, reply)
    assert friday_lines(env)[-1] == "Not added."
    assert medicines.load()["medicines"] == []


def test_stop_no_says_not_changed(env, clock, folders, no_model):
    set_up_papa(env)
    ask(env, "stop medicine BP ki goli for Papa")
    assert friday_lines(env)[-1] == "Stop BP ki goli for Papa? Yes or no."
    ask(env, "no")
    assert friday_lines(env)[-1] == "Not changed."
    assert medicines.load()["medicines"][0]["active"] is True


def test_add_then_yes_is_private_and_logged_nowhere(env, clock, folders, caplog, no_model):
    caplog.set_level(logging.DEBUG)
    add_asked(env, PAPA)
    ask(env, "yes")
    assert_no_medicine_text(folders, caplog, "Papa", "BP ki goli", "dawai")


def test_records_by_name_need_windows_hello_and_are_private(env, clock, folders, caplog, gate, no_model):
    caplog.set_level(logging.DEBUG)
    set_up_papa(env)
    ask(env, "Papa ki dawai ka record")
    assert gate["calls"] == 1
    assert "BP ki goli" in friday_lines(env)[-1]
    assert_no_medicine_text(folders, caplog, "BP ki goli")


def test_everyones_records_need_hello_then_show(env, clock, folders, caplog, gate, no_model):
    set_up_papa(env)
    ask(env, "medicine records")
    assert gate["calls"] == 1
    assert "BP ki goli" in friday_lines(env)[-1]
    assert_no_medicine_text(folders, caplog, "BP ki goli")


def test_everyones_records_cancelled_shows_only_the_locked_line(env, clock, folders, gate, no_model):
    set_up_papa(env)
    gate["result"] = "cancelled"
    ask(env, "medicine records")
    assert friday_lines(env)[-1] == "Private items stay locked."
    assert "BP ki goli" not in friday_lines(env)[-1]


def test_everyones_records_skip_hello_when_already_unlocked(env, clock, gate, no_model):
    set_up_papa(env)
    gate["unlocked"] = True
    ask(env, "medicine records")
    assert gate["calls"] == 0 and "BP ki goli" in friday_lines(env)[-1]


def test_advice_question_gets_the_fixed_line_and_no_model(env, clock, folders, caplog, no_model):
    caplog.set_level(logging.DEBUG)
    ask(env, "should I take paracetamol?")
    assert friday_lines(env)[-1].startswith(ADVICE)
    assert_no_medicine_text(folders, caplog, "paracetamol")


def test_a_one_off_reminder_that_names_a_medicine_is_still_a_reminder(env, clock, no_model):
    ask(env, "remind me to take BP medicine in 20 minutes")
    assert env.j.asks.current()["kind"] == "reminder"


def test_an_open_question_wins_over_a_medicine_haan(env, clock, folders, no_model):
    set_up_papa(env)
    medicines.tick(NINE)
    clock["now"] = NINE
    medicines.asked([d["id"] for d in medicines.load()["doses"]], NINE)
    ask(env, "remind me to call the bank in 20 minutes")
    ask(env, "haan")
    assert [r["text"] for r in reminders._load()] == ["call the bank"]
    assert all(d["state"] == "open" for d in medicines.load()["doses"])


def test_a_store_error_is_the_reply_and_the_loop_carries_on(env, clock, folders, no_model):
    medicines.PATH.parent.mkdir(parents=True, exist_ok=True)
    medicines.PATH.write_bytes(b"not a medicines file")
    ask(env, "Papa ki dawai ka record")
    assert friday_lines(env)[-1] == medicines.unreadable("hinglish")   # the sentence is Hinglish: the reply is too
    assert medicines.PATH.read_bytes() == b"not a medicines file"   # never overwritten
    ask(env, "remind me to call the bank in 20 minutes")
    assert env.j.asks.current()["kind"] == "reminder"


def test_stays_here_is_true_for_medicine_sentences(env, clock, no_model):
    set_up_papa(env)
    for text in (PAPA, "should I take paracetamol?", "medicine records", "Papa ki dawai ka record",
                 "Papa ne dawai le li"):
        assert env.j._stays_here(text) is True, text
    assert env.j._stays_here("what is the weather in Pune") is False


# ---------------------------------------------------------------------------
# The announce loop: news, then asks; pace; presence; muted; errors; the follow-up window
# ---------------------------------------------------------------------------
def test_asks_when_idle_and_someone_is_here_then_marks_asked(env, clock, here, spoken):
    set_up_papa(env)
    clock["now"] = NINE
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env)[-1] == "Papa, subah wali dawai le li?"
    assert spoken[-1] == "Papa, subah wali dawai le li?"
    assert medicines.load()["last_ask"]["person"] == "papa"


def test_nobody_here_means_no_question_but_the_dose_is_made(env, clock, here, spoken):
    set_up_papa(env)
    here["idle"] = 10_000.0
    clock["now"] = NINE
    asyncio.run(env.j._medicine_step())
    assert spoken == [] and friday_lines(env) == []
    assert len(medicines.load()["doses"]) == 1


def test_a_request_in_the_last_five_minutes_counts_as_here(env, clock, here, spoken):
    set_up_papa(env)
    here["idle"] = 10_000.0
    clock["now"] = NINE
    env.j.last_request_at = NINE - 60
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env)[-1] == "Papa, subah wali dawai le li?"


def test_paused_or_busy_says_nothing(env, clock, here, spoken):
    set_up_papa(env)
    clock["now"] = NINE
    env.j.pause_hold = True
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env) == [] and spoken == []


def test_muted_shows_the_question_but_does_not_speak(env, clock, here, spoken):
    set_up_papa(env)
    clock["now"] = NINE
    env.j.muted = True
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env)[-1] == "Papa, subah wali dawai le li?" and spoken == []


def test_pace_is_fifteen_seconds(env, clock, here, spoken, monkeypatch):
    set_up_papa(env)
    calls = []
    real = medicines.tick
    monkeypatch.setattr(medicines, "tick", lambda now=None: (calls.append(now), real(now)))
    clock["now"] = NINE
    asyncio.run(env.j._medicine_step())
    clock["now"] = NINE + 5
    asyncio.run(env.j._medicine_step())
    assert len(calls) == 1
    clock["now"] = NINE + 16
    asyncio.run(env.j._medicine_step())
    assert len(calls) == 2


def test_missed_news_waits_for_the_time_question_to_be_answered(env, clock, here, spoken):
    set_up_papa(env)
    medicines.tick(NINE)
    clock["now"] = NINE + 3 * 3600 + 60
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env)[-1] == "Papa, subah wali dawai kitne baje li?"          # asked first; no news yet
    assert medicines.owner_news(clock["now"]) == []
    clock["now"] += 130                                                   # nobody answered within two minutes
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env)[-1] == "Papa did not confirm subah wali dawai at 9:00 am."   # said by the pass, then told


def test_a_store_error_is_said_once_and_does_not_stop_the_loop(env, clock, here, spoken):
    medicines.PATH.parent.mkdir(parents=True, exist_ok=True)
    medicines.PATH.write_bytes(b"broken")
    for step in range(3):
        clock["now"] = NINE + step * 20
        asyncio.run(env.j._medicine_step())
    assert friday_lines(env).count(UNREADABLE) == 1
    assert spoken.count(UNREADABLE) == 1


def test_the_question_opens_the_follow_up_window(env, clock, here, spoken, monkeypatch):
    set_up_papa(env)
    opened = []

    async def fake_follow_up():
        opened.append(True)
    monkeypatch.setattr(env.j, "_open_follow_up", fake_follow_up)
    monkeypatch.setattr(server.settings, "follow_up", lambda: True)
    clock["now"] = NINE

    async def main():
        await env.j._medicine_step()
        await asyncio.sleep(0)
    asyncio.run(main())
    assert opened == [True]


def test_haan_after_the_question_records_taken_without_a_wake_name(env, clock, here, spoken, folders, caplog,
                                                                   no_model):
    caplog.set_level(logging.DEBUG)
    set_up_papa(env)
    clock["now"] = NINE
    asyncio.run(env.j._medicine_step())
    clock["now"] = NINE + 30
    ask(env, "haan")
    assert friday_lines(env)[-1] == "Noted. Papa took the medicine at 9 am."
    assert medicines.load()["doses"][0]["state"] == "taken"
    assert_no_medicine_text(folders, caplog, "BP ki goli", "Papa")


def test_a_spoken_medicine_question_heard_back_records_nothing(env, clock, here, no_model, monkeypatch):
    """Friday hears her own "Subah wali dawai le li?" through the barge-in path: nothing is recorded, no model is called."""
    set_up_papa(env)
    clock["now"] = NINE
    asyncio.run(env.j._medicine_step())
    seen = []
    real = medicines.handle

    def spy(text, now, spoken_over=False):
        seen.append(spoken_over)
        return real(text, now, spoken_over=spoken_over)
    monkeypatch.setattr(medicines, "handle", spy)
    for echo in ("Papa, subah wali dawai le li?", "Papa le li", "haan"):
        assert env.j._medicine_barge(echo) is True
    assert seen == [True, True, True]
    assert medicines.load()["doses"][0]["state"] == "open"


def test_a_barge_request_that_is_not_an_answer_is_not_taken_here(env, clock, here, no_model):
    assert env.j._medicine_barge("what time is it") is False


# ---------------------------------------------------------------------------
# The terminal (talk.py) and the medicine helpers
# ---------------------------------------------------------------------------
def test_terminal_answers_a_medicine_sentence_without_a_model(monkeypatch):
    monkeypatch.setattr(intent, "pick", lambda *a, **k: (_ for _ in ()).throw(AssertionError("model")))
    assert talk.medicine_reply("should I take paracetamol?") == "Medicines work in the HUD."
    assert talk.medicine_reply("Papa ki dawai, BP ki goli, subah 9 baje") == "Medicines work in the HUD."
    assert talk.medicine_reply("what is paracetamol made of") is None


def test_is_answer_is_true_only_for_answer_phrases():
    assert medicines.is_answer("Papa, subah wali dawai le li?") is True
    assert medicines.is_answer("haan") is True
    assert medicines.is_answer("what time is it") is False
    assert medicines.is_answer("remind me to take BP medicine at 9 am") is False


# ---------------------------------------------------------------------------
# Review fixes: questions wait for open questions; barge-in drops answers only over Friday's own medicine question
# ---------------------------------------------------------------------------
def test_no_medicine_question_while_a_yes_or_no_is_open(env, clock, here, spoken):
    set_up_papa(env)
    clock["now"] = NINE
    env.j.asks.open({"text": "Send this to Claude?", "kind": "send_claude", "query": "", "context": "", "pending": None})
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env) == [] and spoken == []
    assert medicines.load()["last_ask"] is None


def test_no_medicine_question_while_a_follow_up_is_due(env, clock, here, spoken):
    set_up_papa(env)
    clock["now"] = NINE
    env.j.follow_pending = True
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env) == [] and spoken == []
    assert medicines.load()["last_ask"] is None
    env.j.follow_pending = False
    clock["now"] = NINE + 16
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env)[-1] == "Papa, subah wali dawai le li?"


def test_news_also_waits_for_an_open_question(env, clock, here, spoken):
    set_up_papa(env)
    medicines.tick(NINE)
    clock["now"] = NINE + 3 * 3600 + 60
    env.j.asks.open({"text": "Which one?", "kind": "send_claude", "query": "", "context": "", "pending": None})
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env) == []
    assert medicines.next_ask(clock["now"]).kind == "when"


def test_barge_answer_is_dropped_over_the_medicine_question(env, clock, here, no_model):
    set_up_papa(env)
    clock["now"] = NINE
    asyncio.run(env.j._medicine_step())
    clock["now"] = NINE + 5
    assert env.j._medicine_barge("haan") is True
    assert medicines.load()["doses"][0]["state"] == "open"


def test_barge_answer_after_ten_seconds_is_not_dropped(env, clock, here, no_model):
    set_up_papa(env)
    clock["now"] = NINE
    asyncio.run(env.j._medicine_step())
    clock["now"] = NINE + 11
    assert env.j._medicine_barge("haan") is False


@pytest.mark.parametrize("word", ["nahi", "haan", "skip"])
def test_barge_answer_over_a_normal_reply_keeps_its_old_behaviour(env, clock, here, no_model, word):
    set_up_papa(env)
    assert env.j._medicine_barge(word) is False
    assert medicines.load()["doses"] == []


# ---------------------------------------------------------------------------
# Reason when adding (server): the question, skip, the wait of 60 s, a command drops it, a talk-over records nothing
# ---------------------------------------------------------------------------
def test_an_add_without_a_reason_asks_then_skip_reads_back_and_yes_stores(env, clock, folders, no_model):
    ask(env, "add medicine BP ki goli for Papa at 9 am")
    assert friday_lines(env)[-1] == "What is it for? Say skip to leave it out."
    assert medicines.load()["medicines"] == []
    ask(env, "skip")
    ask(env, "each")
    ask(env, "skip")
    assert friday_lines(env)[-1] == "Add BP ki goli for Papa at 9 am, follow up after each reminder, and say 'the time of day'? Yes or no. " + ALARM
    ask(env, "yes")
    assert medicines.load()["medicines"][0]["reason"] == ""


def test_the_reason_answer_is_private_and_logged_nowhere(env, clock, folders, caplog, no_model):
    caplog.set_level(logging.DEBUG)
    ask(env, "add medicine BP ki goli for Papa at 9 am")
    ask(env, "fever")
    ask(env, "each")
    ask(env, "skip")
    assert friday_lines(env)[-1].startswith("Add BP ki goli for Papa at 9 am for fever, follow up after each reminder, and say 'the time of day'? Yes or no.")
    assert_no_medicine_text(folders, caplog, "fever", "BP ki goli")


def test_the_reason_wait_lasts_sixty_seconds(env, clock, no_model):
    ask(env, "add medicine BP ki goli for Papa at 9 am")
    clock["now"] = MORNING + 61
    assert asyncio.run(env.j._medicine_turn("fever", False)) is None


def test_a_command_drops_the_reason_wait_and_is_handled_normally(env, clock, no_model):
    ask(env, "add medicine BP ki goli for Papa at 9 am")
    ask(env, "remind me to call the bank in 20 minutes")
    assert env.j.asks.current()["kind"] == "reminder"


def test_cancel_drops_the_reason_wait(env, clock, folders, no_model):
    ask(env, "add medicine BP ki goli for Papa at 9 am")
    ask(env, "cancel")
    assert friday_lines(env)[-1] == "Not added."
    assert medicines.load()["medicines"] == []


def test_a_talk_over_of_the_reason_question_records_nothing(env, clock, here, no_model):
    ask(env, "add medicine BP ki goli for Papa at 9 am")
    assert env.j._medicine_barge("what is it for say skip to leave it out") is True
    assert env.j._medicine_barge("fever") is False


# ---------------------------------------------------------------------------
# The registration dialog and the follow-up modes in the HUD
# ---------------------------------------------------------------------------
FOLLOW_Q = "Shall I follow up after each reminder, or only if you miss it?"


def test_a_reminder_with_a_medicine_and_a_clock_time_is_a_registration_in_the_hud(env, clock, folders, caplog,
                                                                                  no_model):
    caplog.set_level(logging.DEBUG)
    ask(env, "remind me to take BP medicine at 9 am")
    assert friday_lines(env)[-1] == "What is it for? Say skip to leave it out."
    ask(env, "fever")
    ask(env, "only if I miss it")
    ask(env, "skip")
    assert friday_lines(env)[-1].startswith("Add BP for you at 9 am for fever, follow up only if you miss it, and say 'the time of day'? Yes or no.")
    assert env.j.asks.current()["kind"] == "medicine"
    ask(env, "yes")
    stored = medicines.load()["medicines"][0]
    assert (stored["name"], stored["follow"]) == ("BP", "missed")
    assert_no_medicine_text(folders, caplog, "fever", "BP")


def test_the_time_question_is_spoken_at_three_hours_and_a_time_answer_records_the_dose(env, clock, here, spoken,
                                                                                       folders, caplog, no_model):
    caplog.set_level(logging.DEBUG)
    set_up_papa(env)
    clock["now"] = NINE + 3 * 3600 + 60
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env)[-1] == "Papa, subah wali dawai kitne baje li?"
    assert env.j._medicine_barge("Papa, dawai kitne baje li") is True          # her own question heard back
    clock["now"] = NINE + 3 * 3600 + 90
    ask(env, "9:30")
    assert friday_lines(env)[-1] == "Noted. Papa took the medicine at 9:30 am."
    assert_no_medicine_text(folders, caplog, "BP ki goli")


def test_a_missed_mode_medicine_is_reminded_then_asked_once_at_two_hours(env, clock, here, spoken):
    medicines.confirm(Change(kind="add", person="Papa", medicine="BP ki goli", times=("09:00",), reason="BP",
                             follow="missed", labels=("9 am",)), MORNING)
    clock["now"] = NINE
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env)[-1] == "Papa, subah wali dawai ka time ho gaya."
    assert "BP ki goli" not in friday_lines(env)[-1]
    clock["now"] = NINE + 2 * 3600 + 60
    asyncio.run(env.j._medicine_step())
    assert friday_lines(env)[-1] == "Papa, subah wali dawai le li?"


def test_a_records_request_cancelled_at_windows_hello_shows_nothing(env, clock, folders, gate, no_model):
    set_up_papa(env)
    gate["result"] = "cancelled"
    ask(env, "Papa ki dawai ka record")
    assert gate["calls"] == 1
    assert "BP ki goli" not in friday_lines(env)[-1]


def test_the_say_choice_name_shows_in_the_hud_read_back(env, clock, folders, no_model):
    ask(env, "remind me to take BP medicine at 9 am")
    ask(env, "fever")
    ask(env, "each")
    assert friday_lines(env)[-1] == SAY_Q
    ask(env, "name")
    assert friday_lines(env)[-1].startswith(
        "Add BP for you at 9 am for fever, follow up after each reminder, and say 'BP'? Yes or no.")


def test_a_typed_label_answer_reaches_the_read_back_and_is_logged_nowhere(env, clock, folders, caplog, no_model):
    caplog.set_level(logging.DEBUG)
    ask(env, "add medicine Testol for Papa at 1 pm")
    ask(env, "skip")
    ask(env, "each")
    ask(env, "safed goli")
    assert friday_lines(env)[-1].startswith(
        "Add Testol for Papa at 1 pm, follow up after each reminder, and say 'safed goli'? Yes or no.")
    assert_no_medicine_text(folders, caplog, "safed goli", "Testol")
