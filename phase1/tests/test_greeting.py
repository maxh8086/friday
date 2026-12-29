"""
Logon greeting (greeting.py, server.py --logon, run_hud.ps1 -AtLogon).

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_greeting.py
No real Chrome, scheduled task or microphone is used: launchers, browsers and speakers are fakes.
The server flow uses the env fixture from test_listening.py (fake microphone, fake models).
"""

import asyncio
import contextlib
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import conversations  # noqa: E402
import greeting       # noqa: E402
import server         # noqa: E402
import settings       # noqa: E402
from test_listening import env, run, silence, _until, TIMEOUT   # noqa: F401,E402

QUESTION = "आज का दिन आप कैसे आगे बढ़ाना चाहेंगे?"
NOW = datetime(2026, 12, 28, 9, 0)


# ---------------------------------------------------------------------------
# The words by time of day
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("hour, minute, word", [
    (0, 0, "Good morning!"),
    (11, 59, "Good morning!"),
    (12, 0, "Good afternoon!"),
    (16, 59, "Good afternoon!"),
    (17, 0, "Good evening!"),
    (23, 59, "Good evening!"),
])
def test_greeting_words_follow_the_clock(hour, minute, word):
    assert greeting.greeting(datetime(2026, 12, 28, hour, minute)) == f"{word} {QUESTION}"


def test_greeting_never_says_night():
    for hour in range(24):
        text = greeting.greeting(datetime(2026, 12, 28, hour, 30)).lower()
        assert "night" not in text


# ---------------------------------------------------------------------------
# The name in the greeting
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("hour, word", [(9, "Good morning"), (14, "Good afternoon"), (20, "Good evening")])
def test_greeting_with_a_name_says_it_after_the_time_of_day(hour, word):
    assert greeting.greeting(datetime(2026, 12, 28, hour, 0), "Asha") == f"{word}, Asha! {QUESTION}"


def test_greeting_with_a_hindi_name():
    assert greeting.greeting(datetime(2026, 12, 28, 9, 0), "आशा") == f"Good morning, आशा! {QUESTION}"


def test_greeting_without_a_name_is_exactly_the_old_text():
    assert greeting.greeting(NOW) == f"Good morning! {QUESTION}"
    assert greeting.greeting(NOW, "") == f"Good morning! {QUESTION}"


def test_the_server_greets_with_the_saved_name(hud):
    j = hud.j
    settings.save_user_name("Asha")

    async def body():
        await asyncio.wait_for(j.logon_greeting(NOW), TIMEOUT)

    run(hud, body)
    assert hud.spoken == [f"Good morning, Asha! {QUESTION}"]


# ---------------------------------------------------------------------------
# The greeting flow in the server (fake HUD, fake speaker)
# ---------------------------------------------------------------------------
@pytest.fixture
def hud(env):
    """A HUD is connected and the speech is recorded instead of played."""
    spoken = []
    env.j.clients.add(object())
    env.j.speak_reply = spoken.append
    env.spoken = spoken
    return env


def test_greeting_is_stored_shown_and_spoken_once(hud):
    j = hud.j

    async def body():
        await asyncio.wait_for(j.logon_greeting(NOW), TIMEOUT)

    run(hud, body)
    text = greeting.greeting(NOW)
    assert hud.spoken == [text]
    assistant = [t["text"] for t in conversations.current()["turns"] if t["role"] == "assistant"]
    assert assistant == [text]
    assert any(m.get("type") == "transcript" and m.get("who") == "friday" and m.get("text") == text
               for m in hud.sent)
    assert {"type": "state", "state": "speaking"} in hud.sent
    assert j.state == "idle"
    assert j.busy is False


def test_greeting_opens_the_follow_up_window_when_the_setting_is_on(hud, monkeypatch):
    j = hud.j
    monkeypatch.setattr(server.settings, "follow_up", lambda: True)
    hud.blocks = silence(25.0)

    async def body():
        await asyncio.wait_for(j.logon_greeting(NOW), TIMEOUT)
        await asyncio.wait_for(_until(lambda: j.stream is None and j.state == "idle"), TIMEOUT)

    run(hud, body)
    opened = [m for m in hud.sent if m.get("type") == "listen_kind" and m.get("follow_up") is True]
    assert opened, "no follow-up window opened after the greeting"


def test_greeting_opens_no_window_when_follow_up_is_off(hud):
    j = hud.j

    async def body():
        await asyncio.wait_for(j.logon_greeting(NOW), TIMEOUT)

    run(hud, body)
    assert not [m for m in hud.sent if m.get("type") == "listen_kind"]
    assert j.stream is None


def test_greeting_is_skipped_when_the_user_spoke_first(hud):
    j = hud.j
    j.user_spoke = True

    async def body():
        await asyncio.wait_for(j.logon_greeting(NOW), TIMEOUT)

    run(hud, body)
    assert hud.spoken == []
    assert [t for t in conversations.current()["turns"] if t["role"] == "assistant"] == []


def test_greeting_is_skipped_when_the_user_talks_while_busy(hud):
    j = hud.j
    j.busy = True

    async def body():
        task = asyncio.create_task(j.logon_greeting(NOW))
        await asyncio.sleep(0.1)
        assert hud.spoken == []            # waiting for the turn to end
        j.user_spoke = True                # the user's own request comes first
        j.busy = False
        await asyncio.wait_for(task, TIMEOUT)

    run(hud, body)
    assert hud.spoken == []


def test_greeting_waits_for_a_hud_then_greets(env):
    j = env.j
    spoken = []
    j.speak_reply = spoken.append
    text = greeting.greeting(NOW)

    async def body():
        task = asyncio.create_task(j.logon_greeting(NOW))
        await asyncio.sleep(0.1)
        assert spoken == []                # no HUD yet
        j.clients.add(object())
        await asyncio.wait_for(task, TIMEOUT)

    run(env, body)
    assert spoken == [text]


def test_greeting_gives_up_waiting_for_a_hud_after_the_limit(env, monkeypatch):
    j = env.j
    spoken = []
    j.speak_reply = spoken.append
    monkeypatch.setattr(server, "HUD_WAIT_SECONDS", 0.2)

    async def body():
        await asyncio.wait_for(j.logon_greeting(NOW), TIMEOUT)

    run(env, body)
    assert spoken == [greeting.greeting(NOW)]


def test_greeting_failure_is_logged_and_never_raised(hud):
    j = hud.j

    def broken(text):
        raise RuntimeError("no speaker")

    j.speak_reply = broken

    async def body():
        await asyncio.wait_for(j.logon_greeting(NOW), TIMEOUT)

    run(hud, body)                         # must not raise
    assert j.busy is False
    assert j.state == "idle"


def test_wake_loop_steps_aside_so_the_greeting_is_said_at_a_quiet_sign_in(hud, monkeypatch):
    """The real wake loop with a listener that only lets go when told to: the greeting must still be said."""
    j = hud.j

    def listen(samplerate, stop, detector, mic=None):      # hears nothing; returns only when stop() is true (bounded)
        deadline = time.monotonic() + 10.0
        while not stop() and time.monotonic() < deadline:
            time.sleep(0.01)
        return None

    monkeypatch.setattr(server.wake, "listen_for_utterance", listen)

    async def body():
        wake_task = asyncio.create_task(j.wake_loop())
        try:
            await asyncio.wait_for(j.logon_greeting(NOW), TIMEOUT)
        finally:
            wake_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await wake_task

    run(hud, body)
    assert hud.spoken == [greeting.greeting(NOW)]
    assert j.greet_due is False


def test_greeting_waits_while_the_wake_listener_checks_an_utterance(hud):
    j = hud.j
    j.wake_checking = True

    async def body():
        task = asyncio.create_task(j.logon_greeting(NOW))
        await asyncio.sleep(0.3)
        assert hud.spoken == []            # the captured utterance is still being checked
        j.user_spoke = True                # the check matched the name: the user's request starts
        j.wake_checking = False
        await asyncio.wait_for(task, TIMEOUT)

    run(hud, body)
    assert hud.spoken == []


# ---------------------------------------------------------------------------
# Google Chrome for the HUD
# ---------------------------------------------------------------------------
def test_find_chrome_prefers_the_registry_path():
    registered = r"C:\Registered\chrome.exe"
    found = server.find_chrome(env={"ProgramFiles": r"C:\PF"}, registry=lambda: registered,
                               exists=lambda path: path == registered)
    assert found == registered


def test_find_chrome_checks_the_program_folders_and_local_appdata():
    pf86 = r"C:\PF86"
    want = os.path.join(pf86, "Google", "Chrome", "Application", "chrome.exe")
    found = server.find_chrome(env={"ProgramFiles": r"C:\PF", "ProgramFiles(x86)": pf86,
                                    "LOCALAPPDATA": r"C:\Local"},
                               registry=lambda: None, exists=lambda path: path == want)
    assert found == want


def test_find_chrome_is_none_when_chrome_is_missing():
    found = server.find_chrome(env={"ProgramFiles": r"C:\PF"}, registry=lambda: None,
                               exists=lambda path: False)
    assert found is None


def test_open_hud_starts_chrome_with_an_argument_list():
    calls = []

    def launch(args, **kwargs):
        calls.append((args, kwargs))
        return object()

    opened = server.open_hud("http://localhost:8000", find=lambda: r"C:\Chrome\chrome.exe",
                             launch=launch, fallback=lambda url: pytest.fail("default browser used"))
    assert opened is True
    args, kwargs = calls[0]
    assert args == [r"C:\Chrome\chrome.exe", "http://localhost:8000"]
    assert kwargs.get("shell", False) is False


def test_open_hud_falls_back_when_chrome_cannot_start():
    opened_urls = []

    def launch(args, **kwargs):
        raise OSError("cannot start")

    opened = server.open_hud("http://localhost:8000", find=lambda: r"C:\Chrome\chrome.exe",
                             launch=launch, fallback=opened_urls.append)
    assert opened is False
    assert opened_urls == ["http://localhost:8000"]


def test_open_hud_falls_back_when_chrome_is_not_found():
    launched = []
    opened_urls = []
    opened = server.open_hud("http://localhost:8000", find=lambda: None,
                             launch=lambda args, **kw: launched.append(args),
                             fallback=opened_urls.append)
    assert opened is False
    assert launched == []
    assert opened_urls == ["http://localhost:8000"]


# ---------------------------------------------------------------------------
# main(): the --logon flag
# ---------------------------------------------------------------------------
class FakeFriday:
    def __init__(self):
        self.logon_start = False


def _start_main(monkeypatch, argv):
    monkeypatch.setattr(server, "friday", None)
    monkeypatch.setattr(server, "setup_logging", lambda: None)
    monkeypatch.setattr(server, "port_in_use", lambda port: False)
    monkeypatch.setattr(server, "Friday", FakeFriday)
    served = []
    monkeypatch.setattr(server, "serve", lambda app: served.append(app))
    server.main(argv)
    return server.friday, served


def test_main_with_logon_marks_the_logon_start(monkeypatch):
    friday, served = _start_main(monkeypatch, ["--logon"])
    assert friday.logon_start is True
    assert len(served) == 1


def test_main_without_logon_leaves_the_greeting_off(monkeypatch):
    friday, served = _start_main(monkeypatch, [])
    assert friday.logon_start is False
    assert len(served) == 1


# ---------------------------------------------------------------------------
# Greeting again when the laptop is unlocked or woken (the "Friday on unlock" task calls /wake-greeting)
# ---------------------------------------------------------------------------
class _Request:
    def __init__(self, headers):
        self.headers = headers


def _wake_requests(env, monkeypatch, *gaps):
    """One request_wake_greeting per gap (seconds since the previous one); returns what each answered."""
    j = env.j
    clock = [1000.0]
    monkeypatch.setattr(server.time, "time", lambda: clock[0])
    greeted = []

    async def fake_greeting(now=None):
        j.last_greet = clock[0]
        greeted.append(clock[0])
    j.logon_greeting = fake_greeting
    answers = []

    async def body():
        for gap in gaps:
            clock[0] += gap
            answers.append(j.request_wake_greeting())
            if j.greet_task is not None:
                await j.greet_task
    run(env, body)
    return answers, greeted


def test_an_unlock_greets_again(env, monkeypatch):
    env.j.user_spoke = True                      # spoke earlier in the day: that must not silence the greeting
    answers, greeted = _wake_requests(env, monkeypatch, 0)
    assert answers == [True] and len(greeted) == 1 and env.j.user_spoke is False


def test_a_second_unlock_soon_after_stays_quiet(env, monkeypatch):
    answers, greeted = _wake_requests(env, monkeypatch, 0, 60, server.WAKE_GREET_GAP_SECONDS)
    assert answers == [True, False, True] and len(greeted) == 2


def test_the_wake_route_greets_only_for_the_local_script(env, monkeypatch):
    calls = []
    monkeypatch.setattr(server, "friday", env.j)
    env.j.request_wake_greeting = lambda: calls.append(1) or True
    good = _Request({"x-friday": "wake", "host": f"127.0.0.1:{server.PORT}"})

    assert asyncio.run(server.wake_greeting_request(good)) == {"greeting": True}
    for headers in ({"host": f"127.0.0.1:{server.PORT}"},                     # a web page cannot set the header
                    {"x-friday": "wake", "host": "evil.example"}):             # nor pose as another host name
        assert asyncio.run(server.wake_greeting_request(_Request(headers))).status_code == 403
    assert calls == [1]
