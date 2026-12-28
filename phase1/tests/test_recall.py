"""
Tests for recall.py (questions about earlier chat, Local engine), conversations.timed_turns and the recall block
that LocalChat.turn adds to the system message. Timestamps are built with datetime in local time.
Fake llama-server only: nothing is written outside tmp_path.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_recall.py
"""

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import conversations  # noqa: E402
import local_chat     # noqa: E402
import recall         # noqa: E402
from test_local_chat import GEMMA, fake  # noqa: E402,F401  (the fake llama-server fixture)

NOW = datetime(2026, 12, 28, 15, 0)
HEADER = ("Saved chat record (local times; it is now 28 Dec 15:00). Answer questions about earlier talk from this "
          "record only. If it is not here, say you have no record of it; do not guess.")


def at(days=0, hour=0, minute=0):
    """The timestamp of a local time, days from NOW's day."""
    return (NOW.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=days)).timestamp()


def turn(role, text, ts):
    return {"role": role, "text": text, "ts": ts}


TRUE_EXAMPLES = [
    "what did we talk about this morning",
    "what did I ask you earlier",
    "check the chat history",
    "can you read the transcript",
    "Friday हम लोग सुबह किस topic पे बात कर रहे थे",
    "क्या तुम चैट को नहीं रीड कर सकती जो हिस्ट्री में पड़ा हुआ है",
    "maine kal kya pucha tha",
    "हमने कल क्या बात की थी",
]

FALSE_EXAMPLES = [
    "what time is it",
    "remind me tomorrow morning",
    "what is the weather this afternoon",
    "talk to me about Python",
    "कैसे चल रहा है",
    "tell me the history of Rome",
]


@pytest.mark.parametrize("text", TRUE_EXAMPLES)
def test_a_question_about_earlier_talk_is_a_recall_question(text):
    assert recall.wants(text)


@pytest.mark.parametrize("text", FALSE_EXAMPLES)
def test_other_questions_are_not_recall_questions(text):
    assert not recall.wants(text)


# ----- the block ---------------------------------------------------------------------

def test_an_empty_record_says_so_after_the_header():
    result = recall.block([], "what did we talk about", NOW.timestamp())

    assert result.startswith(HEADER)
    assert result.endswith("The record is empty.")


def test_each_turn_is_one_line_with_its_local_time_and_speaker():
    turns = [turn("user", "hello\nthere", at(0, 9, 30)), turn("assistant", "A" * 200, at(0, 9, 31))]

    result = recall.block(turns, "what did we talk about", NOW.timestamp())

    assert result.startswith(HEADER)
    assert "[today 09:30] You: hello there" in result, "newlines are flattened"
    assert "[today 09:31] Friday: " + "A" * 160 in result
    assert "A" * 161 not in result, "each text is cut at 160 characters"


def test_yesterday_words_select_yesterday():
    turns = [turn("user", "y-talk", at(-1, 10)), turn("user", "t-talk", at(0, 10))]

    for text in ("what did we talk about yesterday", "हमने कल क्या बात की थी", "maine kal kya pucha tha"):
        result = recall.block(turns, text, NOW.timestamp())
        assert "y-talk" in result and "t-talk" not in result, text


def test_today_words_select_today():
    turns = [turn("user", "y-talk", at(-1, 10)), turn("user", "t-talk", at(0, 10))]

    for text in ("what did we talk about today", "हम लोग आज किस topic पे बात कर रहे थे"):
        result = recall.block(turns, text, NOW.timestamp())
        assert "t-talk" in result and "y-talk" not in result, text


def test_no_day_word_keeps_every_day():
    turns = [turn("user", "y-talk", at(-1, 10)), turn("user", "t-talk", at(0, 10))]

    result = recall.block(turns, "what did I ask you earlier", NOW.timestamp())

    assert "y-talk" in result and "t-talk" in result


TIMES = [turn("user", "morning-talk", at(0, 9)), turn("user", "afternoon-talk", at(0, 14, 30)),
         turn("user", "evening-talk", at(0, 19)), turn("user", "late-talk", at(0, 22))]


@pytest.mark.parametrize("text, kept", [
    ("what did we talk about this morning", "morning-talk"),
    ("what did we talk about in the afternoon", "afternoon-talk"),
    ("what did we talk about this evening", "evening-talk"),
    ("what did we talk about at night", "late-talk"),
    ("हम लोग सुबह किस topic पे बात कर रहे थे", "morning-talk"),
    ("हम लोग दोपहर में क्या बात कर रहे थे", "afternoon-talk"),
    ("हम लोग शाम को क्या बात कर रहे थे", "evening-talk"),
    ("हम लोग रात को क्या बात कर रहे थे", "late-talk"),
])
def test_part_of_day_words_select_their_hours(text, kept):
    result = recall.block(TIMES, text, NOW.timestamp())

    assert kept in result
    assert sum(1 for word in ("morning-talk", "afternoon-talk", "evening-talk", "late-talk") if word in result) == 1


@pytest.mark.parametrize("text", [
    "what did we talk about between 2 and 3",
    "what did we talk about 2 to 3",
    "हम लोग 2 से 3 के बीच क्या बात कर रहे थे",
    "what did we talk about 2 se 3",
])
def test_an_hour_range_from_one_to_seven_without_am_is_afternoon(text):
    result = recall.block(TIMES, text, NOW.timestamp())

    assert "afternoon-talk" in result
    assert "morning-talk" not in result and "evening-talk" not in result


def test_an_explicit_am_range_covers_the_morning_hours():
    result = recall.block(TIMES, "what did we talk about between 9 and 11 am", NOW.timestamp())

    assert "morning-talk" in result and "afternoon-talk" not in result


def test_an_explicit_range_wins_over_a_part_of_day_word():
    result = recall.block(TIMES, "what did we talk about between 2 and 3 this morning", NOW.timestamp())

    assert "afternoon-talk" in result and "morning-talk" not in result


def test_nothing_for_that_time_says_so_and_gives_that_day():
    turns = [turn("user", "morning-talk", at(0, 9))]

    result = recall.block(turns, "what did we talk about this afternoon", NOW.timestamp())

    assert recall.NO_MATCH in result
    assert "morning-talk" in result, "the turns of that day are given"


def test_a_day_with_no_turns_gives_all_turns_after_the_note():
    turns = [turn("user", "t-talk", at(0, 10))]

    result = recall.block(turns, "what did we talk about yesterday", NOW.timestamp())

    assert recall.NO_MATCH in result
    assert "t-talk" in result


def test_the_budget_drops_the_oldest_friday_lines_first():
    turns = [turn("user", "first question", at(0, 9, 0)), turn("assistant", "A" * 150, at(0, 9, 1)),
             turn("user", "second question", at(0, 9, 2)), turn("assistant", "B" * 150, at(0, 9, 3)),
             turn("user", "third question", at(0, 9, 4)), turn("assistant", "C" * 150, at(0, 9, 5))]
    text = "what did we talk about this morning"
    full = recall.block(turns, text, NOW.timestamp())

    small = recall.block(turns, text, NOW.timestamp(), budget=len(full) - 10)

    assert len(small) <= len(full) - 10
    assert small.startswith(HEADER)
    assert "A" * 150 not in small, "the oldest Friday line goes first"
    assert "B" * 150 in small and "C" * 150 in small
    assert "You: first question" in small and "You: third question" in small


def test_a_tiny_budget_keeps_the_header_and_drops_the_lines():
    turns = [turn("user", "first question", at(0, 9)), turn("assistant", "reply", at(0, 9, 1))]

    result = recall.block(turns, "what did we talk about", NOW.timestamp(), budget=1)

    assert result.startswith(HEADER)
    assert "You:" not in result and "Friday:" not in result


# ----- the stored turns -----------------------------------------------------------------

def test_timed_turns_collects_active_and_archived_turns_in_time_order(tmp_path, monkeypatch):
    monkeypatch.setattr(conversations, "DIR", tmp_path / "conversations")
    first = conversations.create(now=1000)
    conversations.append({"role": "user", "text": "first"}, now=1000, conv_id=first["id"])
    conversations.create(now=2000)
    conversations.append({"role": "assistant", "text": "second reply"}, now=2050)
    conversations.archive(first["id"], now=3000)
    (tmp_path / "conversations" / "unreadable.json").write_text("not json", encoding="utf-8")

    rows = conversations.timed_turns()

    assert [(row["text"], row["ts"]) for row in rows] == [("first", 1000.0), ("second reply", 2050.0)]
    assert [row["role"] for row in rows] == ["user", "assistant"]


# ----- LocalChat.turn adds the record for a recall question only -----------------------

@pytest.fixture
def saved_chat(tmp_path, monkeypatch):
    monkeypatch.setattr(conversations, "DIR", tmp_path / "conversations")
    monkeypatch.setattr(local_chat, "HERE", tmp_path)          # no about_me.txt in these tests
    when = datetime.now().replace(hour=9, minute=30, second=0, microsecond=0).timestamp()
    conversations.append({"role": "user", "text": "we talked about the budget"}, now=when)
    conversations.append({"role": "assistant", "text": "the budget is 500"}, now=when + 60)


def test_a_recall_question_puts_the_saved_record_in_the_system_message(fake, saved_chat):
    local_chat.LocalChat().turn("what did we talk about this morning", "You are Friday.", GEMMA)

    system = fake.bodies[0][0]["messages"][0]["content"]
    assert system.startswith("You are Friday.")
    assert "Saved chat record" in system
    assert "You: we talked about the budget" in system


def test_a_hinglish_recall_question_puts_the_saved_record_in_the_system_message(fake, saved_chat):
    local_chat.LocalChat().turn("हमने कल क्या बात की थी", "You are Friday.", GEMMA, name="Friday")

    system = fake.bodies[0][0]["messages"][0]["content"]
    assert "Saved chat record" in system


def test_a_plain_question_gets_no_saved_record(fake, saved_chat):
    local_chat.LocalChat().turn("what time is it", "You are Friday.", GEMMA)

    system = fake.bodies[0][0]["messages"][0]["content"]
    assert "Saved chat record" not in system


# ----- found in review -----------------------------------------------------------
@pytest.mark.parametrize("text", [
    "मैं कह रहा था कल नहीं सुबह किस टॉपिक पे बात कर रहे थे",
    "not yesterday, what did we talk about this morning",
    "kal nahi aaj subah hum ne kya baat ki thi",
])
def test_a_refused_yesterday_is_not_yesterday(text):
    assert recall._day(text) == 0


@pytest.mark.parametrize("text", ["आजकल हम किस बारे में बात कर रहे हैं", "बात निकली थी, वो क्या थी"])
def test_kal_inside_another_word_is_not_yesterday(text):
    assert recall._day(text) != -1


@pytest.mark.parametrize("text", ["subah kya baat hui thi", "hum kis topic pe baat kar rahe the", "wo baat ki thi na"])
def test_typed_hinglish_asks_about_earlier_talk(text):
    assert recall.wants(text) is True


def test_a_range_ends_at_its_last_hour():
    """"Between 2 and 3" must not offer a 3:37 chat as the answer."""
    turns = [turn("user", "two-thirty", at(0, 14, 30)), turn("user", "three-thirty", at(0, 15, 37))]

    result = recall.block(turns, "what did we talk about between 2 and 3", at(0, 22))

    assert "two-thirty" in result and "three-thirty" not in result


def test_nothing_for_that_time_tells_the_model_to_say_so():
    turns = [turn("user", "three-thirty", at(0, 15, 37))]

    result = recall.block(turns, "what did we talk about between 2 and 3", at(0, 22))

    assert recall.NO_MATCH in result and "other times" in recall.NO_MATCH
    assert result.index(recall.NO_MATCH) < result.index("three-thirty")


def test_lines_say_today_and_yesterday_so_the_model_need_not_work_it_out():
    turns = [turn("user", "old", at(-3, 8)), turn("user", "y", at(-1, 23)), turn("user", "t", at(0, 5))]

    result = recall.block(turns, "what did I ask you earlier", NOW.timestamp())

    assert "[25 Dec 08:00] You: old" in result
    assert "[yesterday 23:00] You: y" in result and "[today 05:00] You: t" in result


def test_sign_in_greetings_are_left_out():
    turns = [dict(turn("assistant", "Good morning!", at(0, 6)), engine="greeting"), turn("user", "real", at(0, 7))]

    result = recall.block(turns, "what did we talk about this morning", NOW.timestamp())

    assert "real" in result and "Good morning!" not in result


@pytest.mark.parametrize("text, hours", [
    ("what did we talk about around 1 pm", (13, 14)),
    ("what did we talk about at 9 am", (9, 10)),
    ("आज 3 बजे क्या बात हुई थी", (15, 16)),
    ("aaj 11 baje kya baat hui", (11, 12)),
])
def test_a_single_time_selects_that_hour(text, hours):
    assert recall._hours(text) == hours


@pytest.mark.parametrize("text, names", [
    ("what did we talk about this morning", True),
    ("maine kal kya pucha tha", True),
    ("what did we talk about around 1 pm", True),
    ("what did I ask you earlier", False),
    ("क्या तुम चैट को नहीं रीड कर सकती", False),
])
def test_whether_a_question_names_a_time(text, names):
    assert recall.names_time(text) is names


@pytest.mark.parametrize("question, sent", [("what did we talk about this morning", False),
                                            ("what did I ask you earlier", True)])
def test_a_question_about_a_time_is_sent_without_the_untimed_recent_exchanges(fake, tmp_path, monkeypatch,  # noqa: F811
                                                                              question, sent):
    """The recent exchanges carry no times: the model offered one from tonight as this morning's talk."""
    monkeypatch.setattr(conversations, "DIR", tmp_path / "conversations")
    conversations.append({"role": "user", "text": "tonight-riddle", "engine": "local", "model": GEMMA})
    conversations.append({"role": "assistant", "text": "tonight-answer", "engine": "local", "model": GEMMA})

    local_chat.LocalChat().turn(question, "system", GEMMA)

    messages = fake.bodies[-1][0]["messages"]
    history = [m for m in messages[1:-1]]
    assert bool(history) is sent
    assert messages[-1]["content"] == question
