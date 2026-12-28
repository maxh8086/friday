"""
The Local engine's server is shown to the user as "llama-server", not "Ollama". Only text the user can see or
hear is renamed: HUD strings, the server's status labels, the LocalError / ResearchError messages and the
console line in talk.py. Identifiers, JSON keys, ids, the stored provider value "ollama", URLs and log
messages keep their names (checked here by the strings that must still be there).
"""

import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import local_chat  # noqa: E402
import research    # noqa: E402

# conftest.py replaces local_chat.request with a fake for every test; keep the real one for the error tests.
REAL_LOCAL_REQUEST = local_chat.request
HUD = (ROOT / "hud" / "index.html").read_text(encoding="utf-8")


def _source(name):
    return (ROOT / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# HUD: the visible strings
# ---------------------------------------------------------------------------
def test_hud_test_hint_names_llama_server():
    assert "voices, Claude and llama-server." in HUD
    assert "Claude and Ollama." not in HUD


def test_hud_service_pill_shows_llama_server_but_keeps_the_svc_id():
    assert 'data-svc="ollama"><i></i>llama-server</span>' in HUD
    assert "<i></i>Ollama</span>" not in HUD


def test_hud_settings_note_names_llama_server():
    assert "Local answers run on llama-server on this computer" in HUD
    assert "run on Ollama" not in HUD


def test_hud_not_running_and_optgroup_say_llama_server():
    assert "'llama-server is not running'" in HUD
    assert "<option disabled>llama-server is not running</option>" in HUD
    assert '<optgroup label="llama-server (local)">' in HUD
    assert "Ollama is not running" not in HUD
    assert 'label="Ollama (local)"' not in HUD


def test_hud_tables_display_provider_through_one_helper():
    # The stored value stays "ollama"; the tables print it through providerName().
    assert "function providerName(" in HUD
    assert "return p === 'ollama' ? 'llama-server' : p;" in HUD
    assert "esc(providerName(it.provider))" in HUD
    assert "esc(providerName(r.provider))" in HUD
    assert "${esc(providerName(r.provider))} · " in HUD
    assert "esc(it.provider)" not in HUD
    assert "esc(r.provider)" not in HUD


# ---------------------------------------------------------------------------
# server.py: status labels and the initial message
# ---------------------------------------------------------------------------
def test_server_status_label_and_details_say_llama_server():
    src = _source("server.py")
    assert '"message": "llama-server is not checked yet"' in src
    assert '{"id": "ollama", "label": "llama-server"' in src
    assert 'ollama_item = ("off", "llama-server is not running")' in src
    assert 'return {"label": "llama-server", "state": "off", "detail": "llama-server is not running"}' in src
    assert 'return {"label": "llama-server", "state": "ok"' in src
    assert "\"label\": \"Ollama\"" not in src
    assert "(\"llama-server\", self._test_ollama)" in src
    assert "\"Ollama is not running\"" not in src


def test_talk_console_line_says_llama_server():
    src = _source("talk.py")
    assert '"Conversation: Local (llama-server on this computer)"' in src
    assert "Local (Ollama on this computer)" not in src


# ---------------------------------------------------------------------------
# LocalError and ResearchError messages shown to the user
# ---------------------------------------------------------------------------
def _local_error(monkeypatch, raised):
    def fake_urlopen(req, timeout=None):
        raise raised
    monkeypatch.setattr(local_chat.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(local_chat.LocalError) as info:
        REAL_LOCAL_REQUEST("/api/tags")
    return str(info.value)


def test_local_not_running_message_names_llama_server(monkeypatch):
    message = _local_error(monkeypatch, urllib.error.URLError(ConnectionRefusedError("refused")))
    assert message == "llama-server isn't running. Start llama-server and try again."


def test_local_too_slow_message_names_llama_server(monkeypatch):
    message = _local_error(monkeypatch, TimeoutError("slow"))
    assert message == "llama-server took too long to answer."


def test_local_server_error_message_names_llama_server(monkeypatch):
    message = _local_error(monkeypatch, urllib.error.HTTPError("u", 500, "err", {}, None))
    assert message == "llama-server returned an error."


def test_local_missing_model_message_points_at_models_ini(monkeypatch):
    def missing(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
    monkeypatch.setattr(local_chat.urllib.request, "urlopen", missing)
    with pytest.raises(local_chat.LocalError) as info:
        REAL_LOCAL_REQUEST("/api/chat", {"model": "some-model"})
    assert str(info.value) == "The model some-model isn't available. Add it to models.ini."


def test_research_not_running_message_names_llama_server(monkeypatch):
    def refuse(req, timeout=None):
        raise urllib.error.URLError(ConnectionRefusedError("refused"))
    monkeypatch.setattr(research.urllib.request, "urlopen", refuse)
    with pytest.raises(research.ResearchError) as info:
        research.post("/api/chat", {"model": "m"}, 5)
    assert str(info.value) == "llama-server isn't running. Start llama-server and try again."


def test_research_missing_model_message_points_at_models_ini(monkeypatch):
    def missing(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
    monkeypatch.setattr(research.urllib.request, "urlopen", missing)
    with pytest.raises(research.ResearchError) as info:
        research.post("/api/chat", {"model": "some-model"}, 5)
    assert str(info.value) == "The model some-model isn't available. Add it to models.ini."
