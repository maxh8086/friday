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
ELDER_NOTE = "Papa, your medicine records are kept here, and the owner can see them."
ELDER_NOTE_HG = medicines.tx("elder", "hinglish", name="Papa")
PAPA_BP = "add medicine BP ki goli for Papa at 9 am"


def at(hour, minute=0, day=31):
    return datetime(2026, 12, day, hour, minute).timestamp()


ANSWER_FOR = {"reason": "skip", "say": "skip"}          # the dialog's answers when a test does not care


def add_and_confirm(text, now):
    reply = medicines.handle(text, now)
    while reply.wait is not None:                    # a reason and the follow-up are skipped here (tested apart)
        reply = medicines.answer(reply.wait, ANSWER_FOR.get(reply.wait.step, "each"), now)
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
    assert reply.confirm is None and reply.wait.step == "reason"       # no reason given: asked first
    assert reply.wait.person == person and reply.wait.name == medicine and reply.wait.times == tuple(times)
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


def test_list_and_records_by_name_need_windows_hello_and_keep_the_person():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(9))
    for text in ("Papa ki dawaiyan", "what medicines does Papa take", "Papa ki dawai ka record",
                 "did Papa take the medicine"):
        reply = medicines.handle(text, at(9, 5))
        assert reply.needs_unlock is True and reply.scope == "papa", text
        assert "BP ki goli" in medicines.records(reply.scope, at(9, 5)), text


@pytest.mark.parametrize("text", ["medicine records", "list medicines"])
def test_everyones_records_need_hello(text):
    assert medicines.handle(text, at(8)).needs_unlock is True


def test_my_records_need_windows_hello_too():
    add_and_confirm(PAPA_BP, at(8))
    add_and_confirm("my medicine vitamin D at 9 pm", at(8))
    medicines.tick(at(9))
    for text in ("meri dawai ka record", "did I take my medicine"):
        reply = medicines.handle(text, at(9, 5))
        assert reply.needs_unlock is True and reply.scope == ""      # "my" is the owner's own records
        assert "vitamin D" in medicines.records(reply.scope, at(9, 5))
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
    "should I take a tablet?",
])
def test_advice_questions_get_the_fixed_line(text):
    assert medicines.is_request(text) is True
    assert medicines.handle(text, at(8)).text.startswith(medicines.tx("advice", medicines.lang_of(text)))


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
        medicines.handle("Papa ki dawai ka record", at(8))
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
    assert ask.person == "Papa" and ask.text == "Papa, subah wali dawai le li?"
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
    ask = medicines.next_ask(at(12))
    assert ask.kind == "when"                          # missed at T+3h, then the time is asked once
    medicines.when_asked(ask.dose_ids, at(12))
    assert medicines.next_ask(at(12, 1)) is None
    assert medicines.load()["doses"][0]["state"] == "missed"


def test_owner_is_asked_with_no_name():
    add_and_confirm("my medicine iron at 9 am", at(8))
    assert medicines.next_ask(at(9)).text == "Subah wali dawai le li?"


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
    assert medicines.next_ask(at(14)).kind == "when"
    assert medicines.owner_news(at(14)) == []           # the rest of the day is not over yet
    news = medicines.owner_news(at(23))
    assert news == [("You did not confirm subah wali dawai at 9:00 am. I couldn't ask.", news[0][1])]
    assert len(news[0][1]) == 1
    medicines.news_told(news[0][1])
    assert medicines.owner_news(at(14, 5)) == []
    assert [d["state"] for d in medicines.load()["doses"]] == ["missed"]


def test_missed_news_names_the_person_and_not_the_medicine():
    add_and_confirm(PAPA_BP, at(7))
    medicines.asked(medicines.next_ask(at(9)).dose_ids, at(9))
    medicines.when_asked(medicines.next_ask(at(12)).dose_ids, at(12))
    medicines.handle("nahi li", at(12) + 10)
    news = medicines.owner_news(at(12) + 20)
    assert news == [("Papa did not confirm subah wali dawai at 9:00 am.", news[0][1])]
    assert "BP ki goli" not in news[0][0]


def test_several_misses_of_one_person_at_one_time_are_one_message():
    add_and_confirm("add medicine BP ki goli for Papa at 9 am", at(7))
    add_and_confirm("add medicine vitamin D for Papa at 9 am", at(7))
    medicines.when_asked(medicines.next_ask(at(12)).dose_ids, at(12))
    medicines.handle("nahi li", at(12) + 10)
    news = medicines.owner_news(at(12) + 20)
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


# ---------------------------------------------------------------------------
# Review findings
# ---------------------------------------------------------------------------
def test_a_late_first_ask_is_one_question_then_waits_for_the_next_hour_slot():
    add_and_confirm(PAPA_BP, at(8))                       # due 9:00; the owner is back at 11:30
    medicines.asked(medicines.next_ask(at(11, 30)).dose_ids, at(11, 30))
    assert medicines.next_ask(at(11, 32)) is None
    assert medicines.next_ask(at(11, 34)) is None
    assert medicines.load()["doses"][0]["asks"] == 1      # still counts for "I couldn't ask"


def test_one_ask_per_hour_slot_even_when_the_first_ask_is_at_its_slot_start():
    add_and_confirm(PAPA_BP, at(8))
    medicines.asked(medicines.next_ask(at(10, 30)).dose_ids, at(10, 30))
    assert medicines.next_ask(at(10, 33)) is None
    assert medicines.next_ask(at(10, 59)) is None
    assert medicines.next_ask(at(11, 5)) is not None


@pytest.mark.parametrize("text", [
    "how long does it take?",
    "kya main loan le sakta hoon?",
    "should I take the job?",
    "Samsung tablet price",
])
def test_questions_that_are_not_about_medicine_get_no_reply(text):
    assert medicines.is_request(text) is False
    assert medicines.handle(text, at(8)) is None


@pytest.mark.parametrize("text", ["should I take a tablet?", "tablet lena hai?", "dawai bhool gaye to kya karein"])
def test_tablet_with_a_take_word_or_a_medicine_word_gets_the_fixed_line(text):
    assert medicines.is_request(text) is True
    assert medicines.handle(text, at(8)).text.startswith(medicines.tx("advice", medicines.lang_of(text)))


def test_a_stored_medicine_name_with_a_question_gets_the_fixed_line():
    add_and_confirm("my medicine vitamin D at 9 am", at(8))
    assert medicines.handle("is vitamin D safe with tea?", at(8)).text.startswith(ADVICE)


def test_is_request_never_raises_on_a_damaged_file():
    medicines.PATH.parent.mkdir(parents=True, exist_ok=True)
    medicines.PATH.write_bytes(b"not a store")
    assert medicines.is_request("Samsung tablet price") is False
    assert medicines.is_request("can Papa take two BP tablets") is True
    assert medicines.is_request("Papa ne dawai le li") is True


def test_a_pc_off_overnight_still_makes_and_marks_the_missed_dose():
    add_and_confirm("my medicine iron at 9 pm", at(8, day=29))
    medicines.tick(at(8, day=29))                          # last ran on the 29th; off until the 31st
    medicines.tick(at(8, day=31))
    dose = {d["due"]: d for d in medicines.load()["doses"]}[at(21, day=30)]
    assert dose["state"] == "missed" and dose["asks"] == 0


def test_re_adding_with_new_times_starts_from_now():
    add_and_confirm("my medicine iron at 9 am", at(6))
    add_and_confirm("my medicine iron at 6 am", at(9, 30))
    medicines.tick(at(9, 31))
    assert [d for d in medicines.load()["doses"] if d["due"] == at(6)] == []


def test_hindi_family_names_are_one_person_everywhere():
    add_and_confirm("पापा की दवाई, बीपी की गोली, सुबह 9 बजे", at(8))
    reply = medicines.handle("पापा ने ले ली", at(9, 1))
    assert reply is not None
    assert medicines.load()["doses"][0]["state"] == "taken"
    records = medicines.handle("पापा की दवाई का रिकॉर्ड", at(9, 2))
    assert records.needs_unlock is True and records.scope == "papa"
    assert "बीपी की गोली" in medicines.records(records.scope, at(9, 2))


def test_mummy_mom_and_maa_spellings_are_one_person():
    add_and_confirm("Mummy ki dawai, iron, subah 9 baje", at(8))
    for text in ("मम्मी की दवाई का रिकॉर्ड", "Mom ki dawai ka record", "मम्मा की दवाई का रिकॉर्ड"):
        reply = medicines.handle(text, at(9))
        assert reply.needs_unlock is True and "iron" in medicines.records(reply.scope, at(9)), text


def test_the_display_name_is_the_first_one_added():
    add_and_confirm("Papa ki dawai, BP ki goli, subah 9 baje", at(8))
    add_and_confirm("पापा की दवाई, vitamin D, subah 9 baje", at(8))
    assert "Papa's medicines" in medicines.records("Papa", at(8))
    assert "पापा" not in medicines.records("Papa", at(8))


def test_my_family_record_request_in_hindi_is_the_owners():
    add_and_confirm("my medicine vitamin D at 9 pm", at(8))
    reply = medicines.handle("मेरी दवाई का रिकॉर्ड", at(9))
    assert reply.needs_unlock is True and reply.scope == ""
    assert "vitamin D" in medicines.records(reply.scope, at(9))


def test_a_dotted_time_and_devanagari_digits_are_read():
    reply = medicines.handle("add medicine BP ki goli for Papa at 9.30 pm", at(8))
    assert reply.wait.times == ("21:30",) and reply.wait.name == "BP ki goli"
    reply = medicines.handle("पापा की दवाई, बीपी की गोली, सुबह ९ बजे", at(8))
    assert reply.wait.times == ("09:00",) and reply.wait.person == "पापा"


def test_my_and_papas_medicine_records_are_records_not_adds():
    reply = medicines.handle("my medicine records", at(8))
    assert reply.confirm is None and reply.needs_unlock is True and reply.scope == ""
    reply = medicines.handle("Papa's medicine records", at(8))
    assert reply.confirm is None and reply.needs_unlock is True and reply.scope == "papa"
    assert medicines.records("papa", at(8)) == "Nothing is recorded for Papa."


def test_an_unknown_name_in_a_records_request_gets_the_advice_line():
    reply = medicines.handle("sar dard ki dawai", at(8))
    assert reply.text.startswith(ADVICE) and "add medicine" in reply.text
    assert medicines.handle("Papa ki dawaiyan", at(8)).needs_unlock is True
    assert medicines.records("papa", at(8)) == "Nothing is recorded for Papa."


@pytest.mark.parametrize("text", [
    "should I take paracetamol?",
    "Papa, can I take crocin?",
    "should I take dolo 650",
    "I want to take ibuprofen",
    "kya main aspirin khana khaun?",
    "should I take combiflam",
    "insulin lun?",
    "should I take metformin",
    "पैरासिटामोल lena chahiye?",
    "क्रोसिन khaun?",
])
def test_a_common_medicine_with_a_take_word_gets_the_fixed_advice(text):
    reply = medicines.handle(text, at(8))
    assert reply is not None and reply.text.startswith(medicines.tx("advice", medicines.lang_of(text)))
    assert reply.confirm is None
    assert medicines.is_request(text) is True


@pytest.mark.parametrize("text", [
    "what is paracetamol made of",
    "who invented insulin",
    "is aspirin safe in history class",
])
def test_a_common_medicine_without_a_take_word_is_ordinary_chat(text):
    assert medicines.handle(text, at(8)) is None
    assert medicines.is_request(text) is False



# ---------------------------------------------------------------------------
# Reason when adding: "for <person> for <reason>", "<name> <reason> ke liye", or asked after the add
# ---------------------------------------------------------------------------
def test_english_for_person_for_reason_sets_the_reason():
    reply = medicines.handle("add medicine BP ki goli for Papa for BP at 9 am", at(8))
    reply = medicines.answer(reply.wait, "each", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    assert (reply.confirm.person, reply.confirm.medicine, reply.confirm.times, reply.confirm.reason) == ("Papa", "BP ki goli", ("09:00",), "BP")
    assert "for BP" in reply.text and reply.wait is None


def test_a_single_english_for_is_still_the_person_and_the_reason_is_asked():
    reply = medicines.handle("add medicine BP ki goli for Papa at 9 am", at(8))
    assert reply.confirm is None
    assert reply.wait.person == "Papa" and reply.wait.step == "reason"
    assert reply.text == "What is it for? Say skip to leave it out."


def test_hinglish_name_reason_ke_liye_sets_the_reason():
    reply = medicines.handle("Papa ki dawai, vitamin D BP ke liye, subah 9 baje", at(8))
    reply = medicines.answer(reply.wait, "each", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    assert (reply.confirm.person, reply.confirm.medicine, reply.confirm.times, reply.confirm.reason) == ("Papa", "vitamin D", ("09:00",), "BP")


def test_an_add_without_a_reason_asks_for_it_and_stores_nothing():
    reply = medicines.handle(PAPA_BP, at(8))
    assert reply.confirm is None and reply.text == "What is it for? Say skip to leave it out."
    assert reply.wait.person == "Papa" and reply.wait.step == "reason" and reply.wait.times == ("09:00",)
    assert medicines.load()["medicines"] == []


def test_the_answer_to_the_reason_is_the_reason_and_skip_leaves_it_out():
    wait = medicines.handle(PAPA_BP, at(8)).wait
    reply = medicines.answer(wait, "BP", at(8))
    reply = medicines.answer(reply.wait, "each", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    assert (reply.confirm.person, reply.confirm.medicine, reply.confirm.times, reply.confirm.reason) == ("Papa", "BP ki goli", ("09:00",), "BP")
    assert "for BP" in reply.text and reply.text.endswith("Yes or no. " + ALARM)
    skipped = medicines.answer(medicines.answer(medicines.answer(wait, "skip", at(8)).wait, "each", at(8)).wait,
                               "skip", at(8))
    assert (skipped.confirm.person, skipped.confirm.medicine, skipped.confirm.times, skipped.confirm.reason) == ("Papa", "BP ki goli", ("09:00",), "")


@pytest.mark.parametrize("word", ["cancel", "no"])
def test_cancel_or_no_drops_the_reason_wait(word):
    wait = medicines.handle(PAPA_BP, at(8)).wait
    assert medicines.answer(wait, word, at(8)).text == "Not added."
    assert medicines.load()["medicines"] == []


def test_the_reason_is_stored_listed_and_kept_out_of_the_dose_lines():
    add_and_confirm("add medicine vitamin D for Papa for BP at 9 am", at(8))
    assert medicines.load()["medicines"][0]["reason"] == "BP"
    assert "vitamin D at 9 am (for BP)" in medicines.records("Papa", at(9))
    medicines.tick(at(9))
    assert medicines.next_ask(at(9)).text == "Papa, subah wali dawai le li?"
    medicines.tick(at(12, 30))
    medicines.when_asked(medicines.next_ask(at(12, 30)).dose_ids, at(12, 30))
    medicines.handle("nahi li", at(12, 40))
    assert medicines.owner_news(at(12, 50))[0][0] == "Papa did not confirm subah wali dawai at 9:00 am."


def test_a_sentence_that_is_a_command_or_a_question_or_long_ends_the_wait():
    for text in ("remind me to call the bank in 20 minutes", "what is it for?", "one two three four five six seven eight nine"):
        assert medicines.ends_wait(text) is True, text
    for text in ("BP", "fever", "skip", "no", "cancel"):
        assert medicines.ends_wait(text) is False, text


# ---------------------------------------------------------------------------
# Registration dialog: triggers, the questions in order, approximate times, the follow-up choice, the read-back
# ---------------------------------------------------------------------------
FOLLOW_Q = "Shall I follow up after each reminder, or only if you miss it?"
REASON_Q = medicines.REASON_Q


def start_dialog(text, now=None):
    reply = medicines.handle(text, now or at(8))
    assert reply is not None and reply.wait is not None, text
    return reply


@pytest.mark.parametrize("text", ["add medicine", "set a medicine reminder", "meri dawai yaad rakho",
                                  "add a medicine"])
def test_a_trigger_without_a_name_asks_for_the_name_and_the_reason(text):
    reply = start_dialog(text)
    assert reply.text == medicines.tx("name_q", medicines.lang_of(text))
    assert reply.wait.step == "name" and reply.wait.person == ""


def test_remind_me_to_take_a_medicine_at_a_clock_time_asks_the_reason_only():
    reply = start_dialog("remind me to take BP medicine at 9 am")
    assert reply.text == REASON_Q and reply.wait.name == "BP" and reply.wait.times == ("09:00",)


def test_remind_me_to_take_a_medicine_without_a_time_asks_the_time_after_the_reason():
    wait = start_dialog("remind me to take BP medicine").wait
    reply = medicines.answer(wait, "skip", at(8))
    assert reply.text == medicines.TIME_Q
    reply = medicines.answer(reply.wait, "9 pm", at(8))
    assert reply.text == FOLLOW_Q


@pytest.mark.parametrize("text", ["remind me to take BP medicine in 20 minutes",
                                  "remind me to take BP medicine tomorrow at 9 am",
                                  "remind me to buy medicine"])
def test_one_off_and_buy_reminders_stay_ordinary_reminders(text):
    assert medicines.handle(text, at(8)) is None
    assert medicines.is_request(text) is False


def test_the_whole_dialog_reads_back_the_follow_up_choice():
    reply = start_dialog("add medicine")
    reply = medicines.answer(reply.wait, "BP ki goli", at(8))
    assert reply.text == REASON_Q
    reply = medicines.answer(reply.wait, "BP", at(8))
    assert reply.text == medicines.TIME_Q
    reply = medicines.answer(reply.wait, "9 am", at(8))
    assert reply.text == FOLLOW_Q
    reply = medicines.answer(reply.wait, "only if I miss it", at(8))
    assert reply.text == SAY_Q
    reply = medicines.answer(reply.wait, "skip", at(8))
    assert reply.confirm.follow == "missed" and reply.confirm.say == ""
    assert reply.text.startswith("Add BP ki goli for you at 9 am for BP, follow up only if you miss it, and say 'the time of day'? Yes or no.")


def test_morning_asks_before_or_after_breakfast_then_confirms_the_exact_time():
    wait = start_dialog("add medicine BP ki goli for Papa for BP").wait
    reply = medicines.answer(wait, "morning", at(8))
    assert reply.text == "Before or after breakfast?"
    reply = medicines.answer(reply.wait, "after", at(8))
    assert reply.text == "I'll remind at 9 am. Is that right, or tell me another time?"
    reply = medicines.answer(reply.wait, "yes", at(8))
    assert reply.text == FOLLOW_Q


def test_an_explicit_meal_is_not_asked_again_and_the_read_back_shows_the_words():
    wait = start_dialog("add medicine BP ki goli for Papa for BP").wait
    reply = medicines.answer(wait, "morning after breakfast", at(8))
    assert reply.text == "I'll remind at 9 am. Is that right, or tell me another time?"
    reply = medicines.answer(reply.wait, "yes", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    assert reply.confirm.labels == ("after breakfast, 9 am",)
    assert "after breakfast, 9 am" in reply.text


def test_several_parts_are_asked_one_after_another_and_confirmed_together():
    wait = start_dialog("add medicine BP ki goli for Papa for BP").wait
    reply = medicines.answer(wait, "morning and night", at(8))
    assert reply.text == "Before or after breakfast?"
    reply = medicines.answer(reply.wait, "before", at(8))
    assert reply.text == "Before or after dinner?"
    reply = medicines.answer(reply.wait, "after", at(8))
    assert reply.text == "I'll remind at 8 am and 9 pm. Is that right, or tell me another time?"


def test_a_said_time_replaces_the_confirmed_one():
    wait = start_dialog("add medicine BP ki goli for Papa for BP").wait
    reply = medicines.answer(wait, "morning", at(8))
    reply = medicines.answer(reply.wait, "after", at(8))
    reply = medicines.answer(reply.wait, "10 pm", at(8))
    assert reply.text == FOLLOW_Q
    reply = medicines.answer(reply.wait, "each", at(8))
    assert reply.text == SAY_Q
    assert medicines.answer(reply.wait, "skip", at(8)).text.startswith("Add BP ki goli for Papa at 10 pm")


def test_counts_are_stored_and_shown_as_said_and_one_zero_one_drops_the_afternoon():
    wait = start_dialog("add medicine BP ki goli for Papa for BP").wait
    reply = medicines.answer(wait, "1-0-1", at(8))
    assert reply.text == "Before or after breakfast?"
    reply = medicines.answer(reply.wait, "after", at(8))
    reply = medicines.answer(reply.wait, "after", at(8))
    assert reply.text == "I'll remind at 9 am and 9 pm. Is that right, or tell me another time?"
    reply = medicines.answer(reply.wait, "yes", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    assert "morning 1, after breakfast, 9 am" in reply.text and "night 1, after dinner, 9 pm" in reply.text
    assert "afternoon" not in reply.text


def test_a_missing_follow_up_answer_is_each_and_cancel_drops_the_dialog():
    wait = start_dialog("remind me to take BP medicine at 9 am").wait
    reply = medicines.answer(wait, "skip", at(8))
    assert reply.text == FOLLOW_Q
    asked = medicines.answer(reply.wait, "maybe", at(8))
    assert asked.text == SAY_Q
    confirm = medicines.answer(asked.wait, "maybe", at(8)).confirm
    assert (confirm.follow, confirm.say) == ("each", "maybe")
    assert medicines.answer(wait, "cancel", at(8)).text == "Not added."


def test_the_confirmed_record_keeps_the_labels_and_the_follow_up_choice():
    wait = start_dialog("add medicine BP ki goli for Papa for BP").wait
    reply = medicines.answer(wait, "morning after breakfast", at(8))
    reply = medicines.answer(reply.wait, "yes", at(8))
    reply = medicines.answer(reply.wait, "only if I miss it", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    medicines.confirm(reply.confirm, at(8))
    stored = medicines.load()["medicines"][0]
    assert stored["labels"] == ["after breakfast, 9 am"] and stored["follow"] == "missed"
    assert "after breakfast, 9 am" in medicines.records("Papa", at(9))


# ---------------------------------------------------------------------------
# Follow-up modes and the missed-dose time question
# ---------------------------------------------------------------------------
def missed_mode(person="Papa", who="Papa", name="BP ki goli", clock="9 am", hour=9):
    change = Change(kind="add", person=person, medicine=name, times=(f"{hour:02d}:00",), reason="BP",
                    follow="missed", labels=(clock,))
    return medicines.confirm(change, at(8))


def test_missed_mode_reminds_at_the_time_then_asks_once_at_two_hours():
    missed_mode()
    medicines.tick(at(9))
    ask = medicines.next_ask(at(9))
    assert (ask.kind, ask.text) == ("remind", "Papa, subah wali dawai ka time ho gaya.")
    medicines.reminded(ask.dose_ids, at(9))
    assert medicines.next_ask(at(9)) is None and medicines.next_ask(at(10, 30)) is None
    ask = medicines.next_ask(at(11))
    assert (ask.kind, ask.text) == ("ask", "Papa, subah wali dawai le li?")
    medicines.asked(ask.dose_ids, at(11))
    assert medicines.next_ask(at(11, 30)) is None


def test_the_owner_reminder_never_names_the_medicine():
    missed_mode(person="", who="", name="BP ki goli")
    medicines.tick(at(9))
    assert medicines.next_ask(at(9)).text == "Subah wali dawai ka time ho gaya."


def test_a_missed_mode_dose_taken_before_two_hours_is_not_asked():
    missed_mode()
    medicines.tick(at(9))
    ask = medicines.next_ask(at(9))
    medicines.reminded(ask.dose_ids, at(9))
    medicines.handle("Papa ne dawai le li", at(10, 15), spoken_over=False)
    assert medicines.load()["doses"][0]["state"] == "taken"
    assert medicines.next_ask(at(11)) is None


def test_after_three_hours_with_nothing_recorded_the_time_is_asked_once():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(12))
    ask = medicines.next_ask(at(12))
    assert (ask.kind, ask.text) == ("when", "Papa, subah wali dawai kitne baje li?")
    medicines.when_asked(ask.dose_ids, at(12))
    assert medicines.next_ask(at(12, 0)) is None


def test_a_time_answer_records_the_dose_taken_at_that_time():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(12))
    medicines.when_asked(medicines.next_ask(at(12)).dose_ids, at(12))
    reply = medicines.handle("9:30", at(12) + 30)
    dose = medicines.load()["doses"][0]
    assert dose["state"] == "taken" and dose["taken_at"] == at(9, 30)
    assert reply.text == "Noted. Papa took the medicine at 9:30 am."


def test_abhi_li_records_taken_now():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(12))
    medicines.when_asked(medicines.next_ask(at(12)).dose_ids, at(12))
    medicines.handle("abhi li", at(12) + 30)
    dose = medicines.load()["doses"][0]
    assert dose["state"] == "taken" and dose["taken_at"] == at(12) + 30


def test_nahi_li_keeps_it_missed_and_the_news_is_said():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(12))
    medicines.when_asked(medicines.next_ask(at(12)).dose_ids, at(12))
    medicines.handle("nahi li", at(12) + 30)
    assert medicines.load()["doses"][0]["state"] == "missed"
    assert medicines.owner_news(at(12) + 40)[0][0] == "Papa did not confirm subah wali dawai at 9:00 am."


def test_no_answer_within_two_minutes_is_the_news_without_couldnt_ask():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(12))
    medicines.when_asked(medicines.next_ask(at(12)).dose_ids, at(12))
    assert medicines.owner_news(at(12) + 60) == []
    assert medicines.owner_news(at(12) + 130)[0][0] == "Papa did not confirm subah wali dawai at 9:00 am."


def test_a_time_given_means_no_news():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(12))
    medicines.when_asked(medicines.next_ask(at(12)).dose_ids, at(12))
    medicines.handle("9:30", at(12) + 30)
    assert medicines.owner_news(at(12) + 200) == []


def test_a_dose_never_asked_by_the_end_of_the_day_says_i_couldnt_ask():
    add_and_confirm(PAPA_BP, at(8))
    medicines.tick(at(23, 59))
    assert medicines.owner_news(at(23, 59))[0][0] == \
        "Papa did not confirm subah wali dawai at 9:00 am. I couldn't ask."


# ---------------------------------------------------------------------------
# Languages: a reply follows the language of the sentence; an unprompted line follows the medicine's language
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("text, lang", [
    ("add medicine BP ki goli for Papa at 9 am", "en"),
    ("Papa ki dawai, BP ki goli, subah 9 baje", "hinglish"),
    ("पापा की दवाई, बीपी की गोली, सुबह 9 बजे", "hi"),
    ("should I take the bus?", "en"),
])
def test_the_language_of_a_sentence(text, lang):
    assert medicines.lang_of(text) == lang


def test_a_hinglish_add_gets_hinglish_questions_and_read_back():
    reply = medicines.handle("Papa ki dawai, BP ki goli, subah 9 baje", at(8))
    assert reply.text == medicines.tx("reason_q", "hinglish")
    reply = medicines.answer(reply.wait, "skip", at(8))
    assert reply.text == medicines.tx("follow_q", "hinglish")
    reply = medicines.answer(reply.wait, "each", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    assert reply.text.startswith("Add BP ki goli Papa ke liye at 9 am, har reminder ke baad follow up, aur 'samay' bolun? Haan ya nahi.")


def test_a_devanagari_add_gets_hindi_replies_and_the_hindi_confirmation():
    reply = medicines.handle("पापा की दवाई, बीपी की गोली, सुबह 9 बजे", at(8))
    assert reply.text == medicines.tx("reason_q", "hi")
    reply = medicines.answer(reply.wait, "skip", at(8))
    assert medicines.answer(reply.wait, "cancel", at(8)).text == medicines.tx("not_added", "hi")
    reply = medicines.answer(reply.wait, "each", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    assert reply.text.startswith("बीपी की गोली जोड़ूँ? पापा के लिए 9 am पर")


def test_the_confirmation_and_the_news_follow_the_language_the_medicine_was_added_in():
    add_and_confirm("Papa ki dawai, BP ki goli, subah 9 baje", at(8))
    assert medicines.load()["medicines"][0]["lang"] == "hinglish"
    medicines.tick(at(9))
    assert medicines.next_ask(at(9)).text == "Papa, subah wali dawai le li?"              # the question stays as it is
    medicines.tick(at(12, 30))
    medicines.when_asked(medicines.next_ask(at(12, 30)).dose_ids, at(12, 30))
    medicines.handle("nahi li", at(12, 40))
    assert medicines.owner_news(at(12, 50))[0][0] == "Papa ne 9:00 am par subah wali dawai confirm nahi ki."


def test_a_devanagari_medicine_gets_the_hindi_question_and_news():
    add_and_confirm("पापा की दवाई, बीपी की गोली, सुबह 9 बजे", at(8))
    medicines.tick(at(9))
    assert medicines.next_ask(at(9)).text == "पापा, सुबह वाली दवा ली?"
    medicines.tick(at(12, 30))
    medicines.when_asked(medicines.next_ask(at(12, 30)).dose_ids, at(12, 30))
    medicines.handle("nahi li", at(12, 40))
    assert medicines.owner_news(at(12, 50))[0][0] == "पापा ने 9:00 am पर सुबह वाली दवा की पुष्टि नहीं की।"


def test_a_bare_haan_is_answered_in_the_language_of_the_question():
    add_and_confirm("Papa ki dawai, BP ki goli, subah 9 baje", at(8))
    medicines.tick(at(9))
    medicines.asked(medicines.next_ask(at(9)).dose_ids, at(9))
    reply = medicines.handle("haan", at(9, 1))
    assert reply.text.startswith("Note kiya.")


def test_records_follow_the_language_of_the_request():
    add_and_confirm("Papa ki dawai, BP ki goli, subah 9 baje", at(8))
    assert medicines.records("Papa", at(9), "hinglish").startswith("Papa ki dawaiyan:")
    assert medicines.records("Papa", at(9), "en").startswith("Papa's medicines:")


def test_the_unreadable_message_in_each_language():
    assert medicines.unreadable("hinglish") == "Main dawai wali file nahi padh saki."
    assert medicines.unreadable("hi") == "मैं दवाई वाली फ़ाइल नहीं पढ़ सकी।"
    assert medicines.unreadable() == "I couldn't read the medicines file."


# ---------------------------------------------------------------------------
# Owner-only records (every records request needs Windows Hello) and the choice of what is said aloud
# ---------------------------------------------------------------------------
SAY_Q = "When I remind you, should I say the name, the reason, or something else? Say skip for the time of day, like 'dopahar wali dawai'."


def registered(text, follow="each", say=None):
    """Registers a medicine through the dialog, answering the follow-up and the say question."""
    reply = medicines.handle(text, at(8))
    while reply.wait is not None and reply.wait.step != "say":
        reply = medicines.answer(reply.wait, "skip" if reply.wait.step == "reason" else follow, at(8))
    if say is not None:
        reply = medicines.answer(reply.wait, say, at(8))
    return medicines.confirm(reply.confirm, at(8))


def test_a_records_request_by_name_needs_windows_hello_and_keeps_the_scope():
    reply = medicines.handle("Papa ki dawai ka record", at(8))
    assert reply.needs_unlock is True and reply.scope == "papa"
    reply = medicines.handle("my medicine records", at(8))
    assert reply.needs_unlock is True and reply.scope == ""


def test_the_elder_notice_says_the_owner_can_see_the_records_in_each_language():
    assert medicines.tx("elder", "en", name="Papa") == \
        "Papa, your medicine records are kept here, and the owner can see them."
    assert medicines.tx("elder", "hinglish", name="Papa").endswith("owner ise dekh sakta hai.")
    assert "मालिक" in medicines.tx("elder", "hi", name="Papa")


def test_the_say_question_comes_after_the_follow_up_and_skip_or_unclear_means_none():
    reply = medicines.handle("remind me to take BP medicine at 9 am", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    reply = medicines.answer(reply.wait, "each", at(8))
    assert reply.text == SAY_Q and reply.wait.step == "say"
    assert medicines.answer(reply.wait, "maybe", at(8)).confirm.say == "maybe"


@pytest.mark.parametrize("answer, say", [("reason", "reason"), ("name", "name"), ("skip", "")])
def test_the_say_answer_is_stored_and_shown_in_the_read_back(answer, say):
    reply = medicines.handle("remind me to take BP medicine at 9 am", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    reply = medicines.answer(reply.wait, "each", at(8))
    reply = medicines.answer(reply.wait, answer, at(8))
    assert reply.confirm.say == say
    assert medicines.load()["medicines"] == []
    medicines.confirm(reply.confirm, at(8))
    assert medicines.load()["medicines"][0]["say"] == say


def test_the_reason_choice_without_a_reason_behaves_as_neither():
    registered("add medicine Telma for Papa at 9 am", say="reason")
    medicines.tick(at(9))
    assert medicines.next_ask(at(9)).text == "Papa, subah wali dawai le li?"


def test_the_medicine_name_or_the_reason_is_said_in_the_question():
    registered("add medicine Telma for Papa for BP at 9 am", say="name")
    medicines.tick(at(9))
    assert medicines.next_ask(at(9)).text == "Papa, Telma le li?"
    medicines.load()


def test_a_reason_choice_is_said_as_the_reason_with_the_medicine_word():
    registered("add medicine Dolo for Papa for BP at 10 am", say="reason")
    medicines.tick(at(10))
    assert medicines.next_ask(at(10)).text == "Papa, BP ki dawai le li?"


def test_several_medicines_together_name_each_chosen_item_without_repeating():
    registered("add medicine Telma for Papa at 9 am", say="name")
    registered("add medicine Dolo for Papa at 9 am", say="name")
    medicines.tick(at(9))
    assert medicines.next_ask(at(9)).text == "Papa, Telma aur Dolo le li?"


def test_a_reason_shared_by_two_medicines_is_named_once():
    registered("add medicine Telma for Papa for BP at 9 am", say="reason")
    registered("add medicine Dolo for Papa for BP at 9 am", say="reason")
    medicines.tick(at(9))
    assert medicines.next_ask(at(9)).text == "Papa, BP ki dawai le li?"


def test_the_missed_news_follows_the_choice():
    registered("add medicine Telma for Papa at 9 am", say="name")
    medicines.tick(at(12, 30))
    medicines.when_asked(medicines.next_ask(at(12, 30)).dose_ids, at(12, 30))
    medicines.handle("nahi li", at(12, 40))
    assert medicines.owner_news(at(12, 50))[0][0] == "Papa did not confirm Telma at 9:00 am."


def test_a_named_answer_with_the_medicine_name_records_taken():
    registered("add medicine Telma for Papa at 9 am", say="name")
    medicines.tick(at(9))
    medicines.asked(medicines.next_ask(at(9)).dose_ids, at(9))
    reply = medicines.handle("Papa, Telma le li", at(9, 2))
    assert medicines.load()["doses"][0]["state"] == "taken" and reply is not None


# ---------------------------------------------------------------------------
# The chosen spoken label: the name, the reason, the owner's own words, or the time of day (default)
# ---------------------------------------------------------------------------
NEW_SAY_Q = ("When I remind you, should I say the name, the reason, or something else? "
             "Say skip for the time of day, like 'dopahar wali dawai'.")


def add(name, reason="", say="", when=(13, 0)):
    change = medicines.Change("add", "Papa", name, (f"{when[0]:02d}:{when[1]:02d}",), reason, say=say)
    return medicines.confirm(change, at(8))


@pytest.mark.parametrize("say, reason, line", [
    ("", "BP", "Papa, dopahar wali dawai le li?"),
    ("name", "BP", "Papa, Testol le li?"),
    ("reason", "BP", "Papa, BP ki dawai le li?"),
    ("reason", "", "Papa, dopahar wali dawai le li?"),
    ("safed goli", "BP", "Papa, safed goli le li?"),
])
def test_the_ask_says_the_chosen_label(say, reason, line):
    add("Testol", reason, say)
    assert medicines.next_ask(at(13)).text == line


def test_a_medicine_stored_without_a_label_says_the_time_of_day():
    add("Testol", "", "")
    data = medicines.load()
    del data["medicines"][0]["say"]
    medicines.save(data, at(8))
    assert medicines.next_ask(at(13)).text == "Papa, dopahar wali dawai le li?"


def test_two_medicines_with_their_own_labels_share_one_question():
    add("Testol", "BP", "reason")
    add("Samplin", "", "safed goli")
    assert medicines.next_ask(at(13)).text == "Papa, BP ki dawai aur safed goli le li?"


def test_a_time_of_day_label_covers_the_others():
    add("Testol", "BP", "reason")
    add("Samplin", "", "")
    assert medicines.next_ask(at(13)).text == "Papa, dopahar wali dawai le li?"


@pytest.mark.parametrize("answer", ["safed goli le li", "Papa ne safed goli le li", "dopahar wali dawai le li"])
def test_the_label_said_back_records_the_dose(answer):
    add("Testol", "", "safed goli")
    medicines.asked(medicines.next_ask(at(13)).dose_ids, at(13))
    assert medicines.handle(answer, at(13, 1)) is not None
    assert [d["state"] for d in medicines.load()["doses"]] == ["taken"]


def test_a_custom_label_counts_as_naming_a_medicine():
    add("Testol", "", "safed wali")
    assert medicines.names_medicine("remind me about the safed wali at 5 pm")


@pytest.mark.parametrize("hour, minute, part", [
    (3, 59, "raat"), (4, 0, "subah"), (11, 59, "subah"), (12, 0, "dopahar"),
    (15, 59, "dopahar"), (16, 0, "shaam"), (19, 59, "shaam"), (20, 0, "raat"),
])
def test_the_time_of_day_boundaries(hour, minute, part):
    assert medicines.spoken({"name": "Testol", "reason": "", "say": ""}, at(hour, minute), "en") == f"{part} wali dawai"


def test_the_dialog_asks_what_to_say_after_the_follow_up():
    reply = medicines.handle("add medicine Testol for Papa at 1 pm", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))          # reason
    reply = medicines.answer(reply.wait, "each", at(8))          # follow-up
    assert reply.text == NEW_SAY_Q and reply.wait.step == "say"


@pytest.mark.parametrize("answer, say", [
    ("dopahar wali dawai", "dopahar wali dawai"), ("safed goli", "safed goli"), ("BP wali dawai", "BP wali dawai"),
    ("name", "name"), ("reason", "reason"), ("skip", ""), ("time", ""),
])
def test_the_say_answer_is_stored(answer, say):
    reply = medicines.handle("add medicine Testol for Papa at 1 pm", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    reply = medicines.answer(reply.wait, "each", at(8))
    reply = medicines.answer(reply.wait, answer, at(8))
    assert reply.confirm.say == say


@pytest.mark.parametrize("text", ["stop medicine Testol for Papa", "what time is it?", "remind me to call at 5 pm"])
def test_a_command_question_or_reminder_ends_the_say_question(text):
    assert medicines.ends_wait(text, "say") is True


@pytest.mark.parametrize("text", ["safed goli", "dopahar wali dawai", "BP wali dawai"])
def test_a_medicine_word_alone_is_the_label_not_a_new_request(text):
    assert medicines.ends_wait(text, "say") is False


def test_the_read_back_says_the_name_when_the_name_is_chosen():
    reply = medicines.handle("add medicine Testol for Papa at 1 pm", at(8))
    reply = medicines.answer(reply.wait, "skip", at(8))
    reply = medicines.answer(reply.wait, "each", at(8))
    reply = medicines.answer(reply.wait, "name", at(8))
    assert "and say 'Testol'" in reply.text


# ---------------------------------------------------------------------------
# Registration answers: a meal alone, meal words in Hinglish and Hindi order, the meal's connecting word, the name step
# ---------------------------------------------------------------------------
def time_step(text="add medicine Testol for Papa", reason="skip"):
    wait = medicines.handle(text, at(8)).wait
    if wait.step == "reason":
        wait = medicines.answer(wait, reason, at(8)).wait
    return wait


@pytest.mark.parametrize("answer, clocks", [
    ("after breakfast", ["09:00"]), ("before dinner", ["20:00"]), ("after lunch", ["14:00"]),
    ("before evening tea", ["17:00"]), ("chai ke baad", ["18:00"]), ("nashte ke baad", ["09:00"]),
    ("dinner ke pehle", ["20:00"]), ("नाश्ते के बाद", ["09:00"]), ("रात के खाने से पहले", ["20:00"]),
    ("morning after breakfast", ["09:00"]), ("subah nashta baad", ["09:00"]),
])
def test_a_meal_alone_or_in_hindi_word_order_gives_one_slot(answer, clocks):
    reply = medicines.answer(time_step(), answer, at(8))
    assert reply.wait.step == "confirm"
    assert [slot[0] for slot in reply.wait.slots] == clocks


@pytest.mark.parametrize("word, clock", [
    ("before", "08:00"), ("pehle", "08:00"), ("पहले", "08:00"),
    ("after", "09:00"), ("baad", "09:00"), ("बाद", "09:00"),
])
def test_every_meal_step_word_the_question_accepts_is_understood(word, clock):
    wait = time_step()
    reply = medicines.answer(medicines.answer(wait, "morning", at(8)).wait, word, at(8))
    assert reply.wait.step == "confirm" and reply.wait.slots[0][0] == clock


@pytest.mark.parametrize("answer", ["Testol for sugar", "Testol, sugar ke liye", "Testol sugar के लिए"])
def test_at_the_name_step_for_or_ke_liye_is_the_reason(answer):
    wait = medicines.handle("add medicine", at(8)).wait
    assert wait.step == "name"
    reply = medicines.answer(wait, answer, at(8))
    assert reply.wait.step == "time"
    assert (reply.wait.name, reply.wait.reason) == ("Testol", "sugar")


def test_the_whole_dialog_walks_in_english_hinglish_and_hindi():
    walks = [
        ("add medicine", [("name", "Testol for sugar"), ("time", "morning after breakfast"),
                          ("confirm", "yes"), ("follow", "each"), ("say", "name")]),
        ("Papa ki dawai yaad rakho", [("name", "Testol sugar ke liye"), ("time", "nashte ke baad"),
                                      ("confirm", "haan"), ("follow", "sirf tab jab miss karun"), ("say", "naam")]),
        ("पापा की दवाई, बीपी की गोली, सुबह 9 बजे", [("reason", "skip"), ("follow", "हर बार"), ("say", "नाम")]),
    ]
    for start, steps in walks:
        reply = medicines.handle(start, at(8))
        for expected, answer in steps:
            assert reply is not None and reply.wait is not None and reply.wait.step == expected, (start, expected)
            reply = medicines.answer(reply.wait, answer, at(8))
        assert reply.confirm is not None, start
        assert reply.wait is None
