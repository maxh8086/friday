"""
The Settings buttons for learning and deleting the owner's voice (hud\\index.html), read as text since there is no
browser in the tests.

- Enrol my voice and Delete my voice exist in Settings and send voice_enrol and voice_delete.
- The row is hidden unless the computer is the personal one (setVoiceStatus reads personal from the server).
- Delete my voice is disabled when nothing is enrolled.
- The server handles both message types and reads personal from the same place.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_enrol_hud.py -q -p no:cacheprovider
"""

from pathlib import Path

PAGE = Path(__file__).parent.parent / "hud" / "index.html"
SERVER = Path(__file__).parent.parent / "server.py"


def test_the_settings_have_the_two_voice_buttons():
    page = PAGE.read_text(encoding="utf-8")
    for needle in ('id="voice-learn"', 'id="voice-enrol"', 'id="voice-delete"', "Enrol my voice", "Delete my voice"):
        assert needle in page, needle
    assert "send({ type: 'voice_enrol' })" in page
    assert "send({ type: 'voice_delete' })" in page


def test_the_row_is_hidden_unless_this_is_the_personal_computer():
    page = PAGE.read_text(encoding="utf-8")
    assert "function setVoiceStatus(" in page
    assert "$('voice-learn').hidden = !s.personal;" in page
    assert "$('voice-delete').disabled = !s.enrolled;" in page
    assert "case 'voice_status': setVoiceStatus(m); break;" in page


def test_the_server_answers_both_buttons_and_reports_the_status():
    server = SERVER.read_text(encoding="utf-8")
    assert 'kind == "voice_enrol"' in server and 'kind == "voice_delete"' in server
    assert '"voice_status"' in server and "def voice_status(" in server
