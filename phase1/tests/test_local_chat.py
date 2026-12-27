"""
The Local engine (local_chat.py, settings.py engine functions) and the model name on each reply.
Fake Ollama only: no network, nothing written outside tmp_path (conftest isolates preferences).

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_local_chat.py
"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import local_chat  # noqa: E402
import settings    # noqa: E402

GEMMA = settings.DEFAULT_LOCAL_MODEL
QWEN = "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"


# ---------------------------------------------------------------------------
# Engine choice: saved, validated, Claude by default
# ---------------------------------------------------------------------------
def test_engine_defaults_to_claude():
    assert settings.engine() == "claude"


def test_removed_gemini_engine_becomes_claude():
    settings.PREFERENCES_FILE.write_text(json.dumps({"engine": "gemini"}), encoding="utf-8")
    assert settings.engine() == "claude"


def test_engine_choice_persists_and_rejects_unknown(monkeypatch):
    settings.save_engine("local")
    assert settings.engine() == "local"
    with pytest.raises(ValueError):
        settings.save_engine("gemini")
    assert settings.engine() == "local"


def test_local_model_default_and_saved_choice():
    assert settings.local_model() == GEMMA
    settings.save_local_model(QWEN)
    assert settings.local_model() == QWEN


def test_default_claude_model_persists_and_rejects_unknown():
    assert settings.claude_model() == "haiku"
    settings.save_claude_model("sonnet")
    assert settings.claude_model() == "sonnet"
    with pytest.raises(ValueError):
        settings.save_claude_model("opus")
    assert settings.claude_model() == "sonnet"


def test_status_lists_the_models_when_ollama_runs(monkeypatch):
    monkeypatch.setattr(local_chat, "list_models", lambda: [GEMMA])
    assert local_chat.status() == {"running": True, "models": [GEMMA], "message": ""}


def test_status_says_when_ollama_is_down_without_raising(monkeypatch):
    def down():
        raise local_chat.LocalError("Ollama isn't running. Start Ollama and try again.")
    monkeypatch.setattr(local_chat, "list_models", down)
    assert local_chat.status() == {"running": False, "models": [],
                                   "message": "Ollama isn't running. Start Ollama and try again."}


# ---------------------------------------------------------------------------
# Model list: only chat models (completion), embedding models skipped
# ---------------------------------------------------------------------------
def test_only_models_with_completion_are_offered():
    names = [GEMMA, "nomic-embed", QWEN]
    caps = {GEMMA: ["completion", "vision"], "nomic-embed": ["embedding"], QWEN: ["completion"]}
    assert local_chat.usable_models(names, caps) == [GEMMA, QWEN]


def test_list_models_reads_tags_then_capabilities(monkeypatch):
    calls = []

    def request(path, body=None, timeout=10):
        calls.append(path)
        if path == "/api/tags":
            return {"models": [{"name": GEMMA}, {"name": "nomic-embed"}]}
        return {"capabilities": ["embedding"]} if body["model"] == "nomic-embed" else {"capabilities": ["completion"]}
    monkeypatch.setattr(local_chat, "request", request)
    assert local_chat.list_models() == [GEMMA]
    assert calls[0] == "/api/tags"


def test_list_models_says_when_ollama_is_down(monkeypatch):
    def down(path, body=None, timeout=10):
        raise local_chat.LocalError("Ollama isn't running. Start Ollama and try again.")
    monkeypatch.setattr(local_chat, "request", down)
    with pytest.raises(local_chat.LocalError, match="isn't running"):
        local_chat.list_models()


# ---------------------------------------------------------------------------
# The model name shown on each reply
# ---------------------------------------------------------------------------
def test_friendly_names_for_local_models():
    assert local_chat.friendly_name(GEMMA) == "Gemma 4 E4B (local)"
    assert local_chat.friendly_name(QWEN) == "Qwen3.5 9B (local)"


@pytest.mark.parametrize("route,model,expected", [
    ("instant", "", "instant"),
    ("claude", "haiku", "Claude Haiku"),
    ("claude", "sonnet", "Claude Sonnet"),
    ("local", GEMMA, "Gemma 4 E4B (local)"),
    ("research", GEMMA + "|" + QWEN, "research: Gemma 4 E4B + Qwen3.5 9B"),
])
def test_each_route_has_its_label(route, model, expected):
    assert local_chat.route_label(route, model) == expected


# ---------------------------------------------------------------------------
# The Local conversation
# ---------------------------------------------------------------------------
class FakeChat:
    def __init__(self, content="hello back"):
        self.content = content
        self.bodies = []
        self.unloads = []

    def __call__(self, path, body=None, timeout=10):
        if path == "/api/generate":
            self.unloads.append(body["model"])
            return {"done": True}
        self.bodies.append((body, timeout))
        return {"message": {"role": "assistant", "content": self.content},
                "prompt_eval_count": 12, "eval_count": 4}


@pytest.fixture
def fake(monkeypatch, tmp_path):
    fake = FakeChat()
    monkeypatch.setattr(local_chat, "request", fake)
    monkeypatch.setattr(local_chat, "HISTORY_FILE", tmp_path / "local_history.json")
    return fake


def test_local_ask_sends_no_cloud_call_and_the_right_options(fake):
    chat = local_chat.LocalChat()
    reply, tokens_in, tokens_out = chat.ask("hi", "You are Friday.", GEMMA, context="ctx")
    assert reply == "hello back"
    assert (tokens_in, tokens_out) == (12, 4)
    body, timeout = fake.bodies[0]
    assert body["model"] == GEMMA
    assert body["think"] is False
    assert body["keep_alive"] == "10m"
    assert body["options"]["num_ctx"] == 16384
    assert body["options"]["num_predict"] == -1
    assert timeout == 180
    assert body["messages"][0]["role"] == "system"
    assert "You are Friday." in body["messages"][0]["content"] and "ctx" in body["messages"][0]["content"]
    assert body["messages"][-1] == {"role": "user", "content": "hi"}


def test_history_keeps_the_last_twenty_turns_and_is_saved(fake):
    chat = local_chat.LocalChat()
    for i in range(22):
        chat.ask(f"q{i}", "sys", GEMMA)
    body, _ = fake.bodies[-1]
    assert len(body["messages"]) == 1 + 40 + 1          # system, 20 turns, the new question
    saved = json.loads(local_chat.HISTORY_FILE.read_text(encoding="utf-8"))
    assert len(saved) == 40
    assert saved[0]["content"] == "q2"


def test_history_is_restored_on_start(fake):
    local_chat.HISTORY_FILE.write_text(json.dumps([{"role": "user", "content": "earlier"}]), encoding="utf-8")
    chat = local_chat.LocalChat()
    chat.ask("now", "sys", GEMMA)
    assert fake.bodies[0][0]["messages"][1] == {"role": "user", "content": "earlier"}


def test_new_conversation_clears_history(fake):
    chat = local_chat.LocalChat()
    chat.ask("hi", "sys", GEMMA)
    chat.new_conversation()
    assert not local_chat.HISTORY_FILE.exists() or json.loads(local_chat.HISTORY_FILE.read_text("utf-8")) == []
    chat.ask("again", "sys", GEMMA)
    assert fake.bodies[-1][0]["messages"][1:] == [{"role": "user", "content": "again"}]


def test_changing_the_model_unloads_the_previous_one(fake):
    chat = local_chat.LocalChat()
    chat.ask("one", "sys", GEMMA)
    chat.ask("two", "sys", QWEN)
    assert fake.unloads == [GEMMA]


def test_empty_answer_is_an_error_not_silence(fake):
    fake.content = "   "
    chat = local_chat.LocalChat()
    with pytest.raises(local_chat.LocalError, match="no answer"):
        chat.ask("hi", "sys", GEMMA)


def test_ollama_down_is_a_clear_error_with_no_other_model(monkeypatch, tmp_path):
    def down(path, body=None, timeout=10):
        raise local_chat.LocalError("Ollama isn't running. Start Ollama and try again.")
    monkeypatch.setattr(local_chat, "request", down)
    monkeypatch.setattr(local_chat, "HISTORY_FILE", tmp_path / "h.json")
    with pytest.raises(local_chat.LocalError, match="isn't running"):
        local_chat.LocalChat().ask("hi", "sys", GEMMA)
