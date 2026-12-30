"""
Mute (the HUD's Mute button): while muted Friday does not open the microphone at all.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_mute.py
"""

from pathlib import Path

from test_listening import env, run, speech, toasts   # noqa: F401  (env is a fixture)

PHASE1 = Path(__file__).parent.parent


def mute_messages(state):
    return [m for m in state.sent if m.get("type") == "mute"]


def test_mute_tells_every_hud_and_makes_the_wake_listener_let_go(env):
    j = env.j
    run(env, lambda: j.set_mute(True))

    assert j.muted is True
    assert j._wake_must_yield() is True
    assert mute_messages(env) == [{"type": "mute", "muted": True}]


def test_muted_friday_opens_no_microphone_and_says_why(env):
    env.blocks = speech(1.0)
    j = env.j

    async def body():
        await j.set_mute(True)
        await j.start_listening()

    run(env, body)

    assert env.streams == []
    assert j.stream is None
    assert any("muted" in m["text"].lower() for m in toasts(env))


def test_muting_while_listening_closes_the_microphone_and_sends_nothing(env):
    j = env.j

    async def body():
        assert await j._open_microphone()
        stream = j.stream
        await j.set_mute(True)
        return stream

    stream = run(env, body)

    assert stream.closed and j.stream is None
    assert env.transcribe_calls == []


def test_muted_friday_opens_no_follow_up_window(env):
    j = env.j
    run(env, lambda: j.set_mute(True))

    assert j._follow_up_taken() is True


def test_unmute_lets_it_listen_again(env):
    j = env.j

    async def body():
        await j.set_mute(True)
        await j.set_mute(False)
        return await j._open_microphone()

    assert run(env, body) is True
    assert mute_messages(env)[-1] == {"type": "mute", "muted": False}


def test_microphone_test_does_not_record_while_muted(env):
    j = env.j

    async def body():
        await j.set_mute(True)
        return await j._test_microphone()

    result = run(env, body)

    assert result["state"] == "off" and "muted" in result["detail"].lower()
    assert env.streams == []


def test_socket_and_hello_carry_mute():
    text = (PHASE1 / "server.py").read_text(encoding="utf-8")

    assert 'kind == "mute"' in text
    assert '"muted": friday.muted' in text


def test_new_page_has_a_mute_button_that_follows_the_server():
    text = (PHASE1 / "hud" / "next.html").read_text(encoding="utf-8")

    assert 'id="mute"' in text
    assert "type: 'mute'" in text
    assert "case 'mute':" in text
