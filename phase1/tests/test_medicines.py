"""Medicines, stage 1: the store, the commands and the answers. Time is always passed in; no test reads the clock."""

import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import medicines                                  # noqa: E402
from medicines import Change, StoreError           # noqa: E402

ALARM = "I can only remind while this computer is on. If it matters, set a phone alarm too."
ADVICE = ("I only remind and record medicines. For anything about the medicine or dose, "
          "ask your doctor or pharmacist.")
ELDER_NOTE = "Papa, your medicine records are kept here, and you can ask for your own."
PAPA_BP = "Papa ki dawai, BP ki goli, subah 9 baje"


def at(hour, minute=0, day=31):
    return datetime(2026, 12, day, hour, minute).timestamp()


def add_and_confirm(text, now):
    reply = medicines.handle(text, now)
    assert reply is not None and reply.confirm is not None
    return medicines.confirm(reply.confirm, now)


@pytest.mark.parametrize("text, person, medicine, times", [
    ("add medicine BP ki goli for Papa at 9 am", "Papa", "BP ki goli", ["09:00"]),
    ("Papa ki dawai, BP ki goli, subah 9 baje", "Papa", "BP ki goli", ["09:00"]),
    ("पापा की दवाई, बीपी की गोली, सुबह 9 बजे", "पापा", "बीपी की गोली", ["09:00"]),
    ("my medicine vitamin D at 9 pm and 9 am", "", "vitamin D", ["09:00", "21:00"]),
    ("meri dawai, vitamin D, raat 9 baje", "", "vitamin D", ["21:00"]),
])
def test_add_reads_back_person_medicine_and_times_and_stores_nothing_yet(text, person, medicine, times):
    reply = medicines.handle(text, at(8))
    assert reply.confirm == Change("add", person, medicine, tuple(times))
    assert ALARM in reply.text
    assert medicines.load()["medicines"] == []


def test_time_without_am_pm_or_day_part_is_refused_with_the_forms():
    reply = medicines.handle("add medicine BP ki goli for Papa at 9", at(8))
    assert reply.confirm is None
    assert "add medicine" in reply.text
    assert medicines.load()["medicines"] == []


def test_confirm_stores_and_the_elder_note_is_said_once_per_person():
    assert ELDER_NOTE in add_and_confirm(PAPA_BP, at(8))
    assert ELDER_NOTE not in add_and_confirm("Papa ki dawai, vitamin D, subah 9 baje", at(8))
    assert ELDER_NOTE not in add_and_confirm("my medicine iron at 9 am", at(8))
    assert len(medicines.load()["medicines"]) == 3


def test_stop_reads_back_and_stops_only_on_confirm():
    add_and_confirm(PAPA_BP, at(8))
    reply = medicines.handle("stop medicine BP ki goli for Papa", at(8))
    assert reply.confirm == Change("stop", "Papa", "BP ki goli", ())
    assert medicines.load()["medicines"][0]["active"] is True
    medicines.confirm(reply.confirm, at(8))
    assert medicines.load()["medicines"][0]["active"] is False


def test_stop_of_an_unknown_medicine_asks_nothing():
    reply = medicines.handle("stop medicine iron for Papa", at(8))
    assert reply.confirm is None


def test_list_and_records_by_name_need_no_hello():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(9))
    for text in ("Papa ki dawaiyan", "what medicines does Papa take", "Papa ki dawai ka record",
                 "did Papa take the medicine"):
        reply = medicines.handle(text, at(9, 5))
        assert reply.needs_unlock is False, text
        assert "BP ki goli" in reply.text, text


@pytest.mark.parametrize("text", ["medicine records", "list medicines"])
def test_everyones_records_need_hello(text):
    assert medicines.handle(text, at(8)).needs_unlock is True


def test_my_records_are_the_owners_only():
    add_and_confirm(PAPA_BP, at(8))
    add_and_confirm("my medicine vitamin D at 9 pm", at(8))
    medicines.tick(at(9))
    for text in ("meri dawai ka record", "did I take my medicine"):
        reply = medicines.handle(text, at(9, 5))
        assert reply.needs_unlock is False
        assert "vitamin D" in reply.text
        assert "BP ki goli" not in reply.text


def test_records_for_a_person_hold_no_one_elses_medicine():
    add_and_confirm(PAPA_BP, at(8))
    add_and_confirm("my medicine vitamin D at 9 pm", at(8))
    medicines.tick(at(9))
    papa = medicines.records("Papa", at(9, 5))
    assert "BP ki goli" in papa and "vitamin D" not in papa
    everyone = medicines.records(None, at(9, 5))
    assert "BP ki goli" in everyone and "vitamin D" in everyone


def test_taken_marks_only_a_due_dose_for_the_named_person():
    add_and_confirm(PAPA_BP, at(8))
    assert medicines.handle("Papa ne dawai le li", at(8, 30)) is None      # the 9:00 dose is not due yet
    assert medicines.handle("Papa ne dawai le li", at(9, 5)) is not None
    assert medicines.load()["doses"][0]["state"] == "taken"


def test_a_yes_never_marks_a_dose_whose_time_has_not_come():
    add_and_confirm("my medicine vitamin D at 9 am and 9 pm", at(8))
    medicines.handle("le li", at(9, 30))
    states = {dose["due"]: dose["state"] for dose in medicines.load()["doses"]}
    assert states == {at(9): "taken", at(21): "open"}


def test_bare_haan_counts_only_within_two_minutes_of_the_question():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(9))
    dose_ids = [dose["id"] for dose in medicines.load()["doses"]]
    assert medicines.handle("haan", at(9, 1)) is None                       # nobody was asked
    medicines.asked(dose_ids, at(9))
    assert medicines.handle("haan", at(9, 3)) is None                       # the two minutes are over
    medicines.asked(dose_ids, at(9, 10))
    assert medicines.handle("haan", at(9, 11)) is not None
    assert medicines.load()["doses"][0]["state"] == "taken"


def test_bare_nahi_within_the_window_is_later_and_records_nothing():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(9))
    medicines.asked([dose["id"] for dose in medicines.load()["doses"]], at(9))
    assert medicines.handle("nahi", at(9, 1)) is not None
    assert medicines.load()["doses"][0]["state"] == "open"


def test_a_bare_answer_goes_to_the_most_recently_asked_person():
    add_and_confirm(PAPA_BP, at(8))
    add_and_confirm("my medicine vitamin D at 9 am", at(8))
    medicines.tick(at(9))
    papa = [d["id"] for d in medicines.load()["doses"] if d["person"] == "papa"]
    assert papa
    medicines.asked(papa, at(9))
    medicines.handle("le li", at(9, 1))
    states = {(d["person"], d["name"]): d["state"] for d in medicines.load()["doses"]}
    assert states[("papa", "BP ki goli")] == "taken"
    assert states[("", "vitamin D")] == "open"


def test_later_and_skip_record_only_their_own_state():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(9))
    assert medicines.handle("Papa, baad mein", at(9, 1)) is not None
    assert medicines.load()["doses"][0]["state"] == "open"
    assert medicines.handle("Papa, skip", at(9, 2)) is not None
    assert medicines.load()["doses"][0]["state"] == "skipped"


def test_spoken_over_records_nothing():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(9))
    assert medicines.handle("Papa ne dawai le li", at(9, 1), spoken_over=True) is None
    assert medicines.load()["doses"][0]["state"] == "open"


@pytest.mark.parametrize("text", [
    "remind me to call Papa at 9",
    "remind me to take BP medicine at 9",
    "yaad dilana Papa ko dawai ka",
    "what is paracetamol made of",
    "hello Friday",
])
def test_reminders_and_ordinary_chat_are_not_medicine_requests(text):
    assert medicines.handle(text, at(8)) is None
    assert medicines.is_request(text) is False


@pytest.mark.parametrize("text", [
    "can Papa take two BP tablets",
    "dawai bhool gaye to kya karein",
    "should I take paracetamol?",
])
def test_advice_questions_get_the_fixed_line(text):
    assert medicines.is_request(text) is True
    assert medicines.handle(text, at(8)).text.startswith(ADVICE)


@pytest.mark.parametrize("text", [
    "add medicine BP ki goli for Papa at 9 am",
    "Papa ki dawai, BP ki goli, subah 9 baje",
    "पापा की दवाई, बीपी की गोली, सुबह 9 बजे",
    "my medicine vitamin D at 9 pm and 9 am",
    "meri dawai, vitamin D, raat 9 baje",
    "stop medicine BP ki goli for Papa",
    "Papa ki BP ki goli band karo",
    "list medicines",
    "what medicines does Papa take",
    "Papa ki dawaiyan",
    "le li",
    "haan le li",
    "le liya",
    "taken",
    "I took it",
    "ले ली",
    "Papa ne dawai le li",
    "baad mein",
    "later",
    "skip",
    "aaj skip",
    "स्किप",
    "Papa ki dawai ka record",
    "did Papa take the medicine",
    "meri dawai ka record",
    "did I take my medicine",
    "medicine records",
])
def test_every_medicine_form_is_a_request(text):
    assert medicines.is_request(text) is True


def test_damaged_file_raises_and_is_left_unchanged():
    medicines.PATH.parent.mkdir(parents=True, exist_ok=True)
    medicines.PATH.write_bytes(b"not a store")
    before = medicines.PATH.read_bytes()
    with pytest.raises(StoreError):
        medicines.handle("add medicine iron at 9 am", at(8))
    assert medicines.PATH.read_bytes() == before
    assert medicines.is_request("Papa ne dawai le li") is True          # never raises on a damaged file


def test_the_file_on_disk_holds_no_names_or_medicines():
    add_and_confirm(PAPA_BP, at(8))
    raw = medicines.PATH.read_bytes()
    for secret in (b"Papa", b"BP ki goli", "बीपी".encode("utf-8")):
        assert secret not in raw


def test_records_older_than_ninety_days_are_dropped_on_save():
    data = medicines.load()
    old = {"id": "old", "medicine": "m", "person": "", "name": "old", "due": datetime(2026, 8, 1, 9).timestamp(),
           "state": "missed", "taken_at": None, "asks": 0, "told": True}
    fresh = {"id": "new", "medicine": "m", "person": "", "name": "new", "due": at(9), "state": "open",
             "taken_at": None, "asks": 0, "told": False}
    data["doses"] = [old, fresh]
    medicines.save(data, at(8))
    assert [dose["id"] for dose in medicines.load()["doses"]] == ["new"]


# ---------------------------------------------------------------------------
# Task 2: the follow-up schedule, the missed news and the presence rules
# ---------------------------------------------------------------------------
def test_asks_at_due_time_and_each_hour_after_and_not_between():
    add_and_confirm(PAPA_BP, at(8))
    assert medicines.next_ask(at(8, 59)) is None
    ask = medicines.next_ask(at(9))
    assert ask.person == "Papa" and ask.text == "Papa, dawai le li?"
    medicines.asked(ask.dose_ids, at(9))
    assert medicines.next_ask(at(9, 30)) is None
    ask = medicines.next_ask(at(10))
    assert ask is not None
    medicines.asked(ask.dose_ids, at(10))
    assert medicines.next_ask(at(10, 30)) is None
    assert medicines.next_ask(at(11)) is not None


def test_missed_at_three_hours_and_never_asked_after():
    add_and_confirm(PAPA_BP, at(8))
    for hour in (9, 10, 11):
        ask = medicines.next_ask(at(hour))
        medicines.asked(ask.dose_ids, at(hour))
    assert medicines.next_ask(at(11, 59)) is None
    assert medicines.next_ask(at(12)) is None
    assert medicines.load()["doses"][0]["state"] == "missed"


def test_owner_is_asked_with_no_name():
    add_and_confirm("my medicine iron at 9 am", at(8))
    assert medicines.next_ask(at(9)).text == "Dawai le li?"


def test_le_li_stops_further_asks_and_records_the_time():
    add_and_confirm(PAPA_BP, at(8))
    medicines.asked(medicines.next_ask(at(9)).dose_ids, at(9))
    assert medicines.handle("Papa ne dawai le li", at(9, 2)) is not None
    assert medicines.next_ask(at(10, 5)) is None
    dose = medicines.load()["doses"][0]
    assert dose["state"] == "taken" and dose["taken_at"] == at(9, 2)


def test_baad_mein_waits_for_the_next_slot():
    add_and_confirm(PAPA_BP, at(8))
    medicines.asked(medicines.next_ask(at(9)).dose_ids, at(9))
    assert medicines.handle("Papa, baad mein", at(9, 1)) is not None
    assert medicines.next_ask(at(9, 30)) is None
    assert medicines.next_ask(at(10)) is not None


def test_skip_records_skipped_and_stops_asks():
    add_and_confirm(PAPA_BP, at(8))
    medicines.asked(medicines.next_ask(at(9)).dose_ids, at(9))
    assert medicines.handle("Papa, skip", at(9, 1)) is not None
    assert medicines.load()["doses"][0]["state"] == "skipped"
    assert medicines.next_ask(at(10)) is None


def test_an_ask_nobody_was_there_for_is_offered_on_return_before_noon():
    add_and_confirm(PAPA_BP, at(8))
    ask = medicines.next_ask(at(10, 30))
    assert ask is not None and ask.person == "Papa"


def test_two_doses_at_one_time_are_one_question_and_one_yes_marks_both():
    add_and_confirm(PAPA_BP, at(8))
    add_and_confirm("Papa ki dawai, vitamin D, subah 9 baje", at(8))
    ask = medicines.next_ask(at(9))
    assert len(ask.dose_ids) == 2
    medicines.asked(ask.dose_ids, at(9))
    assert medicines.handle("Papa, haan", at(9, 1)) is not None
    assert [d["state"] for d in medicines.load()["doses"]] == ["taken", "taken"]


def test_two_people_due_together_are_asked_one_at_a_time_two_minutes_apart():
    add_and_confirm(PAPA_BP, at(8))
    add_and_confirm("Mummy ki dawai, iron, subah 9 baje", at(8))
    first = medicines.next_ask(at(9))
    medicines.asked(first.dose_ids, at(9))
    assert medicines.next_ask(at(9, 1)) is None
    second = medicines.next_ask(at(9, 2))
    assert second is not None and second.person != first.person


def test_no_dose_is_made_for_a_time_before_the_medicine_was_added():
    add_and_confirm(PAPA_BP, at(10))
    medicines.tick(at(10, 30))
    assert medicines.load()["doses"] == []


def test_asleep_from_eight_to_two_gives_no_burst_and_one_missed_record_and_message():
    add_and_confirm("my medicine iron at 9 am", at(7))
    assert medicines.next_ask(at(14)) is None
    news = medicines.owner_news(at(14))
    assert news == [("You did not confirm the 9:00 am medicine. I couldn't ask.", news[0][1])]
    assert len(news[0][1]) == 1
    medicines.news_told(news[0][1])
    assert medicines.owner_news(at(14, 5)) == []
    assert [d["state"] for d in medicines.load()["doses"]] == ["missed"]


def test_missed_news_names_the_person_and_not_the_medicine():
    add_and_confirm(PAPA_BP, at(7))
    medicines.asked(medicines.next_ask(at(9)).dose_ids, at(9))
    news = medicines.owner_news(at(12))
    assert news == [("Papa did not confirm the 9:00 am medicine.", news[0][1])]
    assert "BP ki goli" not in news[0][0]


def test_several_misses_of_one_person_at_one_time_are_one_message():
    add_and_confirm("Papa ki dawai, BP ki goli, subah 9 baje", at(7))
    add_and_confirm("Papa ki dawai, vitamin D, subah 9 baje", at(7))
    news = medicines.owner_news(at(12))
    assert len(news) == 1 and len(news[0][1]) == 2


# ---------------------------------------------------------------------------
# Task 3: a plain reminder that names a medicine
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text", ["take BP medicine at 9", "dawai lena", "दवा लेनी है", "tablet at night", "goli"])
def test_names_medicine_is_true_for_medicine_words(text):
    assert medicines.names_medicine(text) is True


def test_names_medicine_is_false_for_other_reminders():
    assert medicines.names_medicine("call the bank") is False


def test_names_medicine_knows_the_stored_medicine_names():
    add_and_confirm("my medicine vitamin D at 9 am", at(8))
    assert medicines.names_medicine("take vitamin D before lunch") is True


def test_names_medicine_falls_back_to_the_generic_words_on_a_damaged_file():
    medicines.PATH.parent.mkdir(parents=True, exist_ok=True)
    medicines.PATH.write_bytes(b"not a store")
    assert medicines.names_medicine("take BP medicine") is True
    assert medicines.names_medicine("call the bank") is False
