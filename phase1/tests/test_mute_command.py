"""Mute by voice: "mute yourself" (and Hindi or Hinglish forms) mutes Friday with one fixed line and no model. When no
fixed phrase matches, the picker (intent.py) may choose mute_microphone or lock_private_items for a loosely worded
request. Only the HUD Mute button unmutes.

The picker is tested with a fake llama-server (no network). The server tests use the env fixture from test_listening.py;
no microphone, Ollama or Whisper is used.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_mute_command.py
"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import bargein        # noqa: E402
import hindi          # noqa: E402
import intent         # noqa: E402
import llama          # noqa: E402
import mute_command   # noqa: E402
import private_items  # noqa: E402
import server         # noqa: E402
import settings       # noqa: E402
from test_listening import env, run   # noqa: F401,E402  (env is a fixture)
from test_intent import chat          # noqa: E402

REAL_PICK = intent.pick   # conftest replaces intent.pick with a "skipped" fake; these tests use the real one
MODEL = settings.DEFAULT_LOCAL_MODEL


# ---- the phrases -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text, hindi", [
    ("mute", False),
    ("mute yourself", False),
    ("go on mute", False),
    ("Mute yourself.", False),
    ("Friday, mute yourself", False),
    ("hey Friday go on mute", False),
    ("mute karo", True),
    ("mute ho jao", True),
    ("म्यूट हो जाओ", True),
    ("फ्राइडे म्यूट हो जाओ", True),
    ("apna mic band karo", True),
    ("mic band kar do", True),
    ("sunna band karo", True),
    ("अपना माइक बंद करो", True),
    ("सुनना बंद करो", True),
])
def test_whole_sentences_mute(text, hindi):
    assert mute_command.phrase(text) is hindi


@pytest.mark.parametrize("text", [
    "how do I mute yourself in Teams",
    "unmute",
    "unmute yourself",
    "stop",
    "wait",
    "chup",
    "mute the TV",
    "please mute my phone for the meeting",
    "",
    None,
])
def test_other_sentences_do_not_mute(text):
    assert mute_command.phrase(text) is None


def test_the_reply_lines_are_short_and_do_not_name_friday():
    assert mute_command.reply(False) == "Muted. Use the Mute button to unmute me."
    assert mute_command.reply(True) == mute_command.LINE_HI
    assert "friday" not in mute_command.LINE_EN.lower()
    assert "फ्राइडे" not in mute_command.LINE_HI
    assert "म्यूट बटन" in mute_command.LINE_HI


# ---- talk-over and follow-up ------------------------------------------------------------------------------------
def test_mute_said_over_the_reply_is_a_request_not_noise():
    spoken = "Here is what I found about the meeting notes from today"
    assert bargein.classify("mute yourself", spoken, False, False, in_reply=True) == "request"
    assert bargein.classify("ruko", spoken, False, False, in_reply=True) == "stop"
    assert bargein.classify("how do I mute yourself in Teams", spoken, False, False, in_reply=True) == "ignore"


def test_mute_as_a_follow_up_is_not_dropped_as_one_word_noise(env):
    j = env.j
    run(env, lambda: j._followup_heard("mute", None))

    assert j.muted is True
    assert j.stream is None


# ---- the fast path, through handle -------------------------------------------------------------------------------
def _said(env):
    return json.dumps(env.sent, ensure_ascii=False)


def _no_model(monkeypatch, j):
    def refused(*args, **kwargs):
        raise AssertionError("a fixed mute line must not call the model")
    monkeypatch.setattr(j, "_ask_local", refused)
    monkeypatch.setattr(intent, "pick", lambda text, now=None: (_ for _ in ()).throw(AssertionError("no picker")))


def test_mute_yourself_mutes_with_the_line_and_no_model_or_window(env, monkeypatch):
    j = env.j
    _no_model(monkeypatch, j)

    run(env, lambda: j.handle("mute yourself", source="voice"))

    assert j.muted is True
    assert {"type": "mute", "muted": True} in env.sent
    assert mute_command.LINE_EN in _said(env)
    assert j.follow_pending is False and j.stream is None and env.streams == []


def test_a_hindi_command_gets_the_hindi_line(env, monkeypatch):
    j = env.j
    _no_model(monkeypatch, j)

    run(env, lambda: j.handle("अपना माइक बंद करो", source="voice"))

    assert j.muted is True
    assert hindi.plain_stops(mute_command.LINE_HI) in _said(env)   # the shown line, as say_line writes it


def test_typed_mute_mutes_too(env, monkeypatch):
    j = env.j
    _no_model(monkeypatch, j)

    run(env, lambda: j.handle("go on mute", source="typed"))

    assert j.muted is True


# ---- the picker: mute_microphone and lock_private_items ----------------------------------------------------------
@pytest.fixture
def fake_llama(monkeypatch):
    fake = SimpleNamespace(reply=chat(), calls=[])

    def call(path, body=None, timeout=10):
        fake.calls.append((path, body))
        if path == "/v1/models":
            return {"data": [{"id": MODEL, "aliases": [MODEL], "status": {"value": "loaded"},
                              "architecture": {"input_modalities": ["text"]}}]}
        return fake.reply
    monkeypatch.setattr(llama, "call", call)
    monkeypatch.setattr(intent, "pick", REAL_PICK)
    return fake


def test_the_picker_offers_the_mute_and_lock_tools_by_name():
    assert {"mute_microphone", "lock_private_items"} <= set(intent.TOOL_NAMES)


def test_the_picker_picks_mute_microphone(fake_llama):
    fake_llama.reply = chat("mute_microphone", "{}")
    assert intent.pick("can you switch off your microphone for a bit", None) == ("mute_microphone", {})


def test_the_picker_picks_lock_private_items(fake_llama):
    fake_llama.reply = chat("lock_private_items", "{}")
    assert intent.pick("hide my private things again", None) == ("lock_private_items", {})


def test_an_ordinary_question_still_gives_none(fake_llama):
    fake_llama.reply = chat()
    assert intent.pick("what is the capital of France", None) == ("none", {})


def test_the_mute_tool_says_when_not_to_mute():
    tool = next(t for t in intent.TOOLS if t["function"]["name"] == "mute_microphone")
    text = tool["function"]["description"]
    assert "meeting" in text and "question about muting" in text and "unmute" in text.lower()


def test_the_picker_mute_mutes_with_the_line_and_nothing_else(env, monkeypatch):
    j = env.j
    monkeypatch.setattr(settings, "understand_wordings", lambda: True)
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("mute_microphone", {}))
    _no_model(monkeypatch, j)
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("mute_microphone", {}))

    run(env, lambda: j.handle("can you switch off your microphone for a bit", source="voice"))

    assert j.muted is True
    assert mute_command.LINE_EN in _said(env)
    assert j.stream is None and j.follow_pending is False


def test_the_picker_lock_locks_private_items_through_the_existing_path(env, monkeypatch):
    j = env.j
    locked = []
    monkeypatch.setattr(settings, "understand_wordings", lambda: True)
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("lock_private_items", {}))
    monkeypatch.setattr(private_items.GATE, "lock", lambda: locked.append(True))
    _no_model(monkeypatch, j)
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("lock_private_items", {}))

    run(env, lambda: j.handle("hide my private things again", source="voice"))

    assert locked == [True]
    assert j.muted is False
    assert "Private items are locked." in _said(env)
