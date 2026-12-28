"""
Review fixes in server.py (findings F1, F10): an announcement waiting in a quiet room is not blocked by
the wake listener, and "research ..." is refused while Web search is off. Uses the env fixture from
test_listening.py: fakes for the microphone, speaker, Whisper, Kokoro and Claude. No real audio or model.
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import server                                                        # noqa: E402
from test_listening import env, run, TIMEOUT                         # noqa: F401,E402


def test_wake_listener_yields_while_an_announcement_waits(env):
    j = env.j
    j.announcements.append(("Research", "text", True, None, None, None))
    assert j.state == "idle" and not j.busy
    assert j._wake_must_yield() is True, "a waiting announcement must not be blocked by the wake listener"


def test_wake_listener_keeps_listening_with_nothing_to_announce(env):
    j = env.j
    j.announcements.clear()
    assert j._wake_must_yield() is False


def test_websocket_origin_follows_a_changed_port(monkeypatch):
    monkeypatch.setattr(server, "PORT", 8766)          # tests\hud_harness.py does this after import
    assert server.origin_allowed("http://localhost:8766")
    assert server.origin_allowed("http://127.0.0.1:8766")
    assert not server.origin_allowed("http://localhost:8765")
    assert not server.origin_allowed("https://evil.example")


def test_research_is_refused_while_web_search_is_off(env, monkeypatch):
    monkeypatch.setattr(server.settings, "web_search", lambda: "off")
    j = env.j
    started = []
    j.start_research = lambda topic: started.append(topic)

    async def body():
        await asyncio.wait_for(j.handle("research solar batteries", source="typed"), TIMEOUT)

    run(env, body)
    assert started == [], "research started while Web search was off"
    assert any("Web search is off" in line.get("text", "") for line in j.history if line.get("who") == "friday")
