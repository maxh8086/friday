"""kb_embed: the embedding server for meaning search. No real server, process or model is used: HTTP and the
process launcher are fakes. Made-up data only."""

import logging
import subprocess
import sys
from pathlib import Path

import pytest

import kb_embed
import kb_store

# conftest.py stubs these for every test. The tests of this file put the real functions back.
REAL = {name: getattr(kb_embed, name) for name in ("ready", "ensure_started", "embed", "server_path", "stop")}


@pytest.fixture
def real(monkeypatch):
    for name, function in REAL.items():
        monkeypatch.setattr(kb_embed, name, function)
    kb_embed._proc = None
    kb_embed._last_try = None
    yield monkeypatch
    kb_embed._proc = None
    kb_embed._last_try = None


class FakeProc:
    def __init__(self, exited=False):
        self.terminated = False
        self.killed = False
        self.exited = exited          # True: the program stopped on its own, as when it failed to start

    def poll(self):
        return 0 if (self.terminated or self.exited) else None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.killed = True


@pytest.fixture
def model(tmp_path, monkeypatch):
    path = tmp_path / "models" / kb_embed.MODEL_NAME
    path.parent.mkdir(parents=True)
    path.write_bytes(b"not a real model, only a file")
    monkeypatch.setenv("FRIDAY_EMBED_MODEL", str(path))
    return path


def unit_reply(values_per_text):
    return {"data": [{"index": i, "embedding": v} for i, v in enumerate(values_per_text)]}


# ---------------------------------------------------------------------------
# Model and program
# ---------------------------------------------------------------------------
def test_model_path_is_the_env_file_when_it_exists(real, model):
    assert kb_embed.model_path() == model


def test_model_path_is_none_when_the_file_is_missing(real, tmp_path, monkeypatch):
    monkeypatch.setenv("FRIDAY_EMBED_MODEL", str(tmp_path / "nowhere.gguf"))
    assert kb_embed.model_path() is None


def test_model_path_default_is_in_the_models_folder(real, monkeypatch):
    monkeypatch.delenv("FRIDAY_EMBED_MODEL", raising=False)
    assert kb_embed.model_path() in (None, kb_embed.HERE / "data" / "models" / kb_embed.MODEL_NAME)
    assert kb_embed.HERE / "data" / "models" / kb_embed.MODEL_NAME == \
        kb_embed.HERE / "data" / "models" / "embeddinggemma-300M-Q8_0.gguf"


def test_server_path_env_wins(real, tmp_path, monkeypatch):
    exe = tmp_path / "llama-server.exe"
    exe.write_bytes(b"x")
    monkeypatch.setenv("FRIDAY_LLAMA_SERVER", str(exe))
    monkeypatch.setattr(kb_embed.shutil, "which", lambda name: pytest.fail("which must not be asked"))
    assert kb_embed.server_path() == str(exe)


def test_server_path_from_the_path_is_remembered(real, monkeypatch):
    monkeypatch.delenv("FRIDAY_LLAMA_SERVER", raising=False)
    monkeypatch.setattr(kb_embed.shutil, "which", lambda name: "C:/tools/llama-server.exe")
    assert kb_embed.server_path() == "C:/tools/llama-server.exe"
    assert kb_store.meta_get("llama_server_path") == "C:/tools/llama-server.exe"


def test_server_path_falls_back_to_the_remembered_path(real, tmp_path, monkeypatch):
    monkeypatch.delenv("FRIDAY_LLAMA_SERVER", raising=False)
    monkeypatch.setattr(kb_embed.shutil, "which", lambda name: None)
    remembered = tmp_path / "remembered.exe"
    remembered.write_bytes(b"x")
    kb_store.meta_set("llama_server_path", str(remembered))
    assert kb_embed.server_path() == str(remembered)


def test_server_path_falls_back_to_the_running_process_and_remembers_it(real, monkeypatch):
    monkeypatch.delenv("FRIDAY_LLAMA_SERVER", raising=False)
    monkeypatch.setattr(kb_embed.shutil, "which", lambda name: None)
    monkeypatch.setattr(kb_embed, "_process_path", lambda: "D:/llama/llama-server.exe")
    assert kb_embed.server_path() == "D:/llama/llama-server.exe"
    assert kb_store.meta_get("llama_server_path") == "D:/llama/llama-server.exe"


def test_server_path_is_none_when_nothing_is_found(real, monkeypatch):
    monkeypatch.delenv("FRIDAY_LLAMA_SERVER", raising=False)
    monkeypatch.setattr(kb_embed.shutil, "which", lambda name: None)
    monkeypatch.setattr(kb_embed, "_process_path", lambda: None)
    assert kb_embed.server_path() is None


def test_process_lookup_uses_powershell_without_a_window(real, monkeypatch):
    seen = {}

    def fake_run(args, **kwargs):
        seen["args"] = args
        seen["kwargs"] = kwargs
        return subprocess.CompletedProcess(args, 0, stdout="D:\\llama\\llama-server.exe\n", stderr="")

    monkeypatch.setattr(kb_embed.subprocess, "run", fake_run)
    assert kb_embed._process_path() == "D:\\llama\\llama-server.exe"
    assert "Get-Process llama-server" in " ".join(seen["args"])
    assert seen["kwargs"]["timeout"] == 5
    assert seen["kwargs"]["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)


# ---------------------------------------------------------------------------
# Starting the server
# ---------------------------------------------------------------------------
def test_start_command_is_the_processor_only_one(real, model, monkeypatch):
    launched = []
    monkeypatch.setattr(kb_embed, "server_path", lambda: "C:/llama/llama-server.exe")
    monkeypatch.setattr(kb_embed, "_launch", lambda cmd: launched.append(cmd) or FakeProc())
    thread = kb_embed.ensure_started()
    thread.join(5)
    assert launched == [[
        "C:/llama/llama-server.exe", "--model", str(model), "--embedding", "--pooling", "mean",
        "--host", "127.0.0.1", "--port", "11435", "--device", "none", "--n-gpu-layers", "0",
        "--ctx-size", "2048", "--ubatch-size", "2048",
    ]]


def test_launch_hides_the_window_and_hides_the_card(real, monkeypatch):
    seen = {}

    def fake_popen(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        return FakeProc()

    monkeypatch.setattr(kb_embed.subprocess, "Popen", fake_popen)
    kb_embed._launch(["llama-server"])
    kwargs = seen["kwargs"]
    assert kwargs["env"]["CUDA_VISIBLE_DEVICES"] == ""
    assert kwargs["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    assert kwargs["stdout"] == subprocess.DEVNULL
    assert kwargs["stderr"] == subprocess.DEVNULL


def test_nothing_starts_without_a_model(real, tmp_path, monkeypatch):
    launched = []
    monkeypatch.setenv("FRIDAY_EMBED_MODEL", str(tmp_path / "missing.gguf"))
    monkeypatch.setattr(kb_embed, "server_path", lambda: "C:/llama/llama-server.exe")
    monkeypatch.setattr(kb_embed, "_launch", lambda cmd: launched.append(cmd))
    kb_embed.ensure_started().join(5)
    assert launched == []


def test_nothing_starts_without_a_program(real, model, monkeypatch):
    launched = []
    monkeypatch.setattr(kb_embed, "server_path", lambda: None)
    monkeypatch.setattr(kb_embed, "_launch", lambda cmd: launched.append(cmd))
    kb_embed.ensure_started().join(5)
    assert launched == []


def test_the_model_and_program_are_looked_up_in_the_background(real, model, monkeypatch):
    import threading
    release = threading.Event()
    monkeypatch.setattr(kb_embed, "server_path", lambda: release.wait(5) and None)
    thread = kb_embed.ensure_started()             # a slow PowerShell lookup must not hold up the reply
    assert thread is not None and thread.is_alive()
    release.set()
    thread.join(5)


def test_a_start_is_tried_at_most_once_a_minute(real, model, monkeypatch):
    clock = [1000.0]
    launched = []
    monkeypatch.setattr(kb_embed, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(kb_embed, "server_path", lambda: "C:/llama/llama-server.exe")
    monkeypatch.setattr(kb_embed, "_launch", lambda cmd: launched.append(cmd) or FakeProc(exited=True))
    kb_embed.ensure_started().join(5)
    clock[0] += 30
    assert kb_embed.ensure_started() is None
    clock[0] += 31
    kb_embed.ensure_started().join(5)
    assert len(launched) == 2


def test_ensure_started_never_blocks_on_the_launch(real, model, monkeypatch):
    import threading
    release = threading.Event()
    monkeypatch.setattr(kb_embed, "server_path", lambda: "C:/llama/llama-server.exe")
    monkeypatch.setattr(kb_embed, "_launch", lambda cmd: release.wait(5) and FakeProc())
    thread = kb_embed.ensure_started()
    assert thread is not None and thread.is_alive()
    release.set()
    thread.join(5)


def test_a_running_server_is_not_started_twice(real, model, monkeypatch):
    clock = [0.0]
    launched = []
    monkeypatch.setattr(kb_embed, "_monotonic", lambda: clock[0])
    monkeypatch.setattr(kb_embed, "server_path", lambda: "C:/llama/llama-server.exe")
    monkeypatch.setattr(kb_embed, "_launch", lambda cmd: launched.append(cmd) or FakeProc())
    kb_embed.ensure_started().join(5)
    clock[0] += 120
    assert kb_embed.ensure_started() is None            # the process started earlier is still running
    assert len(launched) == 1


def test_ready_reads_health(real, monkeypatch):
    monkeypatch.setattr(kb_embed, "_http", lambda path, body=None, timeout=None: {"status": "ok"})
    assert kb_embed.ready() is True


def test_ready_is_false_when_nothing_answers(real, monkeypatch):
    def down(path, body=None, timeout=None):
        raise ConnectionRefusedError("no server")
    monkeypatch.setattr(kb_embed, "_http", down)
    assert kb_embed.ready() is False


def test_stop_ends_only_the_process_it_started(real, monkeypatch):
    proc = FakeProc()
    kb_embed._proc = proc
    kb_embed.stop()
    assert proc.terminated is True
    assert kb_embed._proc is None


def test_stop_without_a_process_does_nothing(real):
    kb_embed._proc = None
    kb_embed.stop()                       # no error


# ---------------------------------------------------------------------------
# Embedding
# ---------------------------------------------------------------------------
def test_embed_truncates_to_256_and_scales_to_unit_length(real, monkeypatch):
    monkeypatch.setattr(kb_embed, "_http", lambda path, body=None, timeout=None: unit_reply([[3.0] * 512]))
    vectors = kb_embed.embed(["hello"], "query", 0.4)
    assert len(vectors) == 1 and len(vectors[0]) == 256
    assert abs(sum(x * x for x in vectors[0]) - 1.0) < 1e-6


def test_embed_returns_vectors_in_input_order(real, monkeypatch):
    reply = {"data": [{"index": 1, "embedding": [0.0, 2.0] + [0.0] * 254},
                      {"index": 0, "embedding": [2.0, 0.0] + [0.0] * 254}]}
    monkeypatch.setattr(kb_embed, "_http", lambda path, body=None, timeout=None: reply)
    vectors = kb_embed.embed(["first", "second"], "document", 0.4)
    assert vectors[0][0] == 1.0 and vectors[1][1] == 1.0


def test_embed_sends_the_query_and_document_prefixes(real, monkeypatch):
    calls = []

    def fake(path, body=None, timeout=None):
        calls.append((path, body))
        return unit_reply([[1.0] + [0.0] * 255])

    monkeypatch.setattr(kb_embed, "_http", fake)
    kb_embed.embed(["hello"], "query", 0.4)
    kb_embed.embed(["hello"], "document", 0.4)
    assert calls[0] == ("/v1/embeddings", {"input": ["task: search result | query: hello"]})
    assert calls[1] == ("/v1/embeddings", {"input": ["title: none | text: hello"]})


def test_embed_uses_the_given_timeout(real, monkeypatch):
    seen = []

    def fake(path, body=None, timeout=None):
        seen.append(timeout)
        return unit_reply([[1.0] + [0.0] * 255])

    monkeypatch.setattr(kb_embed, "_http", fake)
    kb_embed.embed(["hello"], "query", 0.4)
    assert seen == [0.4]


def test_embed_is_none_when_the_server_is_down(real, monkeypatch):
    def down(path, body=None, timeout=None):
        raise ConnectionRefusedError("no server")
    monkeypatch.setattr(kb_embed, "_http", down)
    assert kb_embed.embed(["hello"], "query", 0.4) is None


def test_embed_is_none_when_the_server_is_slow(real, monkeypatch):
    def slow(path, body=None, timeout=None):
        raise TimeoutError("too slow")
    monkeypatch.setattr(kb_embed, "_http", slow)
    assert kb_embed.embed(["hello"], "query", 0.4) is None


def test_embed_is_none_for_a_zero_vector(real, monkeypatch):
    monkeypatch.setattr(kb_embed, "_http", lambda path, body=None, timeout=None: unit_reply([[0.0] * 256]))
    assert kb_embed.embed(["hello"], "query", 0.4) is None


def test_embed_never_logs_the_text(real, monkeypatch, caplog):
    def down(path, body=None, timeout=None):
        raise OSError("connection refused")
    monkeypatch.setattr(kb_embed, "_http", down)
    with caplog.at_level(logging.DEBUG, logger="kb_embed"):
        assert kb_embed.embed(["my secret sentence about Ravi"], "document", 0.4) is None
    assert "secret" not in caplog.text and "Ravi" not in caplog.text


def test_embed_is_none_when_the_model_is_missing(real, tmp_path, monkeypatch):
    monkeypatch.setenv("FRIDAY_EMBED_MODEL", str(tmp_path / "missing.gguf"))

    def down(path, body=None, timeout=None):
        raise ConnectionRefusedError("no server")
    monkeypatch.setattr(kb_embed, "_http", down)
    assert kb_embed.embed(["hello"], "query", 0.4) is None
