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
import conversations  # noqa: E402
import hindi       # noqa: E402
import local_chat  # noqa: E402
import settings    # noqa: E402
import websearch   # noqa: E402

GEMMA = settings.DEFAULT_LOCAL_MODEL
QWEN = "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M"
REAL_REQUEST = local_chat.request      # conftest replaces local_chat.request with a guard; this is the real one


# ---------------------------------------------------------------------------
# Engine choice: saved, validated, Claude by default
# ---------------------------------------------------------------------------
def test_engine_defaults_to_local():
    assert settings.engine() == "local"


def test_removed_gemini_engine_becomes_local():
    settings.PREFERENCES_FILE.write_text(json.dumps({"engine": "gemini"}), encoding="utf-8")
    assert settings.engine() == "local"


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


def test_list_models_reads_the_one_models_list(monkeypatch):
    calls = []

    def request(path, body=None, timeout=10):
        calls.append(path)
        return {"data": [{"id": "gemma.gguf", "aliases": [GEMMA], "architecture": {"input_modalities": ["text"]}},
                         {"id": "qwen.gguf", "aliases": ["qwen-local"]}]}
    monkeypatch.setattr(local_chat, "request", request)
    assert local_chat.list_models() == [GEMMA, "qwen-local"]
    assert calls == ["/v1/models"]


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
        if path == "/models/unload":
            self.unloads.append(body["model"])
            return {}
        self.bodies.append((body, timeout))
        return {"choices": [{"message": {"role": "assistant", "content": self.content}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4}}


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
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["stream"] is False
    assert "keep_alive" not in body and "options" not in body and "think" not in body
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
    saved = conversations.current()["turns"]          # kept in the conversation store
    assert len(saved) == 44
    assert saved[0]["text"] == "q0"


def test_history_is_restored_on_start(fake):
    conversations.append({"role": "user", "text": "earlier", "engine": "local", "model": GEMMA})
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
    settings.save_listen_language("en")      # English only: Gemma is not kept loaded for hearing
    chat = local_chat.LocalChat()
    chat.ask("one", "sys", GEMMA)
    chat.ask("two", "sys", QWEN)
    assert fake.unloads == [GEMMA]


def test_empty_answer_is_an_error_not_silence(fake):
    fake.content = "   "
    chat = local_chat.LocalChat()
    with pytest.raises(local_chat.LocalError, match="no answer"):
        chat.ask("hi", "sys", GEMMA)


def test_a_slow_ollama_is_a_timeout_error_not_a_down_one(monkeypatch):
    def slow(req, timeout=None):
        raise TimeoutError("timed out")
    monkeypatch.setattr(local_chat.urllib.request, "urlopen", slow)
    with pytest.raises(local_chat.LocalError, match="took too long"):
        REAL_REQUEST("/v1/chat/completions", {"model": GEMMA}, timeout=8)


def test_ollama_down_is_a_clear_error_with_no_other_model(monkeypatch, tmp_path):
    def down(path, body=None, timeout=10):
        raise local_chat.LocalError("Ollama isn't running. Start Ollama and try again.")
    monkeypatch.setattr(local_chat, "request", down)
    monkeypatch.setattr(local_chat, "HISTORY_FILE", tmp_path / "h.json")
    with pytest.raises(local_chat.LocalError, match="isn't running"):
        local_chat.LocalChat().ask("hi", "sys", GEMMA)


def test_a_hinglish_question_gets_the_devanagari_prompt_in_place_of_the_chat_prompt(fake, tmp_path, monkeypatch):
    monkeypatch.setattr(local_chat, "HERE", tmp_path)          # no about_me.txt in this test
    local_chat.LocalChat().turn("आज मौसम कैसा है?", "You are Friday.", GEMMA, name="Friday")

    system = fake.bodies[0][0]["messages"][0]["content"]
    assert system.startswith(hindi.HINGLISH_PROMPT.format(name="Friday"))
    assert "You are Friday." not in system
    assert fake.bodies[0][0]["messages"][-1] == {"role": "user", "content": "आज मौसम कैसा है?"}


def test_an_english_question_keeps_the_chat_prompt(fake):
    local_chat.LocalChat().turn("what is the weather", "You are Friday.", GEMMA)

    assert fake.bodies[0][0]["messages"][0]["content"] == "You are Friday.\n\n" + local_chat.LIMITS


def sequence(monkeypatch, *contents):
    """A fake Ollama that answers each chat call with the next content; returns the list of chat bodies."""
    bodies, queue = [], list(contents)

    def request(path, body=None, timeout=10):
        if path == "/models/unload":
            return {}
        bodies.append(body)
        return {"choices": [{"message": {"role": "assistant", "content": queue.pop(0)}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4}}
    monkeypatch.setattr(local_chat, "request", request)
    return bodies


@pytest.fixture
def here(monkeypatch, tmp_path):
    monkeypatch.setattr(local_chat, "HERE", tmp_path)          # no about_me.txt in these tests
    monkeypatch.setattr(local_chat, "HISTORY_FILE", tmp_path / "local_history.json")


# -- the no-tools note reaches a Hinglish question -------------------------------------

def test_a_hinglish_question_keeps_the_no_tools_note_when_search_is_not_offered(sequence_fake, here):
    system = "You are Friday." + "\n\n" + websearch.NO_TOOLS_NOTE
    local_chat.LocalChat().turn("आज मौसम कैसा है?", system, GEMMA, web=None)

    sent = sequence_fake[0]["messages"][0]["content"]
    assert websearch.NO_TOOLS_NOTE in sent
    assert sent.endswith(hindi.HINGLISH_RULES)


@pytest.fixture
def sequence_fake(monkeypatch):
    return sequence(monkeypatch, "मौसम साफ़ है।")


# -- the name in a Hinglish reply -------------------------------------------------------

def test_ask_passes_the_wake_name_to_the_hinglish_prompt_and_strips_it(monkeypatch, here):
    bodies = sequence(monkeypatch, "Nova: मौसम साफ़ है।")
    reply, _, _ = local_chat.LocalChat().ask("आज मौसम कैसा है?", "You are Friday.", GEMMA, name="Nova")

    assert "तुम Nova हो" in bodies[0]["messages"][0]["content"]
    assert reply == "मौसम साफ़ है."


# -- the repair call: checked, and its tokens counted -----------------------------------

ROMAN_ANSWER = "mausam saaf hai aur aap dekh sakte hain."


def test_a_rewrite_that_is_a_good_devanagari_answer_is_used_and_its_tokens_counted(monkeypatch, here):
    bodies = sequence(monkeypatch, ROMAN_ANSWER, "मौसम साफ़ है और आप देख सकते हैं।")
    turn = local_chat.LocalChat().turn("आज मौसम कैसा है?", "sys", GEMMA)

    assert len(bodies) == 2
    assert turn.reply == "मौसम साफ़ है और आप देख सकते हैं."
    assert (turn.tokens_in, turn.tokens_out) == (24, 8)


def test_a_rewrite_that_changes_a_code_block_is_not_used(monkeypatch, here):
    original = "mausam saaf hai aur aap dekh sakte hain.\n```python\nx = 1\n```"
    sequence(monkeypatch, original, "मौसम साफ़ है और आप देख सकते हैं।\n```python\nx = 2\n```")
    turn = local_chat.LocalChat().turn("आज मौसम कैसा है?", "sys", GEMMA)

    assert turn.reply == original


def test_a_rewrite_that_is_far_too_short_is_not_used(monkeypatch, here):
    sequence(monkeypatch, ROMAN_ANSWER, "मौसम साफ़ है।")
    turn = local_chat.LocalChat().turn("आज मौसम कैसा है?", "sys", GEMMA)

    assert turn.reply == ROMAN_ANSWER


def test_a_rewrite_with_a_preamble_is_checked_and_stripped(monkeypatch, here):
    sequence(monkeypatch, ROMAN_ANSWER, "मैं समझ गई। मौसम साफ़ है और आप देख सकते हैं।")
    turn = local_chat.LocalChat().turn("आज मौसम कैसा है?", "sys", GEMMA)

    assert turn.reply == "मौसम साफ़ है और आप देख सकते हैं."


def test_rewrite_checks_are_pure():
    assert local_chat.rewrite_ok("a ```x``` b", "") is False
    assert local_chat.rewrite_ok("मौसम है।", "मौसम है।") is True
    assert local_chat.rewrite_ok("mausam saaf hai", "मौसम साफ़ है") is True
