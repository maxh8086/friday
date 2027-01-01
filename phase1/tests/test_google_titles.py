"""
Titles that came from Google (reminders and tasks) are spoken in normal replies, so those turns are stored as local_only:
they stay in the screen and the local model's history, and brain.catch_up leaves them out of what Claude and ChatGPT are
sent. Nothing reaches Google; the state files are temporary (conftest.py).
"""

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain            # noqa: E402
import calendar_state   # noqa: E402
import calendar_sync    # noqa: E402
import conversations    # noqa: E402
import google_titles    # noqa: E402
import local_chat       # noqa: E402
import memory           # noqa: E402
import router           # noqa: E402
import tasks            # noqa: E402

NOW = 1798462800.0      # a fixed moment, well inside the reminder window


def google_task(title):
    tasks.save({"items": [], "foreign": [title]})


def google_reminder(title):
    calendar_state.add_foreign([title])


def stored(conv_id=None):
    conv = conversations.current() if conv_id is None else conversations._load(conversations._path(conv_id))
    return conv["turns"]


def turns_text(turns):
    return [turn["text"] for turn in turns]


# ---------------------------------------------------------------------------
# The helper
# ---------------------------------------------------------------------------
def test_a_google_task_title_is_matched_whole_words_and_ignoring_case():
    google_task("Dentist from the phone")
    assert google_titles.mentions("what's on my list: dentist FROM THE PHONE, and more")
    assert not google_titles.mentions("Dentistry from the phone is not it")


def test_a_google_reminder_title_is_matched_too():
    google_reminder("Call mum")
    assert google_titles.mentions("Reminder: call mum at nine")
    assert not google_titles.mentions("Call the bank")


def test_the_empty_summary_fallback_is_never_matched():
    google_reminder("reminder")
    google_task("reminder")
    assert not google_titles.mentions("Reminder set for nine.")


def test_the_helper_never_raises_and_counts_a_failure_as_local(monkeypatch):
    def broken():
        raise RuntimeError("cannot read")

    monkeypatch.setattr(tasks, "foreign_texts", broken)
    assert google_titles.mentions("anything at all") is True


def test_empty_text_mentions_nothing():
    google_task("Dentist")
    assert google_titles.mentions("") is False
    assert google_titles.mentions(None) is False


# ---------------------------------------------------------------------------
# What is recorded from Google
# ---------------------------------------------------------------------------
def test_a_reminder_pulled_from_google_is_recorded_as_foreign():
    calendar_sync._apply({"ev1": (int(NOW) + 60, "Call mum", "")}, NOW)
    assert "Call mum" in calendar_state.load()["foreign"]


def test_a_reminder_renamed_on_google_records_the_new_title():
    calendar_sync._apply({"ev1": (int(NOW) + 60, "Call mum", "")}, NOW)
    calendar_sync._apply({"ev1": (int(NOW) + 60, "Call dad", "")}, NOW)
    assert "Call dad" in calendar_state.load()["foreign"]


def test_the_foreign_list_survives_a_calendar_being_forgotten():
    google_reminder("Call mum")
    calendar_sync._forget_calendar()
    assert "Call mum" in calendar_state.load()["foreign"]


def test_the_foreign_titles_survive_a_save_and_reload():
    google_reminder("Call mum")
    state = calendar_state.load()
    calendar_state.save(state)
    assert calendar_state.load()["foreign"] == ["Call mum"]


# ---------------------------------------------------------------------------
# Stored turns
# ---------------------------------------------------------------------------
def test_a_list_reply_with_a_google_task_is_left_out_of_catch_up_but_kept_everywhere_else():
    google_task("Dentist from the phone")
    conversations.exchange("what's on my list", "You have Dentist from the phone on your list.", "instant")
    turns = stored()
    assert brain.catch_up(turns, 0) == ""
    assert turns_text(conversations.visible(turns, False)) == turns_text(turns)       # shown while locked
    assert turns_text(local_chat._history_turns({"turns": turns}, unlocked=False)) == turns_text(turns)


def test_a_pulled_reminders_list_reply_and_announcement_are_left_out_of_catch_up():
    google_reminder("Call mum")
    conversations.exchange("what's next on my reminders", "You have Call mum at nine.", "instant")
    conversations.append({"role": "assistant", "text": "Reminder: Call mum.", "engine": "instant", "model": ""})
    turns = stored()
    assert all(turn["local_only"] is True for turn in turns)
    assert brain.catch_up(turns, 0) == ""
    assert len(local_chat._history_turns({"turns": turns}, unlocked=False)) == 3


def test_a_task_typed_on_this_pc_still_reaches_catch_up():
    router.route("add a task buy milk")
    conversations.exchange("add a task buy milk", "Added to your list: Buy milk.", "instant")
    turns = stored()
    assert not any(turn.get("local_only") for turn in turns)
    assert "Buy milk" in brain.catch_up(turns, 0)


def test_a_user_turn_and_its_reply_are_both_marked_when_either_matches():
    google_task("Dentist from the phone")
    conversations.exchange("what's next", "Dentist from the phone is next.", "instant")
    conversations.exchange("thanks", "Welcome.", "instant")
    turns = stored()
    assert [turn.get("local_only") for turn in turns] == [True, True, None, None]


def test_a_claude_style_pair_stored_in_two_calls_is_marked_together():
    google_task("Dentist from the phone")
    conversations.append({"role": "user", "text": "what's next", "engine": "claude", "model": "haiku"})
    conversations.append({"role": "assistant", "text": "Dentist from the phone.", "engine": "claude", "model": "haiku"})
    turns = stored()
    assert turns[0].get("local_only") is True
    assert turns[1].get("local_only") is True
    assert brain.catch_up(turns, 0) == ""


def test_the_flag_survives_a_save_and_reload():
    google_task("Dentist from the phone")
    conv = conversations.exchange("what's next", "Dentist from the phone.", "instant")
    reloaded = conversations._load(conversations._path(conv["id"]))
    assert reloaded["turns"][0]["local_only"] is True
    assert reloaded["turns"][1]["local_only"] is True


def test_an_imported_turn_naming_a_google_title_is_local_only():
    google_reminder("Call mum")
    imported = conversations._turns_from([{"role": "user", "text": "call mum later"}], "claude")
    assert imported[0]["local_only"] is True
