"""Step 1 of the pause: a pause word over a reply stops the sound at once, cancels the reply being written, keeps the
unspoken part, and nothing is spoken while the user talks (announcements included). A late result from an engine that
cannot be cancelled is discarded, never spoken.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_pause_cut.py
"""

import asyncio
import sys
from pathlib import Path

import numpy as np

import local_chat as lc

sys.path.insert(0, str(Path(__file__).parent.parent))
import pause_words  # noqa: E402
import server       # noqa: E402
import settings     # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402  (env is a fixture)


def test_kept_holds_the_unspoken_sentences_and_the_cause():
    kept = pause_words.Kept(["Two.", "Three."], generation_cut=True, question="tell me")
    assert kept.sentences == ["Two.", "Three."]
    assert kept.generation_cut is True
    assert kept.question == "tell me"
    assert pause_words.Kept().sentences == []


def test_a_pause_over_a_reply_being_written_cancels_it_and_holds(env):
    j = env.j
    stream = server.ReplyStream(j)              # not started: only its cancel flag is checked here
    j.reply_stream = stream
    j.reply_open = True
    epoch = j.pause_epoch

    j._cut_reply(window=True, pause=True)

    assert stream.cancel.is_set()
    assert j.stop_speaking is True
    assert j.window_wanted is True
    assert j.pause_hold is True
    assert j.pause_epoch == epoch + 1


def test_a_pause_after_the_reply_ended_does_not_hold(env):
    j = env.j
    j.reply_open = False
    j._cut_reply(window=True, pause=True)
    assert j.pause_hold is False


def test_a_talk_over_without_pause_does_not_hold(env):
    j = env.j
    j.reply_open = True
    j._cut_reply(window=False)
    assert j.pause_hold is False
    assert j.pause_epoch == 0


def test_nothing_is_spoken_while_the_pause_holds_and_the_rest_is_kept(env, monkeypatch):
    j = env.j
    played = []
    monkeypatch.setattr(j, "_play_sentence", lambda samples, rate: played.append(samples) or True)
    j.pause_hold = True
    j.kept = None

    run(env, lambda: asyncio.to_thread(j._speak_run, server._taker(["One.", "Two."]), None, lambda: ["One.", "Two."]))

    assert played == []
    assert j._unspoken == ["One.", "Two."]


def test_a_cut_mid_sentence_keeps_that_sentence_and_the_rest(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "sentence_pause", lambda: 0.0)
    monkeypatch.setattr(j, "_make_sentence", lambda sentence: (np.zeros(8, dtype=np.float32), 8))
    calls = []

    def play(samples, rate):
        calls.append(len(calls))
        if len(calls) == 1:
            return True                          # "One." spoken in full
        j.pause_hold = True                      # the user says "wait" over "Two."
        j.stop_speaking = True
        return False
    monkeypatch.setattr(j, "_play_sentence", play)

    # "Three." was taken ahead, so it is not left over from the queue
    run(env, lambda: asyncio.to_thread(j._speak_run, server._taker(["One.", "Two.", "Three."]), None, lambda: []))

    assert len(calls) == 2
    assert j._unspoken == ["Two.", "Three."]


def test_a_late_result_from_an_engine_that_cannot_be_cancelled_is_discarded(env, monkeypatch):
    j = env.j
    spoken = []
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    monkeypatch.setattr(settings, "stream_replies", lambda: False)
    monkeypatch.setattr(j, "speak_reply", lambda text: spoken.append(text))

    def slow_local(text, pending=None, approved=False, on_sentence=None, cancel=None, local_first=False):
        j._cut_reply(window=True, pause=True)    # the user says "wait" while the model is still answering
        return lc.Turn(reply="Here is the long answer about the meeting."), None
    monkeypatch.setattr(j, "_ask_local", slow_local)
    monkeypatch.setattr(j, "_context_for", lambda text, chat=False, **kw: "")

    run(env, lambda: asyncio.wait_for(j.handle("tell me about the meeting", source="typed"), TIMEOUT))

    assert spoken == []
    assert j.pause_hold is True
    assert j.kept is not None and j.kept.generation_cut is True
    assert j.kept.sentences == []
