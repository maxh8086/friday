"""
Friday's client for llama-server, the local model server (LLAMA_SERVER_URL, default http://127.0.0.1:11434).

local_chat.py, research.py and hearing.py build OpenAI-format requests and read the replies with the helpers here.
Errors are the urllib exceptions, so the callers' except blocks keep working.
"""

import json
import os
import time
import urllib.error
import urllib.request

BASE = os.environ.get("LLAMA_SERVER_URL", "http://127.0.0.1:11434")
LOAD_UNLOAD_IGNORED = ("already running", "not running")    # llama-server's answers for a model already in that state


def _open(path, body=None, timeout=10):
    """GET when there is no body, otherwise POST JSON. Returns the parsed reply ({} when it is empty)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else {}


def call(path, body=None, timeout=10):
    """One request to a llama-server path: GET without a body, otherwise POST. Returns the parsed reply.
    HTTP 400 'not found' becomes 404 (the model is unknown). On /models/load and /models/unload, a 400 saying
    the model is already in that state returns {}. Raises urllib.error exceptions."""
    if body is None:
        return _open(path, None, timeout)
    ignore = LOAD_UNLOAD_IGNORED if path in ("/models/load", "/models/unload") else ()
    try:
        return _open(path, body, timeout)
    except urllib.error.HTTPError as error:
        text = _error_text(error)
        if error.code == 400 and any(word in text for word in ignore):
            return {}
        if error.code == 400 and "not found" in text:
            raise _not_found(path) from None
        raise


def stream_chat(body, timeout=10, on_delta=None, cancel=None):
    """A chat request streamed over /v1/chat/completions (stream and stream_options.include_usage are set here).
    Reads the server-sent events until data: [DONE]. Each delta dict (choices[0].delta) goes to on_delta as it
    arrives. Returns what reply() returns for the whole reply: content, tool_calls assembled from their deltas,
    tokens_in and tokens_out.
    timeout is the deadline for the whole reply, not per read. cancel (a threading.Event) is checked between
    events; when set, the response is closed and what arrived so far is returned. Errors are raised as call() raises them."""
    payload = dict(body, stream=True, stream_options={"include_usage": True})
    req = urllib.request.Request(BASE + "/v1/chat/completions", json.dumps(payload).encode(),
                                 {"Content-Type": "application/json"})
    deadline = time.monotonic() + timeout
    parts, calls, usage = [], {}, {}
    with urllib.request.urlopen(req, timeout=timeout) as response:
        for raw in response:
            if cancel is not None and cancel.is_set():
                break
            line = raw.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            text = line[len("data:"):].strip()
            if text == "[DONE]":
                break
            try:
                event = json.loads(text)
            except ValueError:
                continue
            usage = event.get("usage") or usage
            choice = (event.get("choices") or [{}])[0] or {}
            delta = choice.get("delta") or {}
            if delta.get("content"):
                parts.append(delta["content"])
            for part in delta.get("tool_calls") or []:
                entry = calls.setdefault(part.get("index", len(calls)), {"id": "", "name": "", "arguments": ""})
                entry["id"] = entry["id"] or part.get("id") or ""
                function = part.get("function") or {}
                entry["name"] = entry["name"] or function.get("name") or ""
                entry["arguments"] += function.get("arguments") or ""
            if delta and on_delta is not None:
                on_delta(delta)
            if time.monotonic() > deadline:
                raise TimeoutError("llama-server took too long to answer.")
    message = {"content": "".join(parts)}
    if calls:
        message["tool_calls"] = [{"id": entry["id"], "function": {"name": entry["name"],
                                                                  "arguments": entry["arguments"]}}
                                 for _, entry in sorted(calls.items(), key=lambda item: item[0])]
    return reply({"choices": [{"message": message}], "usage": usage})


def _error_text(error):
    try:
        return error.read().decode("utf-8", "replace").lower()
    except Exception:
        return ""


def _not_found(path):
    return urllib.error.HTTPError(BASE + path, 404, "Not Found", {}, None)


# ---------------------------------------------------------------------------
# Helpers the callers share
# ---------------------------------------------------------------------------
def model_name(entry):
    """The name Friday shows for a /v1/models entry: the hf.co/ alias if there is one, else the first alias,
    else the id."""
    aliases = entry.get("aliases") or []
    hf = [alias for alias in aliases if alias.startswith("hf.co/")]
    if hf:
        return hf[0]
    return aliases[0] if aliases else entry.get("id", "")


def capabilities(entry):
    """The capabilities of a /v1/models entry: completion and tools, plus vision and audio from its modalities."""
    caps = ["completion", "tools"]
    modalities = (entry.get("architecture") or {}).get("input_modalities") or []
    if "image" in modalities:
        caps.append("vision")
    if "audio" in modalities:
        caps.append("audio")
    return caps


def parsed(value):
    """Tool arguments as an object. A JSON string is parsed; anything that is not a JSON object becomes {}."""
    if isinstance(value, dict):
        return value
    try:
        result = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return result if isinstance(result, dict) else {}


def reply(payload):
    """A chat reply read into: content (text, '' when none), tool_calls ([{"id", "function": {"name",
    "arguments" as an object}}]; reasoning_content is never used), tokens_in and tokens_out."""
    choice = (payload.get("choices") or [{}])[0] or {}
    message = choice.get("message") or {}
    calls = []
    for n, call_ in enumerate(message.get("tool_calls") or [], start=1):
        fn = call_.get("function") or {}
        calls.append({"id": call_.get("id") or f"call_{n}",
                      "function": {"name": fn.get("name", ""), "arguments": parsed(fn.get("arguments"))}})
    usage = payload.get("usage") or {}
    return {"content": message.get("content") or "", "tool_calls": calls,
            "tokens_in": int(usage.get("prompt_tokens") or 0), "tokens_out": int(usage.get("completion_tokens") or 0)}


def assistant_message(content, calls):
    """An assistant message for the history. Its tool calls go back in OpenAI form, arguments as JSON text.
    calls are the tool_calls that reply() returned (or built the same way)."""
    message = {"role": "assistant", "content": content or ""}
    if calls:
        message["tool_calls"] = [{"id": call_["id"], "type": "function", "function": {
            "name": call_["function"].get("name", ""),
            "arguments": json.dumps(call_["function"].get("arguments") or {})}} for call_ in calls]
    return message


def tool_message(call_id, name, content):
    """A tool result, pointing at the call it answers by its id."""
    return {"role": "tool", "tool_call_id": call_id, "name": name, "content": content}


def user_content(text, audio=()):
    """The content of a user message: the text alone, or with base64 WAV clips as input_audio parts before it."""
    if not audio:
        return text
    return [{"type": "input_audio", "input_audio": {"data": clip, "format": "wav"}} for clip in audio] \
        + [{"type": "text", "text": text}]
