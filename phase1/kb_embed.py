"""
The embedding server for meaning search (M3). A llama-server on this computer's processor, port 11435, turns text
into vectors of 256 numbers. Nothing here ever blocks a reply: when the server is not up, the start runs in a
background thread, and a failed or slow embedding gives None so that the caller falls back to word search.

Nothing is logged except the kind of error. The text being embedded is never written anywhere.
"""

import json
import logging
import math
import os
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import kb_store
from kb_store import KBError

log = logging.getLogger("kb_embed")

HERE = Path(__file__).resolve().parent
PORT = 11435
URL = f"http://127.0.0.1:{PORT}"
DIMS = 256
MODEL_NAME = "embeddinggemma-300M-Q8_0.gguf"
READY_TIMEOUT = 0.2          # a health check must be quick; a slow server counts as not ready
START_EVERY = 60             # seconds between attempts to start the server
PREFIX = {
    "query": "task: search result | query: {}",
    "document": "title: none | text: {}",
}
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # never through a proxy: it is this PC
_lock = threading.Lock()
_proc = None                 # the server process this module started, if any
_last_try = None             # when a start was last tried (monotonic seconds)
_monotonic = time.monotonic  # a name of its own, so tests can move the clock


def model_path():
    """The model file, or None when it is not there."""
    env = os.environ.get("FRIDAY_EMBED_MODEL")
    path = Path(env) if env else HERE / "data" / "models" / MODEL_NAME
    return path if path.is_file() else None


def server_path():
    """The llama-server program: FRIDAY_LLAMA_SERVER, then the PATH, then the path remembered in memory.db, then
    the program of a running llama-server. A path found on the PATH or in a running process is remembered."""
    env = os.environ.get("FRIDAY_LLAMA_SERVER")
    if env:
        return env
    found = shutil.which("llama-server")
    if found:
        _remember(found)
        return found
    remembered = _remembered()
    if remembered:
        return remembered
    found = _process_path()
    if found:
        _remember(found)
        return found
    return None


def _remembered():
    try:
        path = kb_store.meta_get("llama_server_path")
    except KBError:
        return None
    return path if path and os.path.isfile(path) else None


def _remember(path):
    try:
        kb_store.meta_set("llama_server_path", path)
    except KBError:
        pass


def _process_path():
    """The program of a running llama-server.exe, from PowerShell, with no window and at most 5 seconds."""
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-Process llama-server -ErrorAction SilentlyContinue | Select-Object -First 1).Path"],
            capture_output=True, text=True, timeout=5, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def _http(path, body=None, timeout=1.0):
    """One request to the local server. A body makes it a POST with JSON; the reply is parsed JSON."""
    data, headers = None, {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"}
    request = urllib.request.Request(URL + path, data=data, headers=headers)
    with _OPENER.open(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def ready():
    """True when the server answers its health check. Never raises."""
    try:
        reply = _http("/health", timeout=READY_TIMEOUT)
    except Exception:
        return False
    return isinstance(reply, dict) and reply.get("status") == "ok"


def ensure_started():
    """Starts the server in a background thread, at most once a minute, unless it is running. Returns the thread,
    or None when nothing was tried. Never waits for the server."""
    global _last_try
    with _lock:
        if _proc is not None and _proc.poll() is None:
            return None
        now = _monotonic()
        if _last_try is not None and now - _last_try < START_EVERY:
            return None
        _last_try = now
    thread = threading.Thread(target=_start, name="kb-embed-start", daemon=True)
    thread.start()
    return thread


def _start():
    global _proc
    try:
        model = model_path()
        server = server_path() if model else None
        if model is None or server is None:
            return                        # no model or no program: nothing to start
        proc = _launch([server, "--model", str(model), "--embedding", "--pooling", "mean",
                        "--host", "127.0.0.1", "--port", str(PORT), "--device", "none", "--n-gpu-layers", "0",
                        "--ctx-size", "2048", "--ubatch-size", "2048"])
        with _lock:
            _proc = proc
    except Exception as error:            # a failed start must never reach a reply
        log.warning("Embedding server not started (%s)", type(error).__name__)


def _launch(cmd):
    """Starts the program with no window and no output. CUDA_VISIBLE_DEVICES is empty so that the processor does
    the work and the chat model keeps the graphics card."""
    env = dict(os.environ, CUDA_VISIBLE_DEVICES="")
    return subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)


def stop():
    """Stops the server this module started, and no other process."""
    global _proc
    with _lock:
        proc, _proc = _proc, None
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()


def embed(texts, kind="query", timeout=0.4):
    """One unit vector of DIMS numbers per text, in order, or None on any failure (server down, slow, bad reply)."""
    try:
        prefix = PREFIX[kind]
        reply = _http("/v1/embeddings", {"input": [prefix.format(text) for text in texts]}, timeout=timeout)
        rows = sorted(reply["data"], key=lambda row: row.get("index", 0))
        vectors = []
        for row in rows:
            values = [float(x) for x in row["embedding"][:DIMS]]
            if len(values) < DIMS:
                return None
            norm = math.sqrt(sum(x * x for x in values))
            if norm == 0:
                return None
            vectors.append([x / norm for x in values])
    except Exception as error:
        log.debug("Embedding skipped (%s)", type(error).__name__)
        return None
    return vectors if len(vectors) == len(texts) else None
