"""
Friday's calls to the local model server. Friday sends Ollama-shaped requests (local_chat.py, research.py,
hearing.py). The server is either Ollama, which gets the requests unchanged, or llama-server, which gets them
translated here. Errors are the urllib exceptions, so the callers' except blocks keep working.

LLAMA_SERVER_URL overrides the address (default http://127.0.0.1:11434).
"""

import json
import os
import time
import urllib.error
import urllib.request

BASE = os.environ.get("LLAMA_SERVER_URL", "http://127.0.0.1:11434")
PROBE_SECONDS = 30                    # how long "Ollama or llama-server?" is remembered
_PROBE = {"kind": None, "at": 0.0}    # "ollama" or "llama"; a failed probe is never stored


def _now():
    return time.monotonic()


def _open(path, body=None, timeout=10):
    """GET when there is no body, otherwise POST JSON. Returns the parsed reply ({} when it is empty)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    return json.loads(raw) if raw.strip() else {}


def server_kind(timeout=10):
    """"ollama" or "llama". Asks /api/version: a 404 means llama-server. Remembered for PROBE_SECONDS."""
    now = _now()
    if _PROBE["kind"] and now - _PROBE["at"] < PROBE_SECONDS:
        return _PROBE["kind"]
    try:
        reply = _open("/api/version", None, timeout)
    except urllib.error.HTTPError as error:
        if error.code != 404:
            raise
        kind = "llama"
    else:
        if not (isinstance(reply, dict) and "version" in reply):
            raise OSError("the server on the local port is neither Ollama nor llama-server")
        kind = "ollama"
    _PROBE.update(kind=kind, at=now)
    return kind


def call(path, body=None, timeout=10):
    """One Ollama-shaped request. Returns the Ollama-shaped reply. Raises urllib.error exceptions."""
    if server_kind(timeout) == "ollama":
        return _open(path, body, timeout)
    return _llama(path, body or {}, timeout)


# ---------------------------------------------------------------------------
# llama-server
# ---------------------------------------------------------------------------
def _llama(path, body, timeout):
    if path == "/api/tags":
        return {"models": [{"name": _name(entry)} for entry in _models(timeout)]}
    if path == "/api/show":
        return {"capabilities": _capabilities(_find(body.get("model", ""), timeout))}
    if path == "/api/generate":
        return _generate(body, timeout)
    if path == "/api/chat":
        return _chat_reply(_post("/v1/chat/completions", _chat_body(body), timeout))
    raise _not_found(path)


def _models(timeout):
    return _open("/v1/models", None, timeout).get("data") or []


def _name(entry):
    """The name Friday shows: the hf.co/ alias if there is one, else the first alias, else the id."""
    aliases = entry.get("aliases") or []
    hf = [alias for alias in aliases if alias.startswith("hf.co/")]
    if hf:
        return hf[0]
    return aliases[0] if aliases else entry.get("id", "")


def _find(model, timeout):
    for entry in _models(timeout):
        if model == entry.get("id") or model in (entry.get("aliases") or []):
            return entry
    raise _not_found("/api/show")


def _capabilities(entry):
    caps = ["completion", "tools"]
    modalities = (entry.get("architecture") or {}).get("input_modalities") or []
    if "image" in modalities:
        caps.append("vision")
    if "audio" in modalities:
        caps.append("audio")
    return caps


def _generate(body, timeout):
    """keep_alive 0 unloads the model; any other generate loads it."""
    action = "/models/unload" if body.get("keep_alive") == 0 else "/models/load"
    _post(action, {"model": body.get("model", "")}, timeout, ignore=("already running", "not running"))
    return {}


def _post(path, body, timeout, ignore=()):
    """POST. HTTP 400 'not found' becomes 404 (the model is unknown); a 400 with a word in ignore gives {}."""
    try:
        return _open(path, body, timeout)
    except urllib.error.HTTPError as error:
        text = _error_text(error)
        if error.code == 400 and any(word in text for word in ignore):
            return {}
        if error.code == 400 and "not found" in text:
            raise _not_found(path) from None
        raise


def _error_text(error):
    try:
        return error.read().decode("utf-8", "replace").lower()
    except Exception:
        return ""


def _not_found(path):
    return urllib.error.HTTPError(BASE + path, 404, "Not Found", {}, None)


def _chat_body(body):
    options = body.get("options") or {}
    out = {"model": body.get("model", ""), "messages": _messages(body.get("messages") or []), "stream": False}
    if "think" in body:
        out["chat_template_kwargs"] = {"enable_thinking": bool(body["think"])}
    if options.get("temperature") is not None:
        out["temperature"] = options["temperature"]
    if body.get("tools"):
        out["tools"] = body["tools"]
    return out


def _messages(messages):
    out, pending, count = [], [], 0          # pending: (call id, tool name) of calls not yet answered
    for m in messages:
        if m.get("role") == "tool":
            name = m.get("tool_name")
            index = next((i for i, (_, called) in enumerate(pending) if called == name), 0)
            call_id = pending.pop(index)[0] if pending else "call_0"
            out.append({"role": "tool", "tool_call_id": call_id, "content": m.get("content") or ""})
            continue
        item = {"role": m.get("role"), "content": _content(m)}
        if m.get("tool_calls"):
            calls = []
            for call in m["tool_calls"]:
                count += 1
                fn = call.get("function") or {}
                call_id = call.get("id") or f"call_{count}"
                pending.append((call_id, fn.get("name")))
                calls.append({"id": call_id, "type": "function",
                              "function": {"name": fn.get("name", ""),
                                           "arguments": _arguments(fn.get("arguments"))}})
            item["tool_calls"] = calls
        out.append(item)
    return out


def _content(m):
    """Friday puts base64 WAV audio in 'images'; llama-server takes it as an input_audio part before the text."""
    text = m.get("content") or ""
    images = m.get("images") or []
    if not images:
        return text
    return [{"type": "input_audio", "input_audio": {"data": img, "format": "wav"}} for img in images] \
        + [{"type": "text", "text": text}]


def _arguments(value):
    """Ollama gives tool arguments as an object; llama-server wants a JSON string."""
    if isinstance(value, str):
        return value
    return json.dumps(value or {})


def _parsed(value):
    """Tool arguments as an object. Anything that is not a JSON object becomes {}."""
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value or "{}")
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _chat_reply(reply):
    choice = (reply.get("choices") or [{}])[0] or {}
    message = choice.get("message") or {}
    out = {"role": "assistant", "content": message.get("content") or ""}     # reasoning_content is never used
    calls = []
    for n, call in enumerate(message.get("tool_calls") or [], start=1):
        fn = call.get("function") or {}
        calls.append({"id": call.get("id") or f"call_{n}",
                      "function": {"name": fn.get("name", ""), "arguments": _parsed(fn.get("arguments"))}})
    if calls:
        out["tool_calls"] = calls
    usage = reply.get("usage") or {}
    return {"message": out, "prompt_eval_count": usage.get("prompt_tokens"),
            "eval_count": usage.get("completion_tokens")}
