"""Step 3 of the pause: words said while paused. "continue" (pause_words.is_resume) resumes at once with no model call.
Anything else takes the normal local path (fixed phrases, then the intent picker with resume_reply offered only while
paused). Otherwise the selected engine gets the words with the earlier exchange and a note that Friday was interrupted;
the paused reply is dropped, and the interrupted turn is saved to the conversation.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_pause_resume_words.py
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import intent          # noqa: E402
import local_chat as lc  # noqa: E402
import pause_words     # noqa: E402
import server          # noqa: E402
import settings        # noqa: E402
from test_listening import env, run, TIMEOUT   # noqa: F401,E402  (env is a fixture)


def _paused(j, sentences, generation_cut=False):
    j.pause_hold = True
    j.kept = pause_words.Kept(sentences, generation_cut, "tell me about the meeting", spoken="The meeting was at ten.")


def test_the_note_tells_the_engine_the_reply_was_dropped():
    text = pause_words.interrupted_text("what about lunch")
    assert pause_words.INTERRUPTED_NOTE in text
    assert text.endswith("what about lunch")


def test_the_picker_offers_resume_reply_only_while_paused(monkeypatch):
    offered = []

    def call(path, body, timeout=0):
        offered.append([tool["function"]["name"] for tool in body["tools"]])
        return {}
    monkeypatch.setattr(intent, "model_ready", lambda: True)
    monkeypatch.setattr(intent.llama, "call", call)
    monkeypatch.setattr(intent.llama, "reply", lambda answer: {"tool_calls": [
        {"function": {"name": "resume_reply", "arguments": {}}}]})

    assert intent._pick("go on with the rest", None, True) == ("resume_reply", {})   # the real picker (no_picker stubs pick)
    assert intent._pick("go on with the rest", None, False) == ("none", {})
    assert "resume_reply" in offered[0]
    assert "resume_reply" not in offered[1]


def test_continue_while_paused_says_the_kept_part_with_no_model_call(env, monkeypatch):
    j = env.j
    spoken = []
    monkeypatch.setattr(j, "speak_reply", lambda text: spoken.append(text))
    monkeypatch.setattr(j, "_ask_claude", lambda *a, **k: (_ for _ in ()).throw(AssertionError("model called")))
    monkeypatch.setattr(j, "_ask_local", lambda *a, **k: (_ for _ in ()).throw(AssertionError("model called")))
    monkeypatch.setattr(settings, "follow_up", lambda: False)
    _paused(j, ["The rest of it."], generation_cut=False)

    run(env, lambda: asyncio.wait_for(j.handle("continue", source="voice"), TIMEOUT))

    assert spoken == ["The rest of it."]
    assert j.pause_hold is False


def test_continue_of_a_cut_reply_says_the_kept_part_then_the_engine_continues(env, monkeypatch):
    j = env.j
    spoken, asked, saved = [], [], []
    monkeypatch.setattr(j, "speak_reply", lambda text: spoken.append(text))
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    monkeypatch.setattr(settings, "follow_up", lambda: False)
    monkeypatch.setattr(j, "_context_for", lambda text, chat=False, **kw: "")
    monkeypatch.setattr(server.conversations, "append", lambda turn, **kw: saved.append((turn["role"], turn["text"])))

    def local(text, pending=None, approved=False, on_sentence=None, cancel=None, local_first=False):
        asked.append(text)
        return lc.Turn(reply="And then the end."), None
    monkeypatch.setattr(j, "_ask_local", local)
    _paused(j, ["The rest of it."], generation_cut=True)

    run(env, lambda: asyncio.wait_for(j.handle("continue", source="voice"), TIMEOUT))

    assert spoken == ["The rest of it.", "And then the end."]
    assert "tell me about the meeting" in asked[0]
    assert saved == [("assistant", "And then the end.")]   # the instruction is not stored, only Friday's words


def test_one_word_continue_in_the_window_is_not_noise(env, monkeypatch):
    j = env.j
    spoken = []
    monkeypatch.setattr(j, "speak_reply", lambda text: spoken.append(text))
    monkeypatch.setattr(settings, "follow_up", lambda: False)
    _paused(j, ["Left."])

    run(env, lambda: asyncio.wait_for(j._followup_heard("continue", None), TIMEOUT))

    assert spoken == ["Left."]


def test_other_words_drop_the_paused_reply_and_the_engine_gets_the_note(env, monkeypatch):
    j = env.j
    spoken, asked, saved = [], [], []
    monkeypatch.setattr(settings, "engine", lambda: "claude")
    monkeypatch.setattr(settings, "stream_replies", lambda: False)
    monkeypatch.setattr(settings, "understand_wordings", lambda: True)
    monkeypatch.setattr(j, "speak_reply", lambda text: spoken.append(text))
    monkeypatch.setattr(j, "_context_for", lambda text, chat=False, **kw: "")
    monkeypatch.setattr(server.intent, "pick", lambda text, now=None, resume=False: ("none", {}))
    monkeypatch.setattr(server.conversations, "append", lambda turn, **kw: saved.append((turn["role"], turn["text"])))

    def local(text, pending=None, approved=False, on_sentence=None, cancel=None, local_first=False):
        asked.append(text)                       # local first: the note goes to the local model, not to a cloud engine
        return lc.Turn(reply="Lunch is at one."), None
    monkeypatch.setattr(j, "_ask_local", local)
    _paused(j, ["Left."])

    run(env, lambda: asyncio.wait_for(j.handle("what about lunch", source="voice"), TIMEOUT))

    assert pause_words.INTERRUPTED_NOTE in asked[0]
    assert asked[0].endswith("what about lunch")
    assert ("user", "tell me about the meeting") in saved
    assert ("assistant", "The meeting was at ten.") in saved
    assert not any(pause_words.INTERRUPTED_NOTE in text for _, text in saved)   # the note is never stored
    assert ("user", "what about lunch") in saved
    assert "Left." not in spoken
    assert j.pause_hold is False
