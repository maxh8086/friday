"""
Tests for reply length: no length limit on Friday's answers. Replies are read aloud, so they are plain
sentences with no markdown; long code is said to be on screen, and the full text stays in the transcript.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_reply_length.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import talk  # noqa: E402
from test_listening import env, run, TIMEOUT  # noqa: E402,F401  (the shared fixture)

PHONE = Path(__file__).parent.parent


def test_the_system_prompt_has_no_sentence_limit():
    prompt = talk.system_prompt("Friday").lower()

    assert "one to three" not in prompt
    assert "short sentences" not in prompt
    assert "as fully as the question needs" in prompt
    assert "no length limit" in prompt


def test_the_system_prompt_asks_for_the_answer_first_and_plain_speech():
    prompt = talk.system_prompt("Friday").lower()

    assert "answer first" in prompt
    assert "plain, brief sentences" in prompt
    assert "personal voice assistant and a natural conversational partner" in prompt


def test_long_text_is_spoken_and_kept_whole():
    long_text = ("Word. " * 800).strip()

    assert talk.clean_for_speech(long_text) == long_text


def test_code_is_not_read_aloud_and_is_said_to_be_on_screen():
    spoken = talk.clean_for_speech("Use this:\n```python\nprint('hi')\n```\nThen run it.")

    assert "print" not in spoken
    assert "on screen" in spoken


def test_full_reply_is_in_the_transcript_before_speech_starts(env, monkeypatch):
    import asyncio
    import local_chat
    import settings
    settings.save_engine("claude")  # local first (the user's decision): the local model gives the first answer
    monkeypatch.setattr(settings, "stream_replies", lambda: False)
    j = env.j
    reply = "Line one.\n\n```python\nprint('x')\n```\nLine two."
    monkeypatch.setattr(j, "_ask_local", lambda text, **kw: (local_chat.Turn(reply=reply), None))
    events, sent = [], []

    async def fake_send(message):
        sent.append(message)
        if message.get("type") == "transcript" and message.get("who") == "friday":
            events.append("transcript")

    j.send = fake_send
    j.speak_reply = lambda text: events.append("speech")

    run(env, lambda: asyncio.wait_for(j.handle("explain the plan in detail"), TIMEOUT))

    lines = [m for m in sent if m.get("type") == "transcript" and m.get("who") == "friday"]
    assert lines and lines[0]["text"] == reply, "the transcript must keep the unstripped text"
    assert events.index("transcript") < events.index("speech")


def test_no_sentence_or_token_cap_is_left_in_the_sources():
    for path in PHONE.glob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "one to three" not in text, path.name
        assert "max_output_tokens" not in text, path.name
        # the two pickers' caps are on their routing replies (a tool call or NONE), never shown
        if path.name not in ("intent.py", "broker_ask.py"):
            assert "max_tokens" not in text, path.name
