"""
Streaming for the Local engine: llama.stream_chat reads server-sent events, and LocalChat.turn(on_sentence=...)
hands each complete sentence out as it is written. Fake llama layer only: no network, no real server.

Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_stream_local.py
"""

import json
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import conversations  # noqa: E402
import llama          # noqa: E402
import local_chat     # noqa: E402

REAL_STREAM_CHAT = llama.stream_chat   # conftest guards llama.stream_chat (no real model); these tests call the real one


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------
class FakeResponse:
    """A urlopen result: iterating yields the SSE lines; close() is recorded; lines_read counts what was read."""

    def __init__(self, lines):
        self.lines = [line.encode("utf-8") for line in lines]
        self.closed = False
        self.lines_read = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def __iter__(self):
        for line in self.lines:
            self.lines_read += 1
            yield line

    def close(self):
        self.closed = True


def sse(*events):
    """SSE lines for the given chunk objects, then the [DONE] marker, as the server writes them."""
    lines = []
    for event in events:
        lines += ["data: " + json.dumps(event) + "\n", "\n"]
    return lines + ["data: [DONE]\n", "\n"]


def delta_chunk(content=None, tool_calls=None):
    delta = {}
    if content is not None:
        delta["content"] = content
    if tool_calls is not None:
        delta["tool_calls"] = tool_calls
    return {"choices": [{"index": 0, "delta": delta}]}


def usage_chunk(prompt, completion):
    return {"choices": [], "usage": {"prompt_tokens": prompt, "completion_tokens": completion}}


def reply_of(content="", calls=(), tokens_in=1, tokens_out=1):
    """What llama.stream_chat returns: the same shape as llama.reply()."""
    return {"content": content, "tool_calls": list(calls), "tokens_in": tokens_in, "tokens_out": tokens_out}


def search_call(query, call_id="call_1"):
    return {"id": call_id, "function": {"name": "web_search", "arguments": {"query": query}}}


class Recorder:
    """Stands in for llama.urllib.request.urlopen: remembers each request body and returns the fake response."""

    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.bodies = []
        self.timeouts = []

    def __call__(self, req, timeout=None):
        self.bodies.append(json.loads(req.data.decode("utf-8")))
        self.timeouts.append(timeout)
        if self.error is not None:
            raise self.error
        return self.response


@pytest.fixture
def chat_env(monkeypatch):
    """A LocalChat with no real request: the test sets local_chat.request or llama.stream_chat as it needs."""
    conversations.create()
    calls = {"request": [], "stream": []}

    def no_request(path, body=None, timeout=10):
        raise AssertionError("request was not expected")

    def no_stream(body, timeout=10, on_delta=None, cancel=None):
        raise AssertionError("stream_chat was not expected")

    monkeypatch.setattr(local_chat, "request", no_request)
    monkeypatch.setattr(llama, "stream_chat", no_stream)
    return calls


def plain_reply(content):
    return {"choices": [{"message": {"content": content}}], "usage": {"prompt_tokens": 2, "completion_tokens": 3}}


# ---------------------------------------------------------------------------
# llama.stream_chat: SSE parsing, usage, cancel, deadline, errors
# ---------------------------------------------------------------------------
def test_sse_content_is_assembled_and_deltas_are_called_back(monkeypatch):
    response = FakeResponse(sse(delta_chunk(content="Hel"), delta_chunk(content="lo."), usage_chunk(7, 4)))
    recorder = Recorder(response)
    monkeypatch.setattr(llama.urllib.request, "urlopen", recorder)
    seen = []
    result = REAL_STREAM_CHAT({"model": "m", "messages": []}, timeout=30, on_delta=seen.append)
    assert result == {"content": "Hello.", "tool_calls": [], "tokens_in": 7, "tokens_out": 4}
    assert [delta["content"] for delta in seen] == ["Hel", "lo."]
    assert response.closed
    assert recorder.timeouts == [30]


def test_request_body_asks_for_a_stream_with_usage(monkeypatch):
    recorder = Recorder(FakeResponse(sse(delta_chunk(content="Hi."))))
    monkeypatch.setattr(llama.urllib.request, "urlopen", recorder)
    REAL_STREAM_CHAT({"model": "m", "messages": [], "stream": False, "temperature": 0}, timeout=5)
    body = recorder.bodies[0]
    assert body["stream"] is True
    assert body["stream_options"] == {"include_usage": True}
    assert body["model"] == "m" and body["temperature"] == 0


def test_tool_call_deltas_are_assembled_by_index(monkeypatch):
    response = FakeResponse(sse(
        delta_chunk(tool_calls=[{"index": 0, "id": "call_a", "function": {"name": "web_search", "arguments": ""}}]),
        delta_chunk(tool_calls=[{"index": 0, "function": {"arguments": "{\"query\": \"wea"}}]),
        delta_chunk(tool_calls=[{"index": 0, "function": {"arguments": "ther\"}"}}]),
        usage_chunk(9, 2),
    ))
    monkeypatch.setattr(llama.urllib.request, "urlopen", Recorder(response))
    result = REAL_STREAM_CHAT({"model": "m", "messages": []}, timeout=30)
    assert result["content"] == ""
    assert result["tool_calls"] == [{"id": "call_a", "function": {"name": "web_search",
                                                                  "arguments": {"query": "weather"}}}]
    assert (result["tokens_in"], result["tokens_out"]) == (9, 2)


def test_cancel_closes_the_response_and_returns_what_arrived(monkeypatch):
    response = FakeResponse(sse(delta_chunk(content="One. "), delta_chunk(content="Two. "),
                                delta_chunk(content="Three."), usage_chunk(1, 1)))
    monkeypatch.setattr(llama.urllib.request, "urlopen", Recorder(response))
    cancel = threading.Event()

    def on_delta(delta):
        if delta.get("content") == "One. ":
            cancel.set()

    result = REAL_STREAM_CHAT({"model": "m", "messages": []}, timeout=30, on_delta=on_delta, cancel=cancel)
    assert result["content"] == "One. "
    assert response.closed
    assert response.lines_read < len(response.lines)


def test_deadline_applies_to_the_whole_reply(monkeypatch):
    response = FakeResponse(sse(delta_chunk(content="Slow. "), delta_chunk(content="Reply.")))
    monkeypatch.setattr(llama.urllib.request, "urlopen", Recorder(response))
    with pytest.raises(TimeoutError):
        REAL_STREAM_CHAT({"model": "m", "messages": []}, timeout=-1)
    assert response.closed


def test_http_errors_are_raised_as_before(monkeypatch):
    import urllib.error
    error = urllib.error.HTTPError("http://x", 500, "boom", {}, None)
    monkeypatch.setattr(llama.urllib.request, "urlopen", Recorder(error=error))
    with pytest.raises(urllib.error.HTTPError):
        REAL_STREAM_CHAT({"model": "m", "messages": []}, timeout=5)


# ---------------------------------------------------------------------------
# LocalChat.turn with on_sentence
# ---------------------------------------------------------------------------
def test_sentences_arrive_before_the_stream_ends(monkeypatch, chat_env):
    during = []

    def fake_stream(body, timeout=10, on_delta=None, cancel=None):
        on_delta({"content": "Hello there. "})
        on_delta({"content": "How are you"})
        during.extend(sentences)          # the stream is still open here
        on_delta({"content": " today?"})
        return reply_of("Hello there. How are you today?")

    sentences = []
    monkeypatch.setattr(llama, "stream_chat", fake_stream)
    turn = local_chat.LocalChat().turn("hi", "sys", "m", on_sentence=sentences.append)
    assert during == ["Hello there."]
    assert sentences == ["Hello there.", "How are you today?"]
    assert turn.reply == "Hello there. How are you today?"
    assert turn.streamed_chars == len("Hello there. How are you today?")


def test_stream_request_uses_the_same_messages_as_today(monkeypatch, chat_env):
    bodies = []

    def fake_stream(body, timeout=10, on_delta=None, cancel=None):
        bodies.append(body)
        return reply_of("Fine.")

    monkeypatch.setattr(llama, "stream_chat", fake_stream)
    local_chat.LocalChat().turn("how are you", "sys", "m", on_sentence=lambda text: None)
    assert bodies[0]["stream"] is False          # llama.stream_chat turns streaming on itself
    assert bodies[0]["messages"] == [{"role": "system", "content": "sys\n\n" + local_chat.LIMITS},
                                     {"role": "user", "content": "how are you"}]
    assert bodies[0]["chat_template_kwargs"] == {"enable_thinking": False}


def test_tool_call_round_passes_nothing(monkeypatch, chat_env):
    rounds = []

    def fake_stream(body, timeout=10, on_delta=None, cancel=None):
        rounds.append(len(rounds) + 1)
        if len(rounds) == 1:
            on_delta(delta_chunk(tool_calls=[{"index": 0, "id": "c1", "function": {"name": "web_search",
                                                                                   "arguments": "{\"query\":\"x\"}"}}]))
            return reply_of("", [search_call("x")])
        on_delta({"content": "Found it. "})
        on_delta({"content": "Done now."})
        return reply_of("Found it. Done now.")

    monkeypatch.setattr(llama, "stream_chat", fake_stream)
    passed = []
    web = local_chat.Web(mode="auto", search=lambda query: ("result text", ["http://x"]))
    turn = local_chat.LocalChat().turn("look it up", "sys", "m", web=web, on_sentence=passed.append)
    assert rounds == [1, 2]
    assert passed == ["Found it.", "Done now."]
    assert turn.searches == 1


def test_written_tool_call_is_never_passed(monkeypatch, chat_env):
    # the written call sits on its own line at the end, as TEXT_CALL expects; the first sentence must not be passed
    written = "Sure.\nweb_search{query: weather}"
    rounds = []

    def fake_stream(body, timeout=10, on_delta=None, cancel=None):
        rounds.append(len(rounds) + 1)
        if len(rounds) == 1:
            on_delta({"content": "Sure.\n"})
            on_delta({"content": "web_search{query: weather}"})
            return reply_of(written)
        on_delta({"content": "It is sunny."})
        return reply_of("It is sunny.")

    passed = []
    web = local_chat.Web(mode="auto", search=lambda query: ("result", []))
    monkeypatch.setattr(llama, "stream_chat", fake_stream)
    turn = local_chat.LocalChat().turn("weather?", "sys", "m", web=web, on_sentence=passed.append)
    assert rounds == [1, 2]
    assert passed == ["It is sunny."]
    assert turn.reply == "It is sunny."


def test_text_that_starts_like_a_tool_call_passes_nothing(monkeypatch, chat_env):
    def fake_stream(body, timeout=10, on_delta=None, cancel=None):
        on_delta({"content": "{\"a\": 1}. "})
        on_delta({"content": "Second sentence here."})
        return reply_of("{\"a\": 1}. Second sentence here.")

    passed = []
    monkeypatch.setattr(llama, "stream_chat", fake_stream)
    local_chat.LocalChat().turn("json please", "sys", "m", on_sentence=passed.append)
    assert passed == []


def test_code_fence_stops_what_is_passed(monkeypatch, chat_env):
    def fake_stream(body, timeout=10, on_delta=None, cancel=None):
        on_delta({"content": "First one. Second one. "})
        on_delta({"content": "```python\nprint(1)\n```"})
        return reply_of("First one. Second one. ```python\nprint(1)\n```")

    passed = []
    monkeypatch.setattr(llama, "stream_chat", fake_stream)
    turn = local_chat.LocalChat().turn("code", "sys", "m", on_sentence=passed.append)
    assert passed == ["First one."]
    assert turn.streamed_chars == len("First one.")


def test_hinglish_does_not_stream(monkeypatch, chat_env):
    requests = []

    def fake_request(path, body=None, timeout=10):
        requests.append(body)
        return plain_reply("नमस्ते, मैं ठीक हूँ।")

    def no_stream(body, timeout=10, on_delta=None, cancel=None):
        raise AssertionError("Hindi must not stream")

    monkeypatch.setattr(local_chat, "request", fake_request)
    monkeypatch.setattr(llama, "stream_chat", no_stream)
    passed = []
    turn = local_chat.LocalChat().turn("आप कैसे हैं?", "sys", "m", on_sentence=passed.append)
    assert passed == []
    assert requests[0]["stream"] is False
    assert turn.streamed_chars == 0


def test_without_on_sentence_the_request_is_as_before(monkeypatch, chat_env):
    requests = []

    def fake_request(path, body=None, timeout=10):
        requests.append((path, body, timeout))
        return plain_reply("Hello.")

    def no_stream(body, timeout=10, on_delta=None, cancel=None):
        raise AssertionError("no streaming without on_sentence")

    monkeypatch.setattr(local_chat, "request", fake_request)
    monkeypatch.setattr(llama, "stream_chat", no_stream)
    turn = local_chat.LocalChat().turn("hi", "sys", "m")
    assert requests == [("/v1/chat/completions", {
        "model": "m", "messages": [{"role": "system", "content": "sys\n\n" + local_chat.LIMITS}, {"role": "user", "content": "hi"}],
        "stream": False, "chat_template_kwargs": {"enable_thinking": False}}, local_chat.TIMEOUT_SECONDS)]
    assert turn.reply == "Hello."
    assert turn.streamed_chars == 0


def test_stream_failing_before_anything_is_passed_falls_back(monkeypatch, chat_env):
    def failing_stream(body, timeout=10, on_delta=None, cancel=None):
        raise OSError("connection reset")

    requests = []

    def fake_request(path, body=None, timeout=10):
        requests.append(body)
        return plain_reply("Fallback answer.")

    monkeypatch.setattr(llama, "stream_chat", failing_stream)
    monkeypatch.setattr(local_chat, "request", fake_request)
    turn = local_chat.LocalChat().turn("hi", "sys", "m", on_sentence=lambda text: None)
    assert turn.reply == "Fallback answer."
    assert len(requests) == 1


def test_stream_failing_after_a_sentence_is_raised(monkeypatch, chat_env):
    def failing_stream(body, timeout=10, on_delta=None, cancel=None):
        on_delta({"content": "One. "})
        on_delta({"content": "Two."})
        raise OSError("connection reset")

    def fake_request(path, body=None, timeout=10):
        raise AssertionError("no fallback once text has been passed")

    monkeypatch.setattr(llama, "stream_chat", failing_stream)
    monkeypatch.setattr(local_chat, "request", fake_request)
    with pytest.raises(local_chat.LocalError):
        local_chat.LocalChat().turn("hi", "sys", "m", on_sentence=lambda text: None)


def test_streamed_chars_is_none_when_post_processing_changes_the_prefix(monkeypatch, chat_env):
    def fake_stream(body, timeout=10, on_delta=None, cancel=None):
        on_delta({"content": "Friday: Hi there. "})
        on_delta({"content": "How are you?"})
        return reply_of("Friday: Hi there. How are you?")

    passed = []
    monkeypatch.setattr(llama, "stream_chat", fake_stream)
    turn = local_chat.LocalChat().turn("hi", "sys", "m", name="Friday", on_sentence=passed.append)
    assert passed == ["Friday: Hi there.", "How are you?"]
    assert turn.reply == "Hi there. How are you?"
    assert turn.streamed_chars is None
