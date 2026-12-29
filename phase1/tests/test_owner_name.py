"""
Friday knows your name (stage 1): every engine's instructions include the owner's name.

talk.system_prompt(name, owner) names the owner; server.instructions(cloud) builds the instructions from
settings.call_name() (the saved name, else the Windows first name). Local gets the whole name, Claude and
ChatGPT the first word only. Saving the name over the HUD socket refreshes the Claude and ChatGPT instructions.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_owner_name.py
Made-up names only (the repository is public). No model, microphone or real preferences file is used.
"""

import sys
from pathlib import Path

from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent.parent))
import server     # noqa: E402
import settings   # noqa: E402
import talk       # noqa: E402
from test_listening import env   # noqa: F401,E402  (the real server.Friday with fakes)

KEY = "owner-name-test-key"


def test_prompt_names_the_owner():
    prompt = talk.system_prompt("Friday", "Asha Rao")
    assert "The person you are talking with is called Asha Rao." in prompt
    assert "even if an earlier reply said you did not know it" in prompt


def test_prompt_without_owner_is_unchanged():
    assert talk.system_prompt("Friday") == talk.system_prompt("Friday", "")
    assert "is called" not in talk.system_prompt("Friday")


def test_no_name_at_all_says_nothing_about_a_name(monkeypatch):
    monkeypatch.setattr(settings, "call_name", lambda: "")
    assert "is called" not in server.instructions()
    assert "is called" not in server.instructions(cloud=True)


def test_local_gets_the_whole_name_and_cloud_the_first(monkeypatch):
    monkeypatch.setattr(settings, "call_name", lambda: "आशा राव")
    assert "is called आशा राव." in server.instructions()
    assert "is called आशा." in server.instructions(cloud=True)
    assert "राव" not in server.instructions(cloud=True)


def test_saving_the_name_over_the_hud_socket_refreshes_claude_and_chatgpt(env, monkeypatch):
    monkeypatch.setattr(server, "WS_TOKEN", KEY, raising=False)
    monkeypatch.setattr(server, "friday", env.j)
    client = TestClient(server.app)
    origin = f"http://localhost:{server.PORT}"

    with client.websocket_connect(f"/ws?key={KEY}", headers={"origin": origin}) as ws:
        ws.send_json({"type": "voice_save", "user_name": "Asha Rao"})
        while True:                       # the hello and the other first messages come first
            message = ws.receive_json()
            if message.get("type") == "settings":
                break

    assert env.j.brain.prompt_calls, "Claude's instructions were not refreshed"
    assert "is called Asha." in env.j.brain.prompt_calls[-1]
    assert "is called Asha." in env.j.chatgpt.system_prompt
