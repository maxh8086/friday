"""
Shared test setup. Every test gets its own preferences file in a temporary folder, so no test
reads or writes the user's real data folder.
"""

import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import brain          # noqa: E402
import calendar_state  # noqa: E402
import chatgpt        # noqa: E402
import conversations  # noqa: E402
import google_auth    # noqa: E402
import google_fakes   # noqa: E402
import kb_embed      # noqa: E402
import kb_store      # noqa: E402
import llama          # noqa: E402
import memory        # noqa: E402
import reminders      # noqa: E402
import local_chat     # noqa: E402
import settings       # noqa: E402
import sounds         # noqa: E402
import speaker        # noqa: E402
import stopword      # noqa: E402
import tasks          # noqa: E402
import turnlog        # noqa: E402
import usage_log      # noqa: E402
import voicelock      # noqa: E402
import wake           # noqa: E402


@pytest.fixture(autouse=True)
def isolated_stop_sounds(tmp_path, monkeypatch):
    """The saved stop-word sounds go to a temporary folder, never to phase1\\data\\stop_sounds.bin."""
    monkeypatch.setattr(stopword, "FILE", tmp_path / "stop_sounds.bin")
    yield


@pytest.fixture(autouse=True)
def isolated_conversations(tmp_path, monkeypatch):
    """Conversation files go to a temporary folder, never to phase1\\data\\conversations."""
    monkeypatch.setattr(conversations, "DIR", tmp_path / "conversations")
    yield


def _no_real_client(options):
    raise RuntimeError("tests never start the real Claude client")


async def _no_real_query(prompt, options=None):
    raise RuntimeError("tests never run the real Claude query")
    yield  # pragma: no cover  (makes this an async generator, like the SDK's query)


def _no_transcript(session_id, directory=None, limit=None, offset=0):
    return []


def _no_delete(session_id, directory=None):
    return None


@pytest.fixture(autouse=True)
def no_suggestion_model(monkeypatch):
    """No test reaches a real local model for the sender tag suggestions: the call answers nothing (no suggestion)."""
    import mail_tag_suggest       # imported here so a missing module fails only the tests that use it
    monkeypatch.setattr(mail_tag_suggest, "_model_call", lambda body: None)
    yield


@pytest.fixture(autouse=True)
def isolated_claude(tmp_path, monkeypatch):
    """No test reads the real saved session, the real Local history or a real Claude transcript, and none
    starts the real Claude client. The session functions are fakes (empty transcript, delete does nothing)."""
    monkeypatch.setattr(brain, "DEFAULT_SESSION_FILE", tmp_path / "claude_session.json")
    monkeypatch.setattr(local_chat, "HISTORY_FILE", tmp_path / "local_history.json")
    monkeypatch.setattr(brain, "get_session_messages", _no_transcript, raising=False)
    monkeypatch.setattr(brain, "delete_session", _no_delete, raising=False)
    monkeypatch.setattr(brain, "ClaudeSDKClient", _no_real_client, raising=False)
    monkeypatch.setattr(brain, "query", _no_real_query, raising=False)
    yield


class _SilentOutput:
    def start(self):
        pass

    def write(self, samples):
        pass

    def stop(self):
        pass

    def close(self):
        pass


class _NoSoundDevice:
    """Stands in for sounddevice in sounds.py: every tone goes to a stream that makes no sound."""

    def OutputStream(self, samplerate=None, channels=None, dtype=None, **_):
        return _SilentOutput()


@pytest.fixture(autouse=True)
def no_listening_sounds(monkeypatch):
    """No test makes a real sound: the ready and done tones open a fake output stream."""
    monkeypatch.setattr(sounds, "sd", _NoSoundDevice())
    monkeypatch.setattr(sounds, "_warned", False)
    yield


def _no_output_stream(rate, callback):
    raise RuntimeError("tests never open the speaker's output stream")


@pytest.fixture(autouse=True)
def no_speaker_stream(monkeypatch):
    """No test opens the speaker's output stream: speaker.play then returns False and sd.play is used (or faked).
    The speaker's warning that its stream failed is expected here, so this test logger drops it."""
    monkeypatch.setattr(speaker, "_default_open", _no_output_stream)
    quiet = logging.getLogger("friday.speaker.tests")
    quiet.setLevel(logging.CRITICAL)
    monkeypatch.setattr(speaker, "log", quiet)
    yield


@pytest.fixture(autouse=True)
def isolated_reminders(tmp_path, monkeypatch):
    """Reminders go to a temporary folder, never to phase1\\data\\reminders.json."""
    monkeypatch.setattr(reminders, "PATH", tmp_path / "reminders" / "reminders.json")
    yield


@pytest.fixture(autouse=True)
def isolated_medicines(tmp_path, monkeypatch):
    """Medicines go to a temporary folder, never to phase1\\data\\medicines.bin."""
    import medicines
    monkeypatch.setattr(medicines, "PATH", tmp_path / "medicines" / "medicines.bin")
    yield


@pytest.fixture(autouse=True)
def isolated_calendar_state(tmp_path, monkeypatch):
    """The Friday calendar's sync state goes to a temporary folder, never to phase1\\data\\reminders_sync.json."""
    monkeypatch.setattr(calendar_state, "STATE", tmp_path / "calendar" / "reminders_sync.json")
    yield


@pytest.fixture(autouse=True)
def isolated_task_state(tmp_path, monkeypatch):
    """The to-do list's calendar link goes to a temporary folder, never to phase1\\data\\tasks_sync.json."""
    monkeypatch.setattr(tasks, "STATE", tmp_path / "tasks" / "tasks_sync.json")
    yield


@pytest.fixture(autouse=True)
def isolated_usage_log(tmp_path, monkeypatch):
    """Usage records go to a temporary folder, never to phase1\\data\\usage."""
    monkeypatch.setattr(usage_log, "DIR", tmp_path / "usage")
    yield


@pytest.fixture(autouse=True)
def isolated_turnlog(tmp_path, monkeypatch):
    """Turn records go to a temporary folder, never to phase1\\data\\turns."""
    monkeypatch.setattr(turnlog, "DIR", tmp_path / "turns")
    monkeypatch.setattr(turnlog, "_pruned_on", None)
    monkeypatch.setattr(turnlog, "_current", None)
    yield


def _google_never_called(method, url, headers, body=None, timeout=20):
    raise AssertionError("tests never call Google")


@pytest.fixture(autouse=True)
def isolated_google(tmp_path, monkeypatch):
    """The Google client and sign-in live in a temporary folder, and no test reaches Google."""
    monkeypatch.setattr(google_auth, "CLIENT_JSON", tmp_path / "google" / "google_client.json")
    monkeypatch.setattr(google_auth, "CLIENT_FILE", tmp_path / "google" / "google_client.bin")
    monkeypatch.setattr(google_auth, "TOKEN_FILE", tmp_path / "google" / "google_token.bin")
    monkeypatch.setattr(google_auth, "request", _google_never_called)
    import mail_habits      # no test leaves a mail sync running behind it: it could reach the real files afterwards
    monkeypatch.setitem(mail_habits.BACKGROUND, "at", float("inf"))
    import mail_actions     # the mail action list and the daily summary's state never touch data\ here
    import daily
    monkeypatch.setattr(mail_actions, "LOG_FILE", tmp_path / "google" / "google_actions.bin")
    monkeypatch.setattr(daily, "STATE_FILE", tmp_path / "daily.json")
    google_auth.reset()
    yield
    google_auth.reset()


@pytest.fixture(autouse=True)
def isolated_portfolio(tmp_path, monkeypatch):
    """The portfolio store goes to a temporary folder, never to phase1\\data."""
    import portfolio_store
    monkeypatch.setattr(portfolio_store, "FILE", tmp_path / "portfolio" / "portfolio.bin")
    yield


@pytest.fixture(autouse=True)
def isolated_preferences(tmp_path_factory, monkeypatch):
    """Each test gets its own preferences file, saved as a personal computer so the existing tests keep their meaning.
    The file sits in its own temporary folder, not beside the test's files. Tests of the work computer
    (test_profile.py) write their own profile."""
    folder = tmp_path_factory.mktemp("preferences")
    monkeypatch.setattr(settings, "PREFERENCES_FILE", folder / "preferences.json", raising=False)
    (folder / "preferences.json").write_text('{"profile": "personal"}', encoding="utf-8")
    monkeypatch.setattr(settings, "_windows_full_name_raw", lambda: "", raising=False)   # no test reads this account's name
    yield


def _no_ollama(path, body=None, timeout=10):
    """Looks like Ollama being down, the same message the app gives, so no test ever reaches a real model."""
    raise local_chat.LocalError("Ollama isn't running. Start Ollama and try again.")


@pytest.fixture(autouse=True)
def no_speaker_model(monkeypatch):
    """No test loads the real speaker model: the voice lock has no embedder unless a test gives one (fake clips
    only). test_voicelock.py keeps the real load_embedder for its own missing-model test."""
    monkeypatch.setattr(voicelock, "load_embedder", lambda path=None: None)
    yield


@pytest.fixture(autouse=True)
def no_picker(monkeypatch):
    """No test reaches llama-server through the picker: it answers "skipped" unless a test replaces intent.pick
    (test_intent.py keeps the real one for its own tests)."""
    import intent
    monkeypatch.setattr(intent, "pick", lambda text, now=None: ("skipped", {}))
    yield


@pytest.fixture(autouse=True)
def no_broker_picker(request, monkeypatch):
    """No test reaches llama-server through the broker picker: it answers "not a broker question" unless a test
    replaces broker_ask.pick (test_broker_ask.py keeps the real one)."""
    if request.module.__name__ != "test_broker_ask":
        import broker_ask
        monkeypatch.setattr(broker_ask, "pick", lambda text: None)
    yield


@pytest.fixture(autouse=True)
def no_ollama(monkeypatch):
    """No test reaches the real Ollama (and so never loads Gemma). A test that needs Ollama replaces request.
    The streamed Local reply (llama.stream_chat) is guarded the same way."""
    monkeypatch.setattr(local_chat, "request", _no_ollama)
    monkeypatch.setattr(llama, "stream_chat", lambda body, timeout=10, on_delta=None, cancel=None: _no_ollama(None))
    yield


@pytest.fixture(autouse=True)
def isolated_memory_db(tmp_path, monkeypatch):
    """The memory database goes to a temporary folder, never to phase1\\data\\memory.db."""
    monkeypatch.setattr(kb_store, "PATH", tmp_path / "memory" / "memory.db")
    yield


def _no_codex():
    raise RuntimeError("tests never start the Codex process for ChatGPT")


@pytest.fixture(autouse=True)
def isolated_chatgpt(tmp_path, monkeypatch):
    """ChatGPT's folders go to a temporary folder, and no test starts the Codex process (make_client raises)."""
    monkeypatch.setattr(chatgpt, "HOME", tmp_path / "chatgpt_home")
    monkeypatch.setattr(chatgpt, "WORK", tmp_path / "chatgpt_work")
    monkeypatch.setattr(chatgpt, "make_client", _no_codex)
    yield


@pytest.fixture(autouse=True)
def isolated_vault(tmp_path):
    """Friday's vault (to-do list, study log, daily notes) points at a temporary folder, never at phase1\\data\\vault.
    The folder that was in use is put back when the test ends."""
    previous = memory.VAULT
    memory.use_vault(tmp_path / "vault")
    yield
    memory.use_vault(previous)


@pytest.fixture(autouse=True)
def no_embedding_server(tmp_path, monkeypatch):
    """No test starts a llama-server, looks for one, or calls port 11435. The embedding model is a file that does
    not exist and the embedding functions are harmless stubs. test_kb_embed.py puts the real ones back."""
    monkeypatch.setenv("FRIDAY_EMBED_MODEL", str(tmp_path / "no-model" / kb_embed.MODEL_NAME))
    monkeypatch.setattr(kb_embed, "ready", lambda: False)
    monkeypatch.setattr(kb_embed, "ensure_started", lambda: None)
    monkeypatch.setattr(kb_embed, "embed", lambda texts, kind="query", timeout=0.4: None)
    monkeypatch.setattr(kb_embed, "server_path", lambda: None)
    yield


@pytest.fixture(autouse=True)
def no_windows_hello(monkeypatch):
    """No test pops a real Windows Hello prompt: the PowerShell call behind winhello.verify raises if it is reached.
    Tests of winhello pass their own fake runner."""
    import winhello

    def _never(env, timeout):
        raise AssertionError("tests never run the real Windows Hello check")

    monkeypatch.setattr(winhello, "_powershell", _never)
    yield


@pytest.fixture
def real_sqlite_vec():
    """The real sqlite-vec module, the one meaning search uses. Imports fail loudly if it is missing."""
    import sqlite_vec
    return sqlite_vec


@pytest.fixture(autouse=True)
def isolated_browsing_history(tmp_path, monkeypatch):
    """Chrome's and Edge's User Data folders and the copy folder go to temporary folders, never to real profiles."""
    import browsing_history
    monkeypatch.setattr(browsing_history, "USER_DATA", tmp_path / "chrome_user_data")
    monkeypatch.setattr(browsing_history, "EDGE_USER_DATA", tmp_path / "edge_user_data")
    monkeypatch.setattr(browsing_history, "TMP", tmp_path / "browsing_tmp")
    yield


@pytest.fixture(autouse=True)
def no_calendar_memory_thread(monkeypatch):
    """A calendar request starts no calendar memory sync thread in a test: no test reads Google from a background
    thread. kb_calendar's own tests start a sync by calling the function they check."""
    import kb_calendar
    monkeypatch.setattr(kb_calendar, "_spawn", lambda target: None)
    monkeypatch.setitem(kb_calendar.BACKGROUND, "at", None)
    yield


@pytest.fixture(autouse=True)
def isolated_sync(tmp_path, monkeypatch):
    """Sync's saved state goes to a temporary folder, and no test sees a real OneDrive folder from this computer."""
    import kb_sync
    monkeypatch.setattr(kb_sync, "STATE", tmp_path / "sync" / "sync.bin")
    for name in ("OneDriveConsumer", "OneDriveCommercial", "OneDrive"):
        monkeypatch.delenv(name, raising=False)
    yield
