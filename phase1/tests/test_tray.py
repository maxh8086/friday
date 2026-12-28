"""
Tests for the tray icon and the Ctrl+Alt+F hotkey: tray.py, and the Friday side in server.py.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_tray.py
Nothing here adds a real tray icon, registers a real hotkey, starts a real server or opens a browser.
"""

import asyncio
import logging
import sys
import threading
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server     # noqa: E402
import settings   # noqa: E402
import tray       # noqa: E402


# ---------------------------------------------------------------------------
# The menu and run_action
# ---------------------------------------------------------------------------
def test_menu_has_the_four_entries_and_a_separator():
    assert tray.MENU == (("talk", "Talk\tCtrl+Space"), ("stop", "Stop"), ("open", "Open Friday"),
                         None, ("quit", "Quit"))


def test_run_action_calls_the_named_action():
    calls = []
    icon = tray.Tray({"talk": lambda: calls.append("talk")})
    icon.run_action("talk")
    assert calls == ["talk"]


def test_run_action_ignores_a_name_with_no_action():
    tray.Tray({}).run_action("nope")          # no error


def test_run_action_swallows_an_error_and_logs_it(caplog):
    def broken():
        raise RuntimeError("boom")
    icon = tray.Tray({"stop": broken})
    with caplog.at_level(logging.ERROR, logger="friday"):
        icon.run_action("stop")                # must not raise
    assert "stop" in caplog.text


# ---------------------------------------------------------------------------
# start() and stop() when the Win32 layer is not there
# ---------------------------------------------------------------------------
def test_start_returns_false_and_does_not_raise_when_win32_fails(monkeypatch):
    def broken_win32():
        raise OSError("user32 is not available")
    monkeypatch.setattr(tray, "_api", broken_win32)
    icon = tray.Tray({"talk": lambda: None})
    assert icon.start() is False
    assert icon.hotkey_registered is False
    icon.stop()


def test_stop_is_safe_without_start_and_when_called_twice():
    icon = tray.Tray({})
    icon.stop()
    icon.stop()


# ---------------------------------------------------------------------------
# tray_talk: the Talk button's logic, one case per state
# ---------------------------------------------------------------------------
class FakeFriday(server.Friday):
    """The real Friday methods that the tray uses, with the listening and speaking parts faked."""

    def __init__(self, state="idle", loop=None):
        self.state = state
        self.loop = loop
        self.calls = []
        self.sent = []
        self.stream = None

    def end_window_by_user(self):
        self.calls.append("end_window")

    async def stop_listening(self, cancel=False):
        self.calls.append("stop_listening")

    async def start_listening(self, seed=None):
        self.calls.append("start_listening")

    async def cancel(self, window=False):
        self.calls.append(("cancel", window))

    async def send(self, message):
        self.sent.append(message)


@pytest.mark.parametrize("state, expected", [
    ("listening", ["end_window", "stop_listening"]),
    ("speaking", [("cancel", True)]),
    ("idle", ["start_listening"]),
    ("error", ["start_listening"]),
])
def test_tray_talk_does_what_the_talk_button_does(state, expected):
    friday = FakeFriday(state)
    asyncio.run(server.Friday.tray_talk(friday))
    assert friday.calls == expected


def test_tray_talk_while_working_shows_the_busy_toast_and_does_nothing_else():
    friday = FakeFriday("working")
    asyncio.run(server.Friday.tray_talk(friday))
    assert friday.calls == []
    assert friday.sent == [{"type": "toast", "text": server.BUSY_NOTICE}]


# ---------------------------------------------------------------------------
# The actions the tray calls: they run on Friday's loop, from the tray thread
# ---------------------------------------------------------------------------
@pytest.fixture
def loop_thread():
    loop = asyncio.new_event_loop()
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    yield loop
    loop.call_soon_threadsafe(loop.stop)
    thread.join(5)
    loop.close()


def test_talk_action_runs_tray_talk_on_the_loop(loop_thread):
    friday = FakeFriday("idle", loop=loop_thread)
    actions = server.Friday.tray_actions(friday)
    actions["talk"]().result(5)
    assert friday.calls == ["start_listening"]


def test_stop_action_cancels_the_reply_and_opens_the_window(loop_thread):
    friday = FakeFriday("speaking", loop=loop_thread)
    actions = server.Friday.tray_actions(friday)
    actions["stop"]().result(5)
    assert friday.calls == [("cancel", True)]


def test_open_action_opens_the_hud(monkeypatch, loop_thread):
    opened = []
    monkeypatch.setattr(server, "open_hud", lambda url: opened.append(url))
    friday = FakeFriday("idle", loop=loop_thread)
    server.Friday.tray_actions(friday)["open"]()
    assert opened == [server.hud_url()]


def test_quit_action_writes_the_stopped_marker_and_asks_the_server_to_exit(monkeypatch, tmp_path):
    data = tmp_path / "data"
    monkeypatch.setattr(server, "DATA", data)
    web = types.SimpleNamespace(should_exit=False)
    monkeypatch.setattr(server, "web_server", web, raising=False)
    friday = FakeFriday("idle")
    server.Friday.tray_actions(friday)["quit"]()
    assert (data / "stopped").exists()
    assert web.should_exit is True


# ---------------------------------------------------------------------------
# The lifespan: the tray starts only when it is wanted and the preference allows it
# ---------------------------------------------------------------------------
class FakeTray:
    made = []

    def __init__(self, actions, title="Friday", hotkey=None):
        FakeTray.made.append(self)
        self.actions = actions
        self.started = False
        self.stopped = False

    def start(self):
        self.started = True
        return True

    def stop(self):
        self.stopped = True


@pytest.fixture
def fake_tray(monkeypatch):
    FakeTray.made = []
    monkeypatch.setattr(server.tray, "Tray", FakeTray)
    return FakeTray


def test_lifespan_starts_no_tray_unless_it_is_wanted(fake_tray):
    friday = FakeFriday("idle")
    assert friday.tray_wanted is False
    assert server.maybe_start_tray(friday) is None
    assert fake_tray.made == []


def test_lifespan_starts_no_tray_when_the_preference_is_off(fake_tray):
    friday = FakeFriday("idle")
    friday.tray_wanted = True
    settings.save_tray(False)
    assert server.maybe_start_tray(friday) is None
    assert fake_tray.made == []


def test_lifespan_starts_the_tray_when_wanted_and_allowed(fake_tray):
    friday = FakeFriday("idle")
    friday.tray_wanted = True
    icon = server.maybe_start_tray(friday)
    assert icon is fake_tray.made[0]
    assert icon.started is True
    assert set(icon.actions) == {"talk", "stop", "open", "quit"}


def test_tray_preference_is_on_unless_it_is_exactly_false():
    assert settings.tray() is True
    settings.save_tray(False)
    assert settings.tray() is False
    settings.save_tray(True)
    assert settings.tray() is True


# ---------------------------------------------------------------------------
# main(): --no-tray turns the tray off, the default leaves it on
# ---------------------------------------------------------------------------
class StubFriday:
    def __init__(self):
        self.logon_start = False


def _main_with(monkeypatch, argv):
    monkeypatch.setattr(server, "friday", None)
    monkeypatch.setattr(server, "setup_logging", lambda: None)
    monkeypatch.setattr(server, "port_in_use", lambda port: False)
    monkeypatch.setattr(server, "Friday", StubFriday)
    monkeypatch.setattr(server, "serve", lambda app: None)
    server.main(argv)
    return server.friday


def test_main_with_no_tray_keeps_the_tray_off(monkeypatch):
    assert _main_with(monkeypatch, ["--no-tray"]).tray_wanted is False


def test_main_without_the_flag_wants_the_tray(monkeypatch):
    assert _main_with(monkeypatch, []).tray_wanted is True


# ---------------------------------------------------------------------------
# Found in review
# ---------------------------------------------------------------------------
class _Recording:
    """A stand-in for every Win32 function: remembers CreateWindowExW's arguments; the message loop ends at once."""

    def __init__(self):
        self.window_args = None

    def __getattr__(self, name):
        def call(*args):
            if name == "CreateWindowExW":
                self.window_args = args
            return 0 if name == "GetMessageW" else 1
        return call


def test_the_window_is_top_level_so_it_hears_explorer_restart(monkeypatch):
    """A message-only window gets no broadcasts, so it would never hear TaskbarCreated and the icon would be lost."""
    import tray
    api = _Recording()
    monkeypatch.setattr(tray, "_api", lambda: api)
    icon = tray.Tray({})
    assert icon.start() is True
    icon.stop()
    assert api.window_args[8] is None, "hWndParent must be NULL, not HWND_MESSAGE"


def _fake_uvicorn(monkeypatch, run):
    import server

    class FakeServer:
        started = False

        def __init__(self, config):
            pass

        def run(self):
            run(self)

    monkeypatch.setattr(server.uvicorn, "Config", lambda app, **kwargs: None)
    monkeypatch.setattr(server.uvicorn, "Server", FakeServer)
    return server


def test_serve_exits_with_an_error_when_the_server_never_started(monkeypatch):
    """Code 0 would tell restart.ps1 that Friday ended on purpose."""
    server = _fake_uvicorn(monkeypatch, lambda web: None)
    with pytest.raises(SystemExit) as stopped:
        server.serve(object())
    assert stopped.value.code not in (0, None)


def test_serve_ends_quietly_on_ctrl_c_after_starting(monkeypatch):
    def run(web):
        web.started = True
        raise KeyboardInterrupt

    server = _fake_uvicorn(monkeypatch, run)
    server.serve(object())


# ---------------------------------------------------------------------------
# The hotkey: Ctrl+Space unless data\preferences.json says otherwise
# ---------------------------------------------------------------------------
def test_the_default_hotkey_is_ctrl_space(monkeypatch):
    import tray
    api = _Recording()
    monkeypatch.setattr(tray, "_api", lambda: api)
    registered = []
    api.RegisterHotKey = lambda hwnd, ident, modifiers, key: registered.append((modifiers, key)) or 1
    icon = tray.Tray({})
    assert icon.start() is True
    icon.stop()
    assert registered == [(tray.MOD_CONTROL | tray.MOD_NOREPEAT, 0x20)]
    assert icon.menu[0] == ("talk", "Talk\tCtrl+Space")


@pytest.mark.parametrize("text, modifiers, key, label", [
    ("ctrl+space", 0x0002, 0x20, "Ctrl+Space"),
    ("Ctrl + Alt + F", 0x0003, 0x46, "Ctrl+Alt+F"),
    ("ctrl+shift+9", 0x0006, 0x39, "Ctrl+Shift+9"),
    ("win+alt+f12", 0x0009, 0x7B, "Win+Alt+F12"),
])
def test_a_written_hotkey_is_read(text, modifiers, key, label):
    import tray
    assert tray.parse_hotkey(text) == (modifiers, key, label)


@pytest.mark.parametrize("text", ["", "space", "ctrl", "ctrl+", "ctrl+banana", "ctrl+a+b", "f25", None, 7])
def test_an_unreadable_hotkey_is_refused(text):
    import tray
    assert tray.parse_hotkey(text) is None


def test_the_saved_hotkey_is_used_and_a_bad_one_falls_back(monkeypatch):
    import server
    import tray
    monkeypatch.setattr(tray.Tray, "start", lambda self: True)
    monkeypatch.setattr(server.settings, "tray", lambda: True)

    class Wanted:
        tray_wanted = True

        def tray_actions(self):
            return {}

    monkeypatch.setattr(server.settings, "_read_preferences", lambda: {"hotkey": "ctrl+alt+f"})
    assert server.maybe_start_tray(Wanted()).menu[0] == ("talk", "Talk\tCtrl+Alt+F")
    monkeypatch.setattr(server.settings, "_read_preferences", lambda: {"hotkey": "nonsense"})
    assert server.maybe_start_tray(Wanted()).menu[0] == ("talk", "Talk\tCtrl+Space")
