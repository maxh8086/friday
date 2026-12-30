"""
Lecture notes from a picture: local model only, notes and their embeddings stored, the picture never stored.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_image_notes.py
"""

import base64
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import image_notes   # noqa: E402

PHASE1 = Path(__file__).parent.parent
JPEG = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff" + b"x" * 40).decode()


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(image_notes, "PATH", tmp_path / "notes.db")
    monkeypatch.setattr(image_notes, "_vectors", lambda texts, kind: [[1.0, 0.0] for _ in texts])


def test_only_a_small_jpeg_or_png_data_url_is_accepted():
    assert image_notes.check(JPEG) == JPEG
    for bad in ("", "http://example.com/a.png", "data:image/svg+xml;base64,AAAA", "data:image/png;base64,???",
                "data:image/jpeg;base64," + "A" * (image_notes.MAX_CHARS + 1)):
        with pytest.raises(image_notes.NotesError):
            image_notes.check(bad)


def test_notes_are_made_by_the_local_model_and_saved_without_the_picture(monkeypatch):
    sent = {}

    def fake_request(path, body, timeout):
        sent["path"], sent["body"] = path, body
        return {"choices": [{"message": {"content": "# Tuples\n\n- A tuple cannot change."}}]}

    monkeypatch.setattr(image_notes.local_chat, "request", fake_request)

    note = image_notes.make(JPEG, "from lecture 3", model="gemma-test")

    parts = sent["body"]["messages"][0]["content"]
    assert sent["path"] == "/v1/chat/completions" and sent["body"]["model"] == "gemma-test"
    assert parts[1] == {"type": "image_url", "image_url": {"url": JPEG}} and "from lecture 3" in parts[0]["text"]
    assert note["title"] == "Tuples" and "cannot change" in note["text"]
    assert base64.b64encode(b"x" * 30).decode()[:30].encode() not in image_notes.PATH.read_bytes()


def test_notes_can_be_searched_by_meaning_and_by_word(monkeypatch):
    image_notes.save("Tuples", "A tuple cannot change.")
    assert image_notes.search("immutable sequence")[0]["title"] == "Tuples"

    monkeypatch.setattr(image_notes, "_vectors", lambda texts, kind: None)     # the embedding server is down
    assert image_notes.search("tuple")[0]["title"] == "Tuples"
    assert image_notes.search("volcano") == []


def test_server_takes_both_messages_and_never_adds_notes_to_the_conversation():
    text = (PHASE1 / "server.py").read_text(encoding="utf-8")
    assert 'kind == "image_notes"' in text and 'kind == "notes_search"' in text
    block = text[text.index("async def image_notes_message"):]
    block = block[:block.index("def _focus_show")]
    assert "conversations" not in block and "claude" not in block.lower()


def test_new_page_has_the_two_buttons_left_of_send():
    text = (PHASE1 / "hud" / "next.html").read_text(encoding="utf-8")
    row = text[text.index('id="ask-input"'):]
    row = row[:row.index("</form>")]
    assert row.index('id="shot-screen"') < row.index('id="shot-camera"') < row.index('type="submit"')
