"""Learning from Chrome searches in the running Friday (browsing plan, task 5): the loop asks about a topic only when
private items are open, Friday is idle, not muted or paused and no other question is open. A word answers the
question; the phrases and the Settings calls are private and never logged; a memory answer that uses a learned topic
marks its turns browsed. Chrome, the local model and the private gate are faked: nothing here reads a real Chrome
folder or reaches a model."""

import asyncio
import logging
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import browsing_history  # noqa: E402
import browsing_learn    # noqa: E402
import websearch        # noqa: E402
import conversations     # noqa: E402
import kb_store         # noqa: E402
import private_items    # noqa: E402
import server           # noqa: E402
import settings         # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402
from test_google_server import ask, friday_lines   # noqa: F401,E402

DAY = 86400
ASK_LINE = "You have been looking into {name}. Do you know it now, or still learning?"


@pytest.fixture
def browsing(env, tmp_path, monkeypatch):
    """A private gate the test controls, a temporary store and a temporary Chrome folder. run, next_question and
    forget_all are counted, not executed, unless a test lets them run."""
    monkeypatch.setattr(kb_store, "PATH", tmp_path / "memory.db")
    (tmp_path / "User Data").mkdir()
    monkeypatch.setattr(browsing_history, "USER_DATA", tmp_path / "User Data")
    state = {"open": True, "result": "verified", "unlocks": [], "next": None, "next_calls": 0,
             "runs": 0, "forgets": 0}
    monkeypatch.setattr(private_items.GATE, "unlocked", lambda: state["open"])

    def fake_unlock(prompt):
        state["unlocks"].append(prompt)
        if state["result"] == "verified":
            state["open"] = True
        return state["result"]

    def fake_next(today):
        state["next_calls"] += 1
        return state["next"]

    def fake_run(now, ask=None):
        state["runs"] += 1
        return 0

    def fake_forget():
        state["forgets"] += 1
        return 0

    monkeypatch.setattr(private_items.GATE, "unlock", fake_unlock)
    monkeypatch.setattr(browsing_learn, "next_question", fake_next)
    monkeypatch.setattr(browsing_learn, "run", fake_run)
    monkeypatch.setattr(browsing_learn, "forget_all", fake_forget)
    return state


def learn_on(**extra):
    settings.save_browsing(on=True, chrome_profile="Default", **extra)


def seed(name="Kubernetes", state="waiting"):
    now = time.time()
    kb_store.browse_count(name, [now - 2 * DAY, now])
    kb_store.browse_set(name, state)


def open_browsing(env, name):
    return env.j.asks.open(env.j._with_print({"text": ASK_LINE.format(name=name), "kind": "browsing", "query": "",
                                              "context": "", "pending": None, "name": name}))


def names(state):
    return [t.name for t in kb_store.browse_topics(state)]


# ----- the loop ------------------------------------------------------------------------------------------------------

def test_loop_does_nothing_while_off(env, browsing):
    run(env, lambda: env.j._browsing_tick())
    assert browsing["runs"] == 0
    assert browsing["next_calls"] == 0
    assert env.j.asks.current() is None
    assert settings.browsing()["on"] is False


def test_question_waits_while_locked_or_muted(env, browsing):
    learn_on(mode="ask")
    browsing["next"] = "Kubernetes"
    browsing["open"] = False
    browsing["result"] = "cancelled"
    run(env, lambda: env.j._browsing_tick())
    assert browsing["next_calls"] == 0                   # nothing is counted as asked while locked
    assert env.j.asks.current() is None
    assert friday_lines(env) == []

    browsing["open"] = True
    env.j.muted = True
    run(env, lambda: env.j._browsing_tick())
    assert browsing["next_calls"] == 0
    assert friday_lines(env) == []

    env.j.muted = False
    run(env, lambda: env.j._browsing_tick())
    assert browsing["next_calls"] == 1
    assert friday_lines(env)[-1] == ASK_LINE.format(name="Kubernetes")
    assert env.j.asks.current()["kind"] == "browsing"


def test_loop_errors_keep_running(env, browsing, monkeypatch, caplog):
    def broken(now, ask=None):
        raise ValueError("secret words")
    monkeypatch.setattr(browsing_learn, "run", broken)
    learn_on(mode="ask")
    monkeypatch.setattr(browsing_learn, "due", lambda now: True)
    caplog.set_level(logging.INFO)
    run(env, lambda: env.j._browsing_tick())               # must not raise
    assert "secret words" not in caplog.text
    assert "ValueError" in caplog.text


# ----- the answer words ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("word, reply, state", [
    ("I know it", "Saved: you know Kubernetes.", "known"),
    ("still learning", "Saved: you're still learning Kubernetes.", "learning"),
    ("forget it", "Okay, I've dropped Kubernetes.", "dropped"),
])
def test_answer_words_update_the_fact(env, browsing, word, reply, state):
    learn_on(mode="ask")
    seed()
    open_browsing(env, "Kubernetes")
    ask(env, word)
    assert friday_lines(env)[-1] == reply
    assert names(state) == ["Kubernetes"]
    assert env.j.asks.current() is None


def test_locked_answer_saves_nothing(env, browsing):
    learn_on(mode="ask")
    seed()
    open_browsing(env, "Kubernetes")
    browsing["open"] = False
    browsing["result"] = "cancelled"
    ask(env, "I know it")
    assert friday_lines(env)[-1] == "Private items are locked, so I didn't save that."
    assert names("waiting") == ["Kubernetes"]
    assert names("known") == []


def test_plain_yes_does_not_answer_the_question(env, browsing):
    learn_on(mode="ask")
    seed()
    open_browsing(env, "Kubernetes")
    ask(env, "yes")
    assert "Saved" not in friday_lines(env)[-1]
    assert names("waiting") == ["Kubernetes"]


# ----- the phrases (whole sentences, private, not logged) ------------------------------------------------------------

def test_phrases(env, browsing):
    learn_on(mode="ask")
    ask(env, "pause browsing learning")
    assert settings.browsing()["paused"] is True
    ask(env, "resume browsing learning")
    assert settings.browsing()["paused"] is False

    seed()
    ask(env, "what have you learned from browsing")
    assert "Kubernetes" in friday_lines(env)[-1]

    browsing["open"] = False
    browsing["result"] = "cancelled"
    ask(env, "what have you learned from browsing")
    assert "Kubernetes" not in friday_lines(env)[-1]       # the summary needs private items open

    ask(env, "forget what you learned from browsing")
    assert browsing["forgets"] == 1
    assert friday_lines(env)[-1] == "I've forgotten what I learned from browsing."


def test_pause_says_off_when_browsing_is_off(env, browsing):
    ask(env, "pause browsing learning")
    assert friday_lines(env)[-1] == "Learning from browsing is off. Turn it on in Settings."
    assert settings.browsing()["paused"] is False


def test_command_turns_are_private_and_not_logged(env, browsing, monkeypatch):
    stored, logged = [], []
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: stored.append(turn))
    monkeypatch.setattr(server.Friday, "log", lambda self, *a, **k: logged.append(a))
    learn_on(mode="ask")
    ask(env, "forget what you learned from browsing")
    assert stored and all(turn.get("private") is True for turn in stored)
    assert logged == []


# ----- settings ------------------------------------------------------------------------------------------------------

def test_settings_round_trip_and_default_off(env, browsing):
    assert settings.browsing()["on"] is False
    message = env.j.browsing_save({"on": True})
    assert message["error"] == "Choose a Chrome profile first."
    assert settings.browsing()["on"] is False

    message = env.j.browsing_save({"on": True, "chrome_profile": "Default", "mode": "auto", "paused": False,
                                   "skip_sites": ["bank.example.com"]})
    assert message["type"] == "browsing"
    assert message["on"] is True and message["chrome_profile"] == "Default" and message["mode"] == "auto"
    assert message["skip_sites"] == ["bank.example.com"] and message["work"] is False
    assert "error" not in message

    message = env.j.browsing_save({"mode": "sideways"})
    assert "error" in message and message["type"] == "browsing"

    seed()
    message = env.j.browsing_forget()
    assert message["type"] == "browsing" and browsing["forgets"] == 1


def test_browsing_message_and_save_support_multi_browser_profiles(env, browsing, tmp_path, monkeypatch):
    import json
    chrome_default = browsing_history.USER_DATA / "Default"
    chrome_default.mkdir(parents=True, exist_ok=True)
    (chrome_default / "History").write_bytes(b"")
    (browsing_history.USER_DATA / "Local State").write_text(
        json.dumps({"profile": {"info_cache": {"Default": {"name": "Vaibhav"}}}}), encoding="utf-8")

    edge_p1 = browsing_history.EDGE_USER_DATA / "Profile 1"
    edge_p1.mkdir(parents=True, exist_ok=True)
    (edge_p1 / "History").write_bytes(b"")

    msg = env.j.browsing_message()
    assert msg["profiles"] == ["Default"]
    assert msg["profile_choices"] == [
        {"id": "chrome:Default", "browser": "Chrome", "folder": "Default",
         "name": "Vaibhav", "label": "Chrome \u2014 Vaibhav (Default)"},
        {"id": "edge:Profile 1", "browser": "Edge", "folder": "Profile 1",
         "name": "Profile 1", "label": "Edge \u2014 Profile 1"},
    ]
    assert msg["chrome_profiles"] == []

    err = env.j.browsing_save({"on": True, "chrome_profiles": []})
    assert err["error"] == "Choose a Chrome profile first."

    saved = env.j.browsing_save({"on": True, "chrome_profiles": ["chrome:Default", "edge:Profile 1"]})
    assert "error" not in saved
    assert saved["chrome_profiles"] == ["chrome:Default", "edge:Profile 1"]
    assert saved["chrome_profile"] == "chrome:Default"


# ----- a memory answer that uses a learned topic ---------------------------------------------------------------------

def test_memory_answer_with_a_learned_topic_marks_the_turns_browsed(env, browsing, monkeypatch):
    stored = []
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: stored.append(turn))
    learn_on(mode="ask")
    kb_store.remember({"subject": {"name": "You", "type": "Person", "other_names": []}, "link": "note",
                       "object": {"name": "Kubernetes", "type": "Topic", "other_names": []}},
                      "You know Kubernetes.", source_kind="browsing", private=True)
    ask(env, "what do you know about Kubernetes")
    assert stored, "the memory answer stored its turns"
    assert all(turn.get("private") is True and turn.get("browsed") is True for turn in stored)


def test_an_unanswered_question_expires(env, browsing, monkeypatch):
    """Left unanswered, the question closes after the usual time, so it does not block later questions."""
    monkeypatch.setattr(websearch, "ANSWER_SECONDS", 0.05)
    learn_on(mode="ask")
    browsing["next"] = "Kubernetes"

    async def tick_then_wait():
        await env.j._browsing_tick()
        assert env.j.asks.current()["kind"] == "browsing"
        await asyncio.sleep(0.3)

    run(env, tick_then_wait)
    assert env.j.asks.current() is None


# ----- the fixes found in review ---------------------------------------------------------------------------------------

def test_browsing_turns_are_stored_browsed(env, browsing, monkeypatch):
    stored = []
    monkeypatch.setattr(conversations, "append", lambda turn, **kwargs: stored.append(turn))
    learn_on(mode="ask")
    seed()
    ask(env, "what have you learned from browsing")
    assert len(stored) == 2 and all(t.get("private") and t.get("browsed") for t in stored)

    stored.clear()
    open_browsing(env, "Kubernetes")
    ask(env, "I know it")
    assert len(stored) == 2 and all(t.get("private") and t.get("browsed") for t in stored)


def test_question_expires_even_when_speaking_fails(env, browsing, monkeypatch):
    monkeypatch.setattr(websearch, "ANSWER_SECONDS", 0.05)
    learn_on(mode="ask")
    browsing["next"] = "Kubernetes"

    async def broken_say(text, hindi, ask_id=None):
        raise RuntimeError("speaker down")

    monkeypatch.setattr(env.j, "_say_private", broken_say)

    async def tick_then_wait():
        await env.j._browsing_tick()
        assert env.j.asks.current()["kind"] == "browsing"
        await asyncio.sleep(0.3)

    run(env, tick_then_wait)
    assert env.j.asks.current() is None


def test_question_opened_during_the_pick_is_not_replaced(env, browsing, monkeypatch):
    learn_on(mode="ask")
    seed()

    def pick_while_another_opens(today):
        env.j.asks.open(env.j._with_print({"text": "Other question?", "kind": "other", "query": "", "context": "",
                                           "pending": None}))
        return "Kubernetes"

    monkeypatch.setattr(browsing_learn, "next_question", pick_while_another_opens)
    run(env, lambda: env.j._browsing_tick())
    assert env.j.asks.current()["text"] == "Other question?"
    assert friday_lines(env) == []
    assert kb_store.browse_topics("waiting")[0].asked_day in ("", None)
