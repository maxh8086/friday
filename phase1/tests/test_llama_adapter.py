"""
llama.py: Friday's calls to the local model server. Fake urlopen only: no network, no real server.

Run from phase1:   .venv\\Scripts\\python.exe -m pytest tests\\test_llama_adapter.py -q -p no:cacheprovider
"""

import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import llama        # noqa: E402
import local_chat   # noqa: E402
import research     # noqa: E402

REAL_REQUEST = local_chat.request      # conftest replaces local_chat.request with a guard; this is the real one
HF = "hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M"
GGUF = "/models/gemma-4-E4B-it-Q4_K_M.gguf"
OLLAMA_VERSION = {"version": "0.12.0"}
DONE = {"choices": [{"message": {"role": "assistant", "content": "ok"}}],
        "usage": {"prompt_tokens": 3, "completion_tokens": 1}}
LLAMA_MODELS = {"data": [
    {"id": GGUF, "aliases": [HF, "gemma-local"],
     "architecture": {"input_modalities": ["text", "image", "audio"]}},
    {"id": "qwen3.5-9b.gguf", "aliases": ["qwen-local"], "architecture": {"input_modalities": ["text"]}},
    {"id": "plain.gguf", "aliases": [], "architecture": {"input_modalities": ["text"]}},
]}


class FakeResponse:
    def __init__(self, payload):
        self.raw = json.dumps(payload).encode()

    def read(self):
        return self.raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeServer:
    """Stands in for urllib.request.urlopen. A route is a function(body) -> (status, payload), or it raises."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def __call__(self, req, timeout=None):
        path = req.full_url[len(llama.BASE):]
        body = json.loads(req.data) if req.data else None
        self.calls.append((path, body, timeout))
        handler = self.routes.get(path)
        if handler is None:
            raise AssertionError(f"unexpected request to {path}")
        status, payload = handler(body)
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "error", {},
                                         io.BytesIO(json.dumps(payload).encode()))
        return FakeResponse(payload)

    def paths(self):
        return [path for path, _, _ in self.calls]


def ok(payload):
    return lambda body: (200, payload)


def missing(body):
    return 404, "not found"


def capture(payload):
    seen = []

    def handler(body):
        seen.append(body)
        return 200, payload
    return handler, seen


LLAMA = {"/api/version": missing, "/v1/models": ok(LLAMA_MODELS)}
OLLAMA = {"/api/version": ok(OLLAMA_VERSION)}


@pytest.fixture(autouse=True)
def fresh_probe():
    llama._PROBE.update(kind=None, at=0.0)
    yield
    llama._PROBE.update(kind=None, at=0.0)


@pytest.fixture
def server(monkeypatch):
    def install(routes):
        fake = FakeServer(routes)
        monkeypatch.setattr(llama.urllib.request, "urlopen", fake)
        return fake
    return install


# ---------------------------------------------------------------------------
# Ollama passthrough and the probe
# ---------------------------------------------------------------------------
def test_ollama_passthrough_sends_path_and_body_unchanged(server):
    body = {"model": "m", "messages": [{"role": "user", "content": "hi"}], "think": False}
    fake = server({**OLLAMA, "/api/chat": ok({"message": {"role": "assistant", "content": "hi"}})})
    assert llama.call("/api/chat", body, timeout=7) == {"message": {"role": "assistant", "content": "hi"}}
    assert fake.calls[-1] == ("/api/chat", body, 7)


def test_ollama_get_is_returned_as_is(server):
    server({**OLLAMA, "/api/tags": ok({"models": [{"name": "ollama-model"}]})})
    assert llama.call("/api/tags") == {"models": [{"name": "ollama-model"}]}


def test_probe_is_remembered_for_30_seconds(server, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(llama, "_now", lambda: clock[0])
    fake = server({**OLLAMA, "/api/tags": ok({"models": []})})
    llama.call("/api/tags")
    llama.call("/api/tags")
    assert fake.paths().count("/api/version") == 1
    clock[0] += 31
    llama.call("/api/tags")
    assert fake.paths().count("/api/version") == 2


def test_connection_error_from_the_probe_is_raised_and_not_remembered(server):
    state = {"n": 0}

    def down_then_up(body):
        state["n"] += 1
        if state["n"] == 1:
            raise urllib.error.URLError(ConnectionRefusedError("refused"))
        return 200, OLLAMA_VERSION
    server({"/api/version": down_then_up, "/api/tags": ok({"models": []})})
    with pytest.raises(urllib.error.URLError):
        llama.call("/api/tags")
    assert llama.call("/api/tags") == {"models": []}


# ---------------------------------------------------------------------------
# llama-server translation: one test per rule
# ---------------------------------------------------------------------------
def test_tags_name_each_model_by_hf_alias_then_first_alias_then_id(server):
    server(LLAMA)
    assert llama.call("/api/tags") == {"models": [{"name": HF}, {"name": "qwen-local"}, {"name": "plain.gguf"}]}


def test_show_lists_completion_and_tools_plus_vision_and_audio(server):
    server(LLAMA)
    assert llama.call("/api/show", {"model": HF}) == {"capabilities": ["completion", "tools", "vision", "audio"]}
    assert llama.call("/api/show", {"model": "qwen-local"}) == {"capabilities": ["completion", "tools"]}
    assert llama.call("/api/show", {"model": GGUF}) == {"capabilities": ["completion", "tools", "vision", "audio"]}


def test_show_unknown_model_is_404(server):
    server(LLAMA)
    with pytest.raises(urllib.error.HTTPError) as info:
        llama.call("/api/show", {"model": "nope"})
    assert info.value.code == 404


def test_generate_keep_alive_zero_unloads(server):
    fake = server({**LLAMA, "/models/unload": ok({"success": True})})
    assert llama.call("/api/generate", {"model": HF, "keep_alive": 0}, timeout=30) == {}
    assert fake.calls[-1][:2] == ("/models/unload", {"model": HF})


def test_generate_otherwise_loads(server):
    fake = server({**LLAMA, "/models/load": ok({"success": True})})
    assert llama.call("/api/generate", {"model": HF, "keep_alive": "10m", "options": {"num_ctx": 16384}}) == {}
    assert fake.calls[-1][:2] == ("/models/load", {"model": HF})


def test_generate_ignores_already_running_and_not_running(server):
    # the exact bodies llama-server sends for a model that is already loaded / already unloaded
    running = {"error": {"code": 400, "message": "model is already running", "type": "invalid_request_error"}}
    not_running = {"error": {"code": 400, "message": "model is not running", "type": "invalid_request_error"}}
    server({**LLAMA, "/models/load": lambda b: (400, running),
            "/models/unload": lambda b: (400, not_running)})
    assert llama.call("/api/generate", {"model": HF}) == {}
    assert llama.call("/api/generate", {"model": HF, "keep_alive": 0}) == {}


def test_generate_unknown_model_is_404(server):
    server({**LLAMA, "/models/load": lambda b: (400, "model 'x' not found")})
    with pytest.raises(urllib.error.HTTPError) as info:
        llama.call("/api/generate", {"model": "x"})
    assert info.value.code == 404


def test_chat_body_has_only_the_fields_llama_server_takes(server):
    handler, seen = capture(DONE)
    server({**LLAMA, "/v1/chat/completions": handler})
    tools = [{"type": "function", "function": {"name": "web_search"}}]
    llama.call("/api/chat", {"model": HF, "messages": [{"role": "user", "content": "hi"}], "stream": False,
                             "think": False, "keep_alive": "10m",
                             "options": {"num_ctx": 16384, "num_predict": -1, "temperature": 0.2},
                             "tools": tools})
    assert seen[0] == {"model": HF, "messages": [{"role": "user", "content": "hi"}], "stream": False,
                       "chat_template_kwargs": {"enable_thinking": False}, "temperature": 0.2, "tools": tools}


def test_chat_sends_no_token_limit_and_think_absent_means_no_template(server):
    handler, seen = capture(DONE)
    server({**LLAMA, "/v1/chat/completions": handler})
    llama.call("/api/chat", {"model": HF, "messages": [], "options": {"num_predict": 256}})
    assert seen[0] == {"model": HF, "messages": [], "stream": False}
    assert not {"max_tokens", "max_completion_tokens", "n_predict"} & set(seen[0])
    llama.call("/api/chat", {"model": HF, "messages": [], "think": True})
    assert seen[1]["chat_template_kwargs"] == {"enable_thinking": True}


def test_images_become_input_audio_parts_before_the_text(server):
    handler, seen = capture(DONE)
    server({**LLAMA, "/v1/chat/completions": handler})
    llama.call("/api/chat", {"model": HF, "messages": [{"role": "user", "content": "say it", "images": ["QUJD"]}]})
    assert seen[0]["messages"] == [{"role": "user", "content": [
        {"type": "input_audio", "input_audio": {"data": "QUJD", "format": "wav"}},
        {"type": "text", "text": "say it"}]}]


def test_assistant_calls_go_out_with_json_arguments_and_kept_or_new_ids(server):
    handler, seen = capture(DONE)
    server({**LLAMA, "/v1/chat/completions": handler})
    llama.call("/api/chat", {"model": HF, "messages": [
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "keep-me", "function": {"name": "web_search", "arguments": {"query": "weather"}}},
            {"function": {"name": "web_search", "arguments": {"query": "news"}}}]},
        {"role": "tool", "tool_name": "web_search", "content": "r1"},
        {"role": "tool", "tool_name": "web_search", "content": "r2"}]})
    msgs = seen[0]["messages"]
    assert msgs[1]["tool_calls"] == [
        {"id": "keep-me", "type": "function",
         "function": {"name": "web_search", "arguments": json.dumps({"query": "weather"})}},
        {"id": "call_2", "type": "function",
         "function": {"name": "web_search", "arguments": json.dumps({"query": "news"})}}]


def test_tool_results_point_at_their_calls_in_order(server):
    handler, seen = capture(DONE)
    server({**LLAMA, "/v1/chat/completions": handler})
    llama.call("/api/chat", {"model": HF, "messages": [
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "keep-me", "function": {"name": "web_search", "arguments": {"query": "weather"}}},
            {"function": {"name": "web_search", "arguments": {"query": "news"}}}]},
        {"role": "tool", "tool_name": "web_search", "content": "r1"},
        {"role": "tool", "tool_name": "web_search", "content": "r2"}]})
    msgs = seen[0]["messages"]
    assert msgs[1] == {"role": "tool", "tool_call_id": "keep-me", "content": "r1"}
    assert msgs[2] == {"role": "tool", "tool_call_id": "call_2", "content": "r2"}


def test_reply_maps_content_calls_arguments_and_token_counts(server):
    payload = {"choices": [{"message": {"role": "assistant", "content": None,
                                        "reasoning_content": "private thought",
                                        "tool_calls": [
                                            {"id": "c1", "type": "function", "function": {
                                                "name": "web_search", "arguments": "{\"query\": \"x\"}"}},
                                            {"id": "c2", "type": "function", "function": {
                                                "name": "web_search", "arguments": "not json"}}]}}],
               "usage": {"prompt_tokens": 11, "completion_tokens": 4}}
    server({**LLAMA, "/v1/chat/completions": ok(payload)})
    assert llama.call("/api/chat", {"model": HF, "messages": []}) == {
        "message": {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "function": {"name": "web_search", "arguments": {"query": "x"}}},
            {"id": "c2", "function": {"name": "web_search", "arguments": {}}}]},
        "prompt_eval_count": 11, "eval_count": 4}


def test_reply_without_calls_has_no_tool_calls_key_and_no_reasoning(server):
    payload = {"choices": [{"message": {"role": "assistant", "content": "plain", "reasoning_content": "hidden"}}]}
    server({**LLAMA, "/v1/chat/completions": ok(payload)})
    reply = llama.call("/api/chat", {"model": HF, "messages": []})
    assert reply["message"] == {"role": "assistant", "content": "plain"}


def test_chat_model_not_found_becomes_404(server):
    server({**LLAMA, "/v1/chat/completions": lambda b: (400, "model 'x' not found")})
    with pytest.raises(urllib.error.HTTPError) as info:
        llama.call("/api/chat", {"model": "x", "messages": []})
    assert info.value.code == 404


def test_any_other_path_is_404(server):
    server(LLAMA)
    with pytest.raises(urllib.error.HTTPError) as info:
        llama.call("/api/embed", {"model": HF})
    assert info.value.code == 404


# ---------------------------------------------------------------------------
# Whole round trips through the app's own code
# ---------------------------------------------------------------------------
def test_full_tool_round_trip_through_local_chat(server, monkeypatch):
    monkeypatch.setattr(local_chat, "request", REAL_REQUEST)
    seen = []

    def chat(body):
        seen.append(body)
        if len(seen) == 1:
            return 200, {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [
                {"id": "t1", "type": "function",
                 "function": {"name": "web_search", "arguments": "{\"query\": \"weather\"}"}}]}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2}}
        return 200, {"choices": [{"message": {"role": "assistant", "content": "It is sunny.",
                                              "reasoning_content": "hidden"}}],
                     "usage": {"prompt_tokens": 9, "completion_tokens": 3}}
    server({**LLAMA, "/v1/chat/completions": chat})
    searched = []

    def search(query):
        searched.append(query)
        return "RESULT TEXT", ["https://example.com/weather"]
    turn = local_chat.LocalChat().turn("weather?", "You are Friday.", HF,
                                       web=local_chat.Web(mode="auto", search=search))
    assert turn.reply == "It is sunny."
    assert searched == ["weather"]
    assert turn.sources == ["https://example.com/weather"]
    assert (turn.tokens_in, turn.tokens_out) == (14, 5)
    first, second = seen
    assert first["tools"][0]["function"]["name"] == "web_search"
    assert first["chat_template_kwargs"] == {"enable_thinking": False}
    assert "keep_alive" not in second and "options" not in second
    assert second["messages"][-2] == {"role": "assistant", "content": "", "tool_calls": [
        {"id": "t1", "type": "function", "function": {"name": "web_search", "arguments": "{\"query\": \"weather\"}"}}]}
    assert second["messages"][-1] == {"role": "tool", "tool_call_id": "t1", "content": "RESULT TEXT"}


def test_research_post_translates_through_llama(server):
    handler, seen = capture(DONE)
    server({**LLAMA, "/v1/chat/completions": handler})
    reply = research.post("/api/chat", {"model": HF, "messages": [], "think": False}, 5)
    assert reply["message"] == {"role": "assistant", "content": "ok"}
    assert seen[0]["chat_template_kwargs"] == {"enable_thinking": False}
