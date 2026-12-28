"""
llama.py: Friday's client for llama-server. Fake urlopen only: no network, no real server.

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


def capture(payload):
    seen = []

    def handler(body):
        seen.append(body)
        return 200, payload
    return handler, seen


LLAMA = {"/v1/models": ok(LLAMA_MODELS)}


@pytest.fixture
def server(monkeypatch):
    def install(routes):
        fake = FakeServer(routes)
        monkeypatch.setattr(llama.urllib.request, "urlopen", fake)
        return fake
    return install


# ---------------------------------------------------------------------------
# call(): the raw HTTP call to llama-server's own paths
# ---------------------------------------------------------------------------
def test_get_returns_the_raw_reply_and_never_asks_what_server_this_is(server):
    fake = server(LLAMA)
    assert llama.call("/v1/models") == LLAMA_MODELS
    assert fake.paths() == ["/v1/models"]


def test_post_sends_the_body_and_timeout_unchanged(server):
    handler, seen = capture(DONE)
    fake = server({"/v1/chat/completions": handler})
    body = {"model": HF, "messages": [{"role": "user", "content": "hi"}], "stream": False}
    assert llama.call("/v1/chat/completions", body, timeout=7) == DONE
    assert fake.calls[-1] == ("/v1/chat/completions", body, 7)


def test_connection_error_is_raised(server):
    def refuse(body):
        raise urllib.error.URLError(ConnectionRefusedError("refused"))
    server({"/v1/models": refuse})
    with pytest.raises(urllib.error.URLError):
        llama.call("/v1/models")


def test_load_and_unload_post_the_model_with_their_timeouts(server):
    fake = server({"/models/load": ok({"success": True}), "/models/unload": ok({"success": True})})
    assert llama.call("/models/load", {"model": HF}, timeout=120) == {"success": True}
    assert llama.call("/models/unload", {"model": HF}, timeout=30) == {"success": True}
    assert fake.calls == [("/models/load", {"model": HF}, 120), ("/models/unload", {"model": HF}, 30)]


def test_load_ignores_already_running_and_unload_ignores_not_running(server):
    # the exact bodies llama-server sends for a model that is already loaded / already unloaded
    running = {"error": {"code": 400, "message": "model is already running", "type": "invalid_request_error"}}
    not_running = {"error": {"code": 400, "message": "model is not running", "type": "invalid_request_error"}}
    server({"/models/load": lambda b: (400, running), "/models/unload": lambda b: (400, not_running)})
    assert llama.call("/models/load", {"model": HF}) == {}
    assert llama.call("/models/unload", {"model": HF}) == {}


def test_unknown_model_on_load_is_404(server):
    server({"/models/load": lambda b: (400, "model 'x' not found")})
    with pytest.raises(urllib.error.HTTPError) as info:
        llama.call("/models/load", {"model": "x"})
    assert info.value.code == 404


def test_unknown_model_on_chat_is_404(server):
    server({"/v1/chat/completions": lambda b: (400, "model 'x' not found")})
    with pytest.raises(urllib.error.HTTPError) as info:
        llama.call("/v1/chat/completions", {"model": "x", "messages": []})
    assert info.value.code == 404


def test_other_errors_are_raised_as_they_are(server):
    server({"/v1/chat/completions": lambda b: (500, "boom")})
    with pytest.raises(urllib.error.HTTPError) as info:
        llama.call("/v1/chat/completions", {"model": HF, "messages": []})
    assert info.value.code == 500


# ---------------------------------------------------------------------------
# Helpers the callers share
# ---------------------------------------------------------------------------
def test_display_name_is_the_hf_alias_then_first_alias_then_id():
    assert [llama.model_name(e) for e in LLAMA_MODELS["data"]] == [HF, "qwen-local", "plain.gguf"]


def test_capabilities_add_vision_and_audio_from_the_modalities():
    assert [llama.capabilities(e) for e in LLAMA_MODELS["data"]] == [
        ["completion", "tools", "vision", "audio"], ["completion", "tools"], ["completion", "tools"]]


def test_reply_reads_content_calls_with_object_arguments_and_counts():
    payload = {"choices": [{"message": {"role": "assistant", "content": None,
                                        "reasoning_content": "private thought",
                                        "tool_calls": [
                                            {"id": "c1", "type": "function", "function": {
                                                "name": "web_search", "arguments": "{\"query\": \"x\"}"}},
                                            {"id": "c2", "type": "function", "function": {
                                                "name": "web_search", "arguments": "not json"}}]}}],
               "usage": {"prompt_tokens": 11, "completion_tokens": 4}}
    assert llama.reply(payload) == {"content": "", "tool_calls": [
        {"id": "c1", "function": {"name": "web_search", "arguments": {"query": "x"}}},
        {"id": "c2", "function": {"name": "web_search", "arguments": {}}}],
        "tokens_in": 11, "tokens_out": 4}


def test_reply_gives_a_call_without_an_id_one_and_never_uses_reasoning():
    payload = {"choices": [{"message": {"content": "plain", "reasoning_content": "hidden", "tool_calls": [
        {"function": {"name": "web_search", "arguments": "{\"query\": \"y\"}"}}]}}]}
    result = llama.reply(payload)
    assert result["tool_calls"] == [{"id": "call_1", "function": {"name": "web_search", "arguments": {"query": "y"}}}]
    assert "hidden" not in json.dumps(result)
    plain = llama.reply({"choices": [{"message": {"content": "plain", "reasoning_content": "hidden"}}]})
    assert plain == {"content": "plain", "tool_calls": [], "tokens_in": 0, "tokens_out": 0}


def test_arguments_are_an_object_or_empty():
    assert llama.parsed('{"a": 1}') == {"a": 1}
    assert llama.parsed({"a": 2}) == {"a": 2}
    assert llama.parsed("[1, 2]") == {}
    assert llama.parsed("not json") == {}
    assert llama.parsed(None) == {}


def test_assistant_message_sends_arguments_as_json_text():
    calls = [{"id": "keep-me", "function": {"name": "web_search", "arguments": {"query": "weather"}}}]
    assert llama.assistant_message("", calls) == {"role": "assistant", "content": "", "tool_calls": [
        {"id": "keep-me", "type": "function",
         "function": {"name": "web_search", "arguments": json.dumps({"query": "weather"})}}]}
    assert llama.assistant_message("hi", []) == {"role": "assistant", "content": "hi"}


def test_tool_message_points_at_its_call():
    assert llama.tool_message("t1", "web_search", "r") == {
        "role": "tool", "tool_call_id": "t1", "name": "web_search", "content": "r"}


def test_user_content_puts_the_audio_before_the_text():
    assert llama.user_content("say it", ["QUJD"]) == [
        {"type": "input_audio", "input_audio": {"data": "QUJD", "format": "wav"}},
        {"type": "text", "text": "say it"}]
    assert llama.user_content("hi") == "hi"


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
    server({"/v1/chat/completions": chat})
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
    assert "think" not in first and "keep_alive" not in first and "options" not in first
    assert "keep_alive" not in second and "options" not in second
    assert second["messages"][-2] == {"role": "assistant", "content": "", "tool_calls": [
        {"id": "t1", "type": "function", "function": {"name": "web_search", "arguments": "{\"query\": \"weather\"}"}}]}
    assert second["messages"][-1] == {"role": "tool", "tool_call_id": "t1", "name": "web_search",
                                      "content": "RESULT TEXT"}


def test_research_post_is_the_raw_call(server):
    handler, seen = capture(DONE)
    server({"/v1/chat/completions": handler})
    body = {"model": HF, "messages": [], "stream": False}
    assert research.post("/v1/chat/completions", body, 5) == DONE
    assert seen == [body]
