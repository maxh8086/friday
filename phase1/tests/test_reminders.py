"""
Reminders and timers (reminders.py, server.py, talk.py). Times are fixed: every parse takes an explicit "now",
so no test depends on the clock. The storage file is redirected by conftest.py to a temporary folder.
"""

import asyncio
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import reminders   # noqa: E402
import server      # noqa: E402
import router      # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402

NOON = datetime(2026, 12, 28, 12, 0).timestamp()          # a Monday at noon, local time
ELEVEN = datetime(2026, 12, 28, 11, 0).timestamp()
SIX_PM = datetime(2026, 12, 28, 18, 0).timestamp()
THREE_PM = datetime(2026, 12, 28, 15, 0).timestamp()


def at(ts):
    return datetime.fromtimestamp(ts)


def stored():
    return reminders._load()


def remember(text, now):
    """The reply to a request, with a new reminder confirmed (a yes): the reply of the stored reminder."""
    out = reminders.handle(text, now=now)
    if isinstance(out, reminders.Draft):
        return reminders.confirm(out, now=now)
    return out


def reply(text, now=NOON):
    out = remember(text, now)
    assert out is not None, f"not treated as a reminder request: {text!r}"
    return out


# ---------------------------------------------------------------------------
# Every form in the design table, with a fixed now
# ---------------------------------------------------------------------------
def test_after_a_while_forms_set_the_resolved_time():
    assert "12:20 pm today" in reply("remind me to call the bank in 20 minutes")
    reminders.remove([i["id"] for i in stored()])
    reply("in 2 hours remind me to stretch")
    assert at(stored()[0]["due"]).strftime("%H:%M") == "14:00"
    reminders.remove([i["id"] for i in stored()])
    reply("remind me to call the bank in an hour and a half")
    assert at(stored()[0]["due"]).strftime("%H:%M") == "13:30"
    reminders.remove([i["id"] for i in stored()])
    reply("remind me to stretch in half an hour")
    assert at(stored()[0]["due"]).strftime("%H:%M") == "12:30"


def test_at_a_time_forms():
    reply("remind me to join the call at 5 pm")
    assert at(stored()[0]["due"]).strftime("%H:%M") == "17:00"
    reminders.remove([i["id"] for i in stored()])
    reply("remind me to join the call at 17:30")
    assert at(stored()[0]["due"]).strftime("%H:%M") == "17:30"
    reminders.remove([i["id"] for i in stored()])
    reply("remind me to eat at noon", now=ELEVEN)
    assert at(stored()[0]["due"]).strftime("%H:%M %d") == "12:00 28"
    reminders.remove([i["id"] for i in stored()])
    reply("remind me to sleep at midnight", now=ELEVEN)
    assert at(stored()[0]["due"]).strftime("%H:%M %d") == "00:00 29"


def test_tomorrow_at_nine():
    reply("remind me to take the bus tomorrow at 9 am")
    assert at(stored()[0]["due"]).strftime("%H:%M %d") == "09:00 29"


def test_timer_forms_are_stored_as_a_timer():
    reply("set a timer for 10 minutes")
    assert stored()[0]["text"] == "timer"
    assert at(stored()[0]["due"]).strftime("%H:%M") == "12:10"
    reminders.remove([i["id"] for i in stored()])
    reply("set a 10 minute timer")
    assert at(stored()[0]["due"]).strftime("%H:%M") == "12:10"


def test_hindi_and_hinglish_after_a_while_forms():
    reply("10 मिनट बाद chai याद दिलाना")
    assert stored()[0]["text"] == "chai" and at(stored()[0]["due"]).strftime("%H:%M") == "12:10"
    reminders.remove([i["id"] for i in stored()])
    reply("आधे घंटे बाद X याद दिलाना")
    assert at(stored()[0]["due"]).strftime("%H:%M") == "12:30"
    reminders.remove([i["id"] for i in stored()])
    reply("10 minute baad chai yaad dilana")
    assert stored()[0]["text"] == "chai"
    reminders.remove([i["id"] for i in stored()])
    reply("1 ghante baad yaad dilana")
    assert at(stored()[0]["due"]).strftime("%H:%M") == "13:00"
    reminders.remove([i["id"] for i in stored()])
    reply("मुझे 10 मिनट बाद chai याद दिलाना")
    assert stored()[0]["text"] == "chai"
    reminders.remove([i["id"] for i in stored()])
    reply("दवा के लिए 10 मिनट बाद याद दिलाना")
    assert stored()[0]["text"] == "दवा"


def test_list_and_cancel_forms_are_recognised():
    assert reminders.handle("what are my reminders", now=NOON) == "You have no reminders or timers."
    assert reminders.handle("list my reminders", now=NOON) == "You have no reminders or timers."
    assert reminders.handle("cancel all reminders", now=NOON) is not None


# ---------------------------------------------------------------------------
# Rules 1-5
# ---------------------------------------------------------------------------
def test_reply_says_back_the_resolved_time():
    assert reply("remind me to call the bank at 5 pm") == "I'll remind you to call the bank at 5:00 pm today."


def test_time_without_am_or_pm_is_the_next_time_the_clock_shows_it():
    reply("remind me to call at 5", now=THREE_PM)
    assert at(stored()[0]["due"]).strftime("%H:%M %d") == "17:00 28"
    reminders.remove([i["id"] for i in stored()])
    reply("remind me to call at 5", now=SIX_PM)
    assert at(stored()[0]["due"]).strftime("%H:%M %d") == "05:00 29"


def test_refused_forms_store_nothing_and_give_the_forms():
    for text, now in [
        ("remind me to eat today at 9", NOON),          # a time in the past
        ("remind me to eat at 9 am", NOON),             # am/pm and already past
        ("remind me to file tomorrow", NOON),           # tomorrow with no time
        ("remind me to vote next Tuesday", NOON),
        ("remind me to eat after lunch", NOON),
        ("remind me to leave at half past five", NOON),
        ("remind me to call the bank", NOON),           # no time at all
        ("set a timer", NOON),
    ]:
        out = reminders.handle(text, now=now)
        assert out is not None and ("couldn't" in out or "passed" in out), (text, out)
        assert "remind me to" in out or "set a timer" in out, out
        assert stored() == [], text


def test_in_inside_the_task_text_is_not_a_time():
    reply("remind me to put it in the fridge in 10 minutes")
    item = stored()[0]
    assert item["text"] == "put it in the fridge"
    assert at(item["due"]).strftime("%H:%M") == "12:10"


def test_last_time_expression_wins():
    reply("remind me at 3 pm to call in 10 minutes")
    assert at(stored()[0]["due"]).strftime("%H:%M") == "12:10"


def test_cancel_one_match_several_and_none():
    reply("remind me to call the bank at 5 pm")
    reply("remind me to call mum at 6 pm")
    out = reminders.handle("cancel the reminder to call the bank", now=NOON)
    assert "Cancelled" in out and [i["text"] for i in stored()] == ["call mum"]
    reply("remind me to call the bank at 5 pm")
    out = reminders.handle("cancel the reminder to call", now=NOON)     # matches both: nothing cancelled
    assert "Several" in out and len(stored()) == 2
    out = reminders.handle("cancel the reminder to buy milk", now=NOON)
    assert "don't have" in out and len(stored()) == 2


def test_cancel_timer_and_cancel_all_includes_timers():
    reply("set a timer for 5 minutes")
    reply("remind me to call mum at 6 pm")
    reminders.handle("cancel the timer", now=NOON)
    assert [i["text"] for i in stored()] == ["call mum"]
    reminders.handle("cancel all reminders", now=NOON)
    assert stored() == []


# ---------------------------------------------------------------------------
# Requests that are not reminders stay out of the reminder path
# ---------------------------------------------------------------------------
def test_sentences_that_only_mention_reminding_are_left_alone():
    assert reminders.handle("that reminds me of a film", now=NOON) is None
    assert reminders.handle("the reminder app is slow", now=NOON) is None
    assert reminders.handle("add a task buy milk", now=NOON) is None
    assert router.route("add a task buy milk") is not None


def test_a_request_never_reaches_a_model(env, monkeypatch):
    j = env.j

    def no_model(*args, **kwargs):
        raise AssertionError("a model was called for a reminder request")

    monkeypatch.setattr(j, "_ask_claude", no_model)
    monkeypatch.setattr(j, "_ask_local", no_model)
    monkeypatch.setattr(j, "start_research", no_model)

    async def body():
        await asyncio.wait_for(j.handle("remind me to call the bank in 20 minutes", source="typed"), TIMEOUT)
        await asyncio.wait_for(j.handle("yes", source="typed"), TIMEOUT)

    run(env, body)
    assert any("I'll remind you" in line.get("text", "") for line in j.history if line.get("who") == "friday")
    assert len(stored()) == 1


# ---------------------------------------------------------------------------
# Storage, due times and late reminders
# ---------------------------------------------------------------------------
def test_save_and_reload_and_due_is_not_removed_by_reading():
    reply("remind me to call the bank in 1 minute", now=NOON - 60)     # due at noon: already due
    assert len(reminders.due(NOON)) == 1
    assert len(reminders.due(NOON)) == 1, "reading the due list must not remove it"
    reminders.remove([reminders.due(NOON)[0]["id"]])
    assert reminders.due(NOON) == [] and stored() == []


def test_damaged_file_is_set_aside_and_an_empty_list_is_used(tmp_path):
    reminders.PATH.parent.mkdir(parents=True, exist_ok=True)
    reminders.PATH.write_text("{not json", encoding="utf-8")
    assert reminders.due(NOON) == []
    assert list(reminders.PATH.parent.glob("reminders.damaged-*.json")), "the damaged file was not set aside"


def test_on_time_and_late_wording():
    reply("remind me to call the bank in 1 minute", now=NOON - 60)
    lines, spoken = reminders.announcement(reminders.due(NOON), NOON)
    assert lines == ["Reminder: call the bank"] and spoken == "Reminder: call the bank."
    reminders.remove([i["id"] for i in stored()])

    reply("remind me to call the bank in 1 minute", now=NOON - 3 * 3600)   # due 3 hours ago: late
    due = reminders.due(NOON)
    lines, spoken = reminders.announcement(due, NOON)
    assert spoken == "You missed a reminder at 9:01 am: call the bank."


def test_two_minutes_is_still_on_time_and_just_over_is_late():
    reply("remind me to stretch in 1 minute", now=NOON - 60 - 119)
    lines, _ = reminders.announcement(reminders.due(NOON), NOON)
    assert lines == ["Reminder: stretch"]
    reminders.remove([i["id"] for i in stored()])
    reply("remind me to stretch in 1 minute", now=NOON - 60 - 121)
    lines, spoken = reminders.announcement(reminders.due(NOON), NOON)
    assert spoken.startswith("You missed a reminder at 11:57 am")


# ---------------------------------------------------------------------------
# Friday.handle and the announcement loop
# ---------------------------------------------------------------------------
def test_due_reminder_waits_while_busy_then_is_spoken_once(env):
    j = env.j
    spoken = []
    j.speak_reply = lambda text: spoken.append(text)
    remember("remind me to call the bank in 1 minute", time.time() - 60)

    async def until(condition):
        while not condition():
            await asyncio.sleep(0.05)

    async def body():
        j.busy = True
        loop_task = asyncio.create_task(j.announce_loop())
        try:
            await asyncio.sleep(1.2)
            assert spoken == [], "a reminder was spoken while Friday was busy"
            assert len(reminders.due()) == 1
            j.busy = False
            await asyncio.wait_for(until(lambda: spoken), TIMEOUT)
            await asyncio.sleep(1.2)
        finally:
            loop_task.cancel()

    run(env, body)
    assert spoken == ["Reminder: call the bank."], "the reminder was not spoken exactly once"
    assert reminders.due() == []


def test_failed_speech_does_not_repeat_the_reminder(env):
    j = env.j
    calls = []

    def broken(text):
        calls.append(text)
        raise RuntimeError("no speaker")

    j.speak_reply = broken
    remember("remind me to call the bank in 1 minute", time.time() - 60)

    async def body():
        loop_task = asyncio.create_task(j.announce_loop())
        try:
            await asyncio.sleep(1.5)
        finally:
            loop_task.cancel()

    run(env, body)
    assert len(calls) == 1 and reminders.due() == []


def test_terminal_answers_a_reminder_request_without_a_model(monkeypatch):
    import talk
    assert reminders.is_request("remind me to call the bank in 20 minutes")
    assert talk.reminder_reply("remind me to call the bank in 20 minutes") == "Reminders work in the HUD."
    assert talk.reminder_reply("what time is it") is None


def test_usage_and_turn_logs_hold_no_reminder_text(env, tmp_path):
    j = env.j

    async def body():
        await asyncio.wait_for(j.handle("remind me to call the bank in 20 minutes", source="typed"), TIMEOUT)

    run(env, body)
    import usage_log
    import turnlog
    for folder in (usage_log.DIR, turnlog.DIR):
        for path in Path(folder).rglob("*"):
            if path.is_file():
                assert "call the bank" not in path.read_text(encoding="utf-8", errors="ignore"), path


# ---------------------------------------------------------------------------
# Phrasings found by probing: each of these reached a model, or was refused or taken wrongly
# ---------------------------------------------------------------------------
_NOW = datetime(2026, 12, 28, 15, 0).timestamp()


@pytest.mark.parametrize("text, expected", [
    ("set a timer for 10 minutes please", "Timer set. It goes off at 3:10 pm today."),
    ("set a timer for ten minutes for me", "Timer set. It goes off at 3:10 pm today."),
    ("start a timer for 10 minutes", "Timer set. It goes off at 3:10 pm today."),
    ("I want you to remind me to drink water in an hour", "I'll remind you to drink water at 4:00 pm today."),
    ("I need a reminder to pay rent at 6 pm", "I'll remind you to pay rent at 6:00 pm today."),
    ("remind me at 5 pm to say thank you", "I'll remind you to say thank you at 5:00 pm today."),
])
def test_polite_and_wordy_forms_are_set(text, expected):
    assert remember(text, _NOW) == expected


@pytest.mark.parametrize("text", [
    "show me my reminders", "tell me my reminders", "do I have any reminders", "any reminders?",
    "what reminders do I have",
])
def test_other_ways_to_ask_for_the_list(text):
    remember("remind me to stretch in 5 minutes", _NOW)
    assert reminders.handle(text, _NOW).startswith("You have 1: stretch")


@pytest.mark.parametrize("text", [
    "stop the timer", "delete the timer", "turn off the timer", "cancel the kitchen timer",
])
def test_other_ways_to_stop_a_timer(text):
    reminders.handle("set a timer for 5 minutes", _NOW)
    assert reminders.handle(text, _NOW) == "Cancelled the timer."


@pytest.mark.parametrize("text", [
    "delete the reminder to stretch", "cancel the stretch reminder", "remove all reminders",
])
def test_other_ways_to_cancel_a_reminder(text):
    remember("remind me to stretch in 5 minutes", _NOW)
    assert reminders.handle(text, _NOW).startswith("Cancelled")
    assert reminders.due(_NOW + 3600) == []


@pytest.mark.parametrize("text", [
    "set an alarm for 6 am", "wake me up at 6", "10 minute ka timer lagao", "10 मिनट का टाइमर लगाओ",
])
def test_alarm_and_other_timer_commands_are_refused_not_sent_to_a_model(text):
    assert reminders.handle(text, _NOW).startswith("I couldn't set that.")


@pytest.mark.parametrize("text", [
    "remind me what we talked about", "remind me how to reverse a list", "show me how to set a timer in python",
    "what's a good reminder app", "what are the best timers for cooking", "set up a timer decorator for this",
    "stop", "how do I cancel a reminder in outlook",
])
def test_questions_that_mention_reminders_stay_ordinary_chat(text):
    assert reminders.handle(text, _NOW) is None


def test_a_hindi_confirmation_and_a_nameless_reminder_read_naturally():
    assert remember("10 मिनट बाद मुझे chai याद दिलाना", _NOW) == "Reminder set for 3:10 pm today: chai."
    reminders._save([])
    assert remember("दस मिनट बाद याद दिला देना", _NOW) == "I'll remind you at 3:10 pm today."
    lines, spoken = reminders.announcement(reminders.due(_NOW + 601), _NOW + 601)
    assert lines == ["Reminder: the time you asked for."] and spoken == "This is your reminder."


def test_a_reminder_request_reaches_friday_through_handle_and_a_stop_command_still_stops(env, monkeypatch):
    for text in ("set a timer for 5 minutes", "stop the timer"):
        run(env, lambda text=text: asyncio.wait_for(env.j.handle(text), TIMEOUT))
    said = [row["text"] for row in env.j.history if row.get("who") == "friday"]
    assert said[-1] == "Cancelled the timer."


def test_the_wake_listener_lets_go_of_the_microphone_for_a_due_reminder(env, monkeypatch):
    """While idle with the wake word on, the listener holds the microphone (wake_recording), so Friday is not
    idle. It must step aside for a due reminder, or the reminder is never said."""
    j = env.j
    spoken = []
    j.speak_reply = lambda text: spoken.append(text)
    monkeypatch.setattr(server.wake, "ENABLED", True)

    async def wake_listener():                          # as wake_loop does: holds the microphone until told to yield
        while True:
            j.wake_recording = not j._wake_must_yield()
            await asyncio.sleep(0.05)

    async def body():
        listener = asyncio.create_task(wake_listener())
        loop_task = asyncio.create_task(j.announce_loop())
        try:
            await asyncio.sleep(0.8)
            assert j.wake_recording is True, "with nothing due the listener keeps the microphone"
            remember("remind me to call the bank in 1 minute", time.time() - 60)
            for _ in range(100):
                if spoken:
                    break
                await asyncio.sleep(0.05)
            await asyncio.sleep(0.8)
            assert spoken == ["Reminder: call the bank."]
            assert j.wake_recording is True, "the listener takes the microphone back afterwards"
        finally:
            listener.cancel()
            loop_task.cancel()

    run(env, body)
