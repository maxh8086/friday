"""Step 2 of the pause: the user is finished after PAUSE_SILENCE_SECONDS of silence after their last words. Then the
kept part is spoken from where it stopped, and a reply the model had not finished is asked to continue. If the reply had
already ended, nothing is kept and the window closes as usual. Noise and Friday's own echo are not speech.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_pause_silence.py
"""

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import local_chat   # noqa: E402
import pause_words  # noqa: E402
import server       # noqa: E402
import settings     # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402  (env is a fixture)


def test_the_silence_is_three_seconds_after_the_last_words():
    assert pause_words.PAUSE_SILENCE_SECONDS == 3.0
    assert pause_words.silence_passed(100.0, 102.9) is False
    assert pause_words.silence_passed(100.0, 103.0) is True


def test_the_continue_request_has_the_request_and_what_was_said():
    prompt = pause_words.continue_prompt("tell me about the meeting", "The meeting was at ten.")
    assert "tell me about the meeting" in prompt
    assert "The meeting was at ten." in prompt


def _paused(j, kept_sentences, generation_cut=False, words_ago=3.5):
    j.pause_hold = True
    j.kept = pause_words.Kept(kept_sentences, generation_cut, "tell me about the meeting", spoken="Start.")
    j._words_at = time.monotonic() - words_ago
    j.last_speech_at = 0.0
    j.busy = False


def test_silence_after_the_pause_says_the_kept_part(env, monkeypatch):
    j = env.j
    spoken = []
    monkeypatch.setattr(settings, "follow_up", lambda: False)
    monkeypatch.setattr(j, "speak_reply", lambda text: spoken.append(text))
    _paused(j, ["The rest of the answer.", "And the end."])

    run(env, lambda: j._resume_after_pause())

    assert spoken == ["The rest of the answer. And the end."]
    assert j.pause_hold is False
    assert j.kept is None


def test_no_resume_before_the_silence_is_long_enough(env, monkeypatch):
    j = env.j
    called = []

    async def resume():
        called.append(True)
    monkeypatch.setattr(j, "_resume_after_pause", resume)
    _paused(j, ["Left."], words_ago=1.0)

    run(env, lambda: j._pause_check())

    assert called == []


def test_speech_heard_recently_counts_as_talking(env, monkeypatch):
    j = env.j
    called = []

    async def resume():
        called.append(True)
    monkeypatch.setattr(j, "_resume_after_pause", resume)
    _paused(j, ["Left."], words_ago=10.0)
    j.last_speech_at = time.monotonic() - 1.0          # noise or the user's voice a second ago

    run(env, lambda: j._pause_check())

    assert called == []


def test_nothing_kept_after_the_reply_ended_closes_as_usual(env, monkeypatch):
    j = env.j
    spoken = []
    monkeypatch.setattr(j, "speak_reply", lambda text: spoken.append(text))
    _paused(j, [], generation_cut=False)

    run(env, lambda: j._resume_after_pause())

    assert spoken == []
    assert j.pause_hold is False


def test_an_unfinished_reply_is_continued_by_the_engine(env, monkeypatch):
    j = env.j
    spoken, asked = [], []
    monkeypatch.setattr(settings, "follow_up", lambda: False)
    monkeypatch.setattr(j, "speak_reply", lambda text: spoken.append(text))
    monkeypatch.setattr(j, "_context_for", lambda text, chat=False, **kw: "")

    def local(text, pending=None, approved=False, on_sentence=None, cancel=None, local_first=False):
        asked.append(text)                       # the continuation goes to the local model first
        return local_chat.Turn(reply="This is the continuation."), None
    monkeypatch.setattr(j, "_ask_local", local)
    _paused(j, ["Left."], generation_cut=True)

    run(env, lambda: j._resume_after_pause())

    assert spoken == ["Left.", "This is the continuation."]
    assert "tell me about the meeting" in asked[0]
