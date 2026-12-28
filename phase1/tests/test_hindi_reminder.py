"""
The Hindi reminder (hindi.reminder, still used by brain.py for Claude) and the Hinglish path of LocalChat.turn:
a Devanagari system prompt, the bare question, the history cleaned of romanised replies, and a repair call
for a reply that comes back romanised. Fake Ollama only.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hindi_reminder.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import hindi        # noqa: E402
import conversations   # noqa: E402
import local_chat   # noqa: E402

GEMMA = "m"


class Ollama:
    def __init__(self, replies):
        self.replies = list(replies)
        self.bodies = []

    def __call__(self, path, body=None, timeout=10):
        if path in ("/models/load", "/models/unload"):
            return {}
        self.bodies.append(body)
        return {"choices": [{"message": self.replies.pop(0)}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}


def say(text):
    return {"role": "assistant", "content": text}


@pytest.fixture
def ollama(monkeypatch, tmp_path):
    monkeypatch.setattr(local_chat, "HISTORY_FILE", tmp_path / "h.json")
    monkeypatch.setattr(local_chat, "HERE", tmp_path)          # no about_me.txt: the prompt is the fixed one

    def install(replies):
        fake = Ollama(replies)
        monkeypatch.setattr(local_chat, "request", fake)
        return fake
    return install


# -- detector (brain.py) ---------------------------------------------------------

@pytest.mark.parametrize("text", [
    "आज मौसम कैसा है",
    "Tell me in हिंदी please",
    "Tell me in Hindi",
    "what is this, HINGLISH style",
    "kya haal hai",
    "aap kaise ho, batao",
    "mujhe samjhao nahi samjha",
])
def test_hindi_request_gets_the_note(text):
    assert hindi.reminder(text) == hindi.NOTE


def test_devanagari_in_the_previous_reply_gets_the_note():
    assert hindi.reminder("ok", "यह ठीक है") == hindi.NOTE


def test_romanised_hindi_in_the_previous_reply_gets_the_note():
    assert hindi.reminder("and then?", "Haan, yeh kya hai, batao aap") == hindi.NOTE


@pytest.mark.parametrize("text", [
    "use the main menu to help me",
    "what is sklearn",
    "hai",
    "kya",
    "",
    "Set a timer for ten minutes",
])
def test_english_and_single_hindi_like_word_get_no_note(text):
    assert hindi.reminder(text) == ""


def test_one_romanised_hindi_word_alone_is_not_enough():
    assert hindi.reminder("hai, what is the weather") == ""


def test_in_english_turns_the_note_off_even_after_a_hindi_reply():
    assert hindi.reminder("answer in English please", "आज मौसम साफ़ है") == ""
    assert hindi.reminder("In English, kya hai?", "kya hai batao") == ""


def test_none_inputs_are_safe():
    assert hindi.reminder(None) == ""
    assert hindi.reminder("hello", None) == ""


# -- LocalChat: Hinglish turns ----------------------------------------------------

def test_a_hindi_question_is_sent_bare_and_the_system_prompt_is_the_hinglish_one(ollama):
    fake = ollama([say("आज मौसम साफ़ है।")])
    local_chat.LocalChat().turn("आज मौसम कैसा है?", "sys", GEMMA)

    body = fake.bodies[0]
    assert body["messages"][-1] == {"role": "user", "content": "आज मौसम कैसा है?"}
    system = body["messages"][0]["content"]
    assert system.startswith(hindi.HINGLISH_PROMPT.format(name="Friday"))
    assert system.endswith(hindi.HINGLISH_RULES)
    saved = conversations.current()["turns"]
    assert saved[0]["role"] == "user" and saved[0]["text"] == "आज मौसम कैसा है?"


def test_a_short_follow_up_after_a_hindi_reply_gets_the_hinglish_rules(ollama):
    fake = ollama([say("यह ठीक है।"), say("ठीक है।")])
    chat = local_chat.LocalChat()
    chat.turn("hello", "sys", GEMMA)
    chat.turn("and now?", "sys", GEMMA)

    assert fake.bodies[0]["messages"][0]["content"] == "sys\n\n" + local_chat.LIMITS
    assert fake.bodies[1]["messages"][0]["content"].endswith(hindi.HINGLISH_RULES)
    assert fake.bodies[1]["messages"][-1] == {"role": "user", "content": "and now?"}


def test_a_romanised_reply_is_dropped_from_the_history_so_the_model_does_not_copy_it(ollama):
    newer = hindi.RECENT_EXCHANGES
    fake = ollama([say("kya haal hai batao aap")] + [say("ठीक है।")] * (newer + 1))
    chat = local_chat.LocalChat()
    chat.turn("hello", "sys", GEMMA)
    for number in range(newer):
        chat.turn(f"and {number}?", "sys", GEMMA)
    chat.turn("फिर?", "sys", GEMMA)

    sent = [m["content"] for m in fake.bodies[-1]["messages"][1:]]
    assert "hello" not in sent and "kya haal hai batao aap" not in sent
    assert sent[0] == "and 0?" and sent[-1] == "फिर?"


def test_a_romanised_hinglish_reply_is_rewritten_in_devanagari(ollama):
    fake = ollama([say("mausam saaf hai."), say("मौसम साफ़ है।")])
    turn = local_chat.LocalChat().turn("आज मौसम कैसा है?", "sys", GEMMA)

    assert turn.reply == "मौसम साफ़ है."
    assert fake.bodies[1]["messages"] == [{"role": "user", "content": hindi.REWRITE + "mausam saaf hai."}]
    assert fake.bodies[1]["temperature"] == 0
    assert conversations.current()["turns"][1]["text"] == "मौसम साफ़ है."


def test_a_failed_rewrite_keeps_the_original_reply(monkeypatch):
    replies = [say("mausam saaf hai.")]

    def request(path, body=None, timeout=10):
        if path in ("/models/load", "/models/unload"):
            return {}
        if not replies:
            raise local_chat.LocalError("Ollama took too long to answer.")
        return {"choices": [{"message": replies.pop(0)}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
    monkeypatch.setattr(local_chat, "request", request)

    assert local_chat.LocalChat().turn("आज मौसम कैसा है?", "sys", GEMMA).reply == "mausam saaf hai."


def test_an_english_question_sends_the_plain_system_prompt_and_the_question(ollama):
    fake = ollama([say("Sunny.")])
    local_chat.LocalChat().turn("what is the weather", "sys", GEMMA)

    assert fake.bodies[0]["messages"][0]["content"] == "sys\n\n" + local_chat.LIMITS
    assert fake.bodies[0]["messages"][-1]["content"] == "what is the weather"
