"""Pause words in the talk-over and the follow-up window: a pause cuts the speech and keeps the window open; "bas",
"chup", "thanks", "never mind" and "bye" still end as before. "no" pauses only when no question is open.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_pause_server.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import bargein   # noqa: E402
import conversations  # noqa: E402
import local_chat  # noqa: E402
import server    # noqa: E402
import settings  # noqa: E402
from test_listening import env, run   # noqa: F401,E402  (env is a fixture)
from test_google_server import ask   # noqa: E402

SPOKEN = "Here is what I found about the meeting notes from today"


def test_wait_or_sorry_over_the_reply_is_a_stop_that_cuts_it():
    assert bargein.classify("sorry", SPOKEN, False, False, in_reply=True) == "stop"
    assert bargein.classify("arey sorry ruko", SPOKEN, False, False, in_reply=True) == "stop"


def test_no_over_the_reply_pauses_when_no_question_is_open():
    assert bargein.classify("no", SPOKEN, False, False, in_reply=True) == "stop"


def test_no_over_the_reply_is_ignored_while_a_question_is_open():
    assert bargein.classify("no", SPOKEN, True, False, in_reply=True) == "ignore"


def test_closing_words_still_end_over_the_reply_as_before():
    # "bas" and "never mind" are stop phrases today (STOP_PHRASES): the same result as before
    assert bargein.classify("bas", SPOKEN, False, False, in_reply=True) == "stop"
    assert bargein.classify("never mind", SPOKEN, False, False, in_reply=True) == "stop"


def test_a_pause_in_the_follow_up_window_keeps_the_window_open(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "follow_up", lambda: True)
    reasons = []

    async def listen_again(why):
        reasons.append(why)
    monkeypatch.setattr(j, "_listen_again_in_window", listen_again)

    run(env, lambda: j._followup_heard("arey ruko", None))

    assert reasons == ["pause"]
    assert j.muted is False


def test_a_paused_private_reply_is_not_saved_again(env, monkeypatch):
    j = env.j
    saved = []
    monkeypatch.setattr(server.conversations, "append", lambda turn, **kw: saved.append(turn))
    j.pause_hold = True
    j._reply_private = True
    j._reply_question = "BEL ka haal"
    j._reply_taken = ["BEL 450"]
    j._reply_done = 1
    j._keep_pause()
    j._keep_interrupted(j.kept)
    assert saved == []


def test_a_private_reply_cut_mid_generation_is_not_continued(env):
    j = env.j
    j.pause_hold = True
    j._reply_private = True
    j._generation_cut = True
    j._reply_question = "BEL ka haal"
    j._keep_pause()
    assert j.kept.generation_cut is False


def test_an_ordinary_reply_cut_mid_generation_is_still_continued(env):
    j = env.j
    j.pause_hold = True
    j._reply_private = False
    j._generation_cut = True
    j._reply_question = "what time is it"
    j._keep_pause()
    assert j.kept.generation_cut is True


def test_a_paused_ordinary_reply_is_still_saved(env, monkeypatch):
    j = env.j
    saved = []
    monkeypatch.setattr(server.conversations, "append", lambda turn, **kw: saved.append(turn))
    j.pause_hold = True
    j._reply_private = False
    j._reply_question = "what time is it"
    j._reply_taken = ["It is noon"]
    j._reply_done = 1
    j._keep_pause()
    j._keep_interrupted(j.kept)
    assert [t["role"] for t in saved] == ["user", "assistant"]


def test_a_closing_word_in_the_window_still_closes_it(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "follow_up", lambda: True)
    reasons = []

    async def listen_again(why):
        reasons.append(why)
    monkeypatch.setattr(j, "_listen_again_in_window", listen_again)

    run(env, lambda: j._followup_heard("bas", None))

    assert "pause" not in reasons


# ---------------------------------------------------------------------------
# A dropped paused reply keeps only what was spoken
# ---------------------------------------------------------------------------
ONE, TWO, THREE = "Sentence one.", "Sentence two.", "Sentence three."
FULL = f"{ONE} {TWO} {THREE}"


def cut_speech(j, monkeypatch, cuts):
    """The replies are cut in turn: each entry is (spoken sentences, unspoken sentences) for one speech run, and None
    means the speech runs to the end. A cut leaves a pause, as the server does when the user says a pause word."""
    steps = list(cuts)

    def speak(text):
        step = steps.pop(0) if steps else None
        if step is None:
            return
        spoken, rest = step
        j._reply_taken = list(spoken) + list(rest)
        j._reply_done = len(spoken)
        j._unspoken = list(rest)
        j.pause_hold = True
    monkeypatch.setattr(j, "speak_reply", speak)
    monkeypatch.setattr(server.settings, "stream_replies", lambda: False)


def local_engine(monkeypatch, seen):
    """The Local engine answers FULL and stores its turn, as the real one does; seen records the stored turns it saw."""
    def ask_local(self, text, **kwargs):
        seen.append([t["text"] for t in conversations.current()["turns"]])
        conversations.exchange(text, FULL, "local", "m")
        return local_chat.Turn(reply=FULL), None
    monkeypatch.setattr(server.Friday, "_ask_local", ask_local)
    monkeypatch.setattr(server.intent, "pick", lambda *args, **kwargs: ("skipped", {}))   # no picker in these tests


def stored_turns():
    return [(t["role"], t["text"]) for t in conversations.current()["turns"]]


def test_a_paused_local_reply_dropped_by_a_chat_request_keeps_only_the_spoken_part(env, monkeypatch):
    j = env.j
    seen = []
    local_engine(monkeypatch, seen)
    cut_speech(j, monkeypatch, [([ONE], [TWO, THREE])])
    ask(env, "tell me about the history of tea")
    assert j.kept is not None and j.kept.stored is not None

    ask(env, "tell me about the history of coffee")

    assert stored_turns() == [("user", "tell me about the history of tea"), ("assistant", ONE),
                              ("user", "tell me about the history of coffee"), ("assistant", FULL)]
    assert seen[-1][-1] == ONE                             # the engine's context holds only the spoken part


def test_nothing_spoken_leaves_no_assistant_turn(env, monkeypatch):
    j = env.j
    local_engine(monkeypatch, [])
    cut_speech(j, monkeypatch, [([], [ONE, TWO, THREE])])
    ask(env, "tell me about the history of tea")

    ask(env, "tell me about the history of coffee")

    assert [role for role, _ in stored_turns()] == ["user", "user", "assistant"]


def test_a_paused_reply_dropped_by_a_command_is_shortened(env, monkeypatch):
    j = env.j
    local_engine(monkeypatch, [])
    cut_speech(j, monkeypatch, [([ONE], [TWO, THREE])])
    ask(env, "tell me about the history of tea")

    ask(env, "what time is it")

    turns = stored_turns()
    assert turns[:2] == [("user", "tell me about the history of tea"), ("assistant", ONE)]
    assert turns[2] == ("user", "what time is it")


def test_bas_drops_the_paused_reply_to_what_was_spoken(env, monkeypatch):
    j = env.j
    local_engine(monkeypatch, [])
    monkeypatch.setattr(server.settings, "follow_up", lambda: True)
    cut_speech(j, monkeypatch, [([ONE], [TWO, THREE])])
    ask(env, "tell me about the history of tea")

    async def listen_again(why):
        return None
    monkeypatch.setattr(j, "_listen_again_in_window", listen_again)
    run(env, lambda: j._followup_heard("bas", None))

    assert stored_turns() == [("user", "tell me about the history of tea"), ("assistant", ONE)]
    assert j.kept is None


def test_a_reply_resumed_to_the_end_stays_whole(env, monkeypatch):
    j = env.j
    local_engine(monkeypatch, [])
    cut_speech(j, monkeypatch, [([ONE], [TWO, THREE])])
    ask(env, "tell me about the history of tea")

    ask(env, "continue")

    assert stored_turns() == [("user", "tell me about the history of tea"), ("assistant", FULL)]


def test_a_reply_paused_twice_keeps_both_spoken_parts(env, monkeypatch):
    j = env.j
    local_engine(monkeypatch, [])
    cut_speech(j, monkeypatch, [([ONE], [TWO, THREE]), ([TWO], [THREE])])
    ask(env, "tell me about the history of tea")
    ask(env, "continue")                                   # the kept part is said again, and cut once more
    assert j.kept is not None and j.kept.heard == f"{ONE} {TWO}"

    ask(env, "what time is it")

    assert stored_turns()[:2] == [("user", "tell me about the history of tea"), ("assistant", f"{ONE} {TWO}")]


def test_a_paused_reply_dropped_by_a_new_conversation_is_shortened_in_the_old_one(env, monkeypatch):
    j = env.j
    local_engine(monkeypatch, [])
    cut_speech(j, monkeypatch, [([ONE], [TWO, THREE])])
    ask(env, "tell me about the history of tea")
    old = conversations.current()["id"]

    ask(env, "close the conversation")

    old_turns = [(t["role"], t["text"]) for t in conversations._load(conversations._path(old))["turns"]]
    assert old_turns == [("user", "tell me about the history of tea"), ("assistant", ONE)]
    assert all("close the conversation" not in text for _, text in stored_turns())   # nothing lands in the new one


def test_a_paused_reply_is_shortened_before_ask_claude_reads_the_history(env, monkeypatch):
    j = env.j
    local_engine(monkeypatch, [])
    cut_speech(j, monkeypatch, [([ONE], [TWO, THREE])])
    ask(env, "tell me about the history of tea")
    seen = []

    def prepare(question):
        seen.append(stored_turns())
        return "Send this to Claude?", None, None
    monkeypatch.setattr(j, "_prepare_claude_send", prepare)

    ask(env, "ask claude about the history of coffee")

    assert seen == [[("user", "tell me about the history of tea"), ("assistant", ONE)]]
