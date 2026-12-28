"""
Tests for startup (server.py): the socket module name and main().

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_startup.py
Nothing is started: uvicorn.run is recorded, Friday is a stub, and the logs go to a temporary folder.
"""

import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import server   # noqa: E402


@pytest.fixture
def restore_logging():
    """main() adds log handlers; remove them again so they do not leak into other tests."""
    handlers = list(server.log.handlers)
    level = server.log.level
    yield
    for handler in list(server.log.handlers):
        if handler not in handlers:
            server.log.removeHandler(handler)
            handler.close()
    server.log.setLevel(level)


class StubFriday:
    built = 0

    def __init__(self):
        StubFriday.built += 1


@pytest.fixture
def startup(tmp_path, monkeypatch, restore_logging):
    recorded = []
    StubFriday.built = 0
    monkeypatch.setattr(server, "Friday", StubFriday)
    monkeypatch.setattr(server, "serve", lambda app: recorded.append(((app,), {})))
    monkeypatch.setattr(server, "DATA", tmp_path / "data")
    return recorded


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


# ---------------------------------------------------------------------------
# The name "socket" is the standard module, not the websocket endpoint
# ---------------------------------------------------------------------------
def test_server_socket_is_the_standard_module():
    assert server.socket is socket


def test_websocket_endpoint_has_its_own_name():
    assert callable(server.websocket_endpoint)


# ---------------------------------------------------------------------------
# main(): the real startup path
# ---------------------------------------------------------------------------
def test_main_reaches_uvicorn_run(startup, monkeypatch):
    monkeypatch.setattr(server, "PORT", free_port())
    server.main()
    assert StubFriday.built == 1
    assert len(startup) == 1


def test_serve_listens_on_the_local_port_only(monkeypatch):
    # Moved from test_main_reaches_uvicorn_run: serve() now builds the uvicorn Config (host and port live there).
    built = {}

    class FakeConfig:
        def __init__(self, app, **kwargs):
            built["config"] = kwargs

    class FakeServer:
        started = True

        def __init__(self, config):
            self.config = config

        def run(self):
            built["ran"] = True

    monkeypatch.setattr(server, "PORT", free_port())
    monkeypatch.setattr(server.uvicorn, "Config", FakeConfig)
    monkeypatch.setattr(server.uvicorn, "Server", FakeServer)
    server.serve(object())
    assert built["config"]["host"] == "127.0.0.1"
    assert built["config"]["port"] == server.PORT
    assert built["ran"] is True


def test_main_exits_when_the_port_is_taken(startup, monkeypatch):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        monkeypatch.setattr(server, "PORT", listener.getsockname()[1])
        with pytest.raises(SystemExit) as info:
            server.main()
        assert info.value.code == 1
        assert StubFriday.built == 0, "Friday was built although the port was taken"
        assert startup == []
    finally:
        listener.close()
