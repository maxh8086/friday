"""
ChatGPT as a third engine (v0.2.38). The Codex client is a fake here: no test starts Codex, signs in or uses
the network. The fake returns the same attribute names the real openai_codex models use; a test at the end feeds
real openai_codex notification models through the reader so those names are proven.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_chatgpt.py
"""

import asyncio
import logging
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import chatgpt          # noqa: E402
import conversations    # noqa: E402
import kb_search        # noqa: E402
import server           # noqa: E402
import settings         # noqa: E402
import usage_log        # noqa: E402
import openai_codex.client as codex_client   # noqa: E402
from openai_codex.generated.v2_all import (  # noqa: E402
    AgentMessageDeltaNotification, CommandExecutionThreadItem, ItemStartedNotification, ThreadItem,
    TurnCompletedNotification, TurnStatus)
from test_listening import env, FakeBrain   # noqa: E402,F401  (the shared fixture)
from test_stream_speech import _handle      # noqa: E402

REAL_MAKE_CLIENT = chatgpt.make_client   # conftest replaces make_client with a guard; these tests call the real one
HOLD = object()          # in a script: wait until the turn is interrupted (or the client is closed)
ACCOUNT_PLUS = SimpleNamespace(type="chatgpt", plan_type=SimpleNamespace(value="plus"), email="person@example.test")


def delta(text):
    return SimpleNamespace(method="item/agentMessage/delta", payload=SimpleNamespace(delta=text, turn_id="tu-1"))


def item(method, kind):
    return SimpleNamespace(method=method, payload=SimpleNamespace(
        item=SimpleNamespace(root=SimpleNamespace(type=kind)), turn_id="tu-1"))


def completed(status="completed"):
    return SimpleNamespace(method="turn/completed", payload=SimpleNamespace(
        turn=SimpleNamespace(id="tu-1", status=SimpleNamespace(value=status))))


class FakeClient:
    """The methods of openai_codex.client.CodexClient that chatgpt.py uses. Every turn has the id tu-1."""

    def __init__(self, account=ACCOUNT_PLUS, instruction_sources=(), turn_script=None, model="gpt-6-luna"):
        self.account = account
        self.instruction_sources = list(instruction_sources)
        self.script = list(turn_script) if turn_script is not None else [delta("Hello there."), completed()]
        self.model = model
        self.calls = []                       # (name, ...) in order
        self.turns = []                       # (thread id, input) of each turn started
        self.threads = 0
        self.queue = []
        self.released = threading.Event()     # set by an interrupt, a login cancel or close
        self.login_ok = True
        self.closed = False
        self.raise_on_notification = None

    # -- transport ------------------------------------------------------------
    def start(self):
        self.calls.append(("start",))

    def initialize(self):
        self.calls.append(("initialize",))

    def close(self):
        self.closed = True
        self.released.set()
        self.calls.append(("close",))

    def request(self, method, params, response_model=None):
        self.calls.append(("request", method))
        assert method == "thread/start", method
        self.threads += 1
        self.calls.append(("thread/start", params))
        return SimpleNamespace(thread=SimpleNamespace(id=f"th-{self.threads}"), model=self.model,
                               instruction_sources=self.instruction_sources)

    # -- account and sign-in ----------------------------------------------------
    def account_read(self, params=None):
        self.calls.append(("account_read",))
        return SimpleNamespace(account=None if self.account is None else SimpleNamespace(root=self.account))

    def account_login_start(self, params):
        self.calls.append(("account_login_start", params))
        return SimpleNamespace(root=SimpleNamespace(
            auth_url="https://auth.example.test/start?state=SECRET-URL", login_id="login-1", type="chatgpt"))

    def wait_for_login_completed(self, login_id):
        self.calls.append(("wait_for_login_completed", login_id))
        self.released.wait(1)
        return SimpleNamespace(success=self.login_ok, error=None, login_id=login_id)

    def account_login_cancel(self, login_id):
        self.calls.append(("account_login_cancel", login_id))
        self.login_ok = False
        self.released.set()

    def account_logout(self):
        self.calls.append(("account_logout",))

    # -- turns ------------------------------------------------------------------
    def turn_start(self, thread_id, input_items, params=None):
        self.calls.append(("turn_start", thread_id))
        self.turns.append((thread_id, input_items))
        self.queue = list(self.script)
        return SimpleNamespace(turn=SimpleNamespace(id="tu-1"))

    def register_turn_notifications(self, turn_id):
        self.calls.append(("register", turn_id))

    def unregister_turn_notifications(self, turn_id):
        self.calls.append(("unregister", turn_id))

    def next_turn_notification(self, turn_id):
        if self.raise_on_notification is not None:
            raise self.raise_on_notification
        while True:
            nxt = self.queue.pop(0)
            if nxt is HOLD:
                if not self.released.wait(5):
                    raise RuntimeError("the hold was never released")
                if self.closed:
                    raise RuntimeError("the client was closed")
                continue
            return nxt

    def turn_interrupt(self, thread_id, turn_id):
        self.calls.append(("interrupt", turn_id))
        self.released.set()
        return SimpleNamespace()


def chat_with(client, system_prompt="SYS"):
    return chatgpt.ChatGPT(system_prompt=system_prompt, client_factory=lambda: client)


@pytest.fixture
def usage(monkeypatch):
    seen = []
    monkeypatch.setattr(usage_log, "record", lambda *args, **kwargs: seen.append((args, kwargs)))
    return seen


def stored():
    return conversations.current()["turns"]


# ---------------------------------------------------------------------------
# Settings the Codex process starts with
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", chatgpt.OFF_FEATURES)
def test_config_turns_off_each_feature(name):
    assert f"features.{name}=false" in chatgpt.config_overrides()


def test_config_turns_off_web_search_and_project_docs_and_keeps_the_login_in_the_keyring():
    overrides = chatgpt.config_overrides()
    assert 'web_search="disabled"' in overrides
    assert 'cli_auth_credentials_store="keyring"' in overrides
    assert "project_doc_max_bytes=0" in overrides
    assert all(isinstance(text, str) for text in overrides)


def test_thread_params_are_exact(tmp_path, monkeypatch):
    monkeypatch.setattr(chatgpt, "WORK", tmp_path / "work")
    assert chatgpt.thread_params("SYS") == {
        "cwd": str(tmp_path / "work"), "sandbox": "read-only", "approvalPolicy": "on-request",
        "approvalsReviewer": "user", "ephemeral": True, "environments": [], "baseInstructions": "SYS"}


# ---------------------------------------------------------------------------
# Every request from Codex is declined
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("method", ["item/commandExecution/requestApproval", "item/fileChange/requestApproval",
                                    "item/tool/requestUserInput", "something/new"])
def test_refuse_declines_every_request(method):
    assert chatgpt.refuse(method, {"anything": 1}) == {"decision": "decline"}
    assert chatgpt.refuse(method, None) == {"decision": "decline"}


def test_make_client_declines_requests_and_uses_its_own_home(tmp_path, monkeypatch):
    made = {}

    class Config:
        def __init__(self, **kwargs):
            made["config"] = kwargs

    class Client:
        def __init__(self, config=None, approval_handler=None):
            made["approval"] = approval_handler
            made["client"] = self
            self.calls = []

        def start(self):
            self.calls.append("start")

        def initialize(self):
            self.calls.append("initialize")

        def close(self):
            self.calls.append("close")

    monkeypatch.setattr(codex_client, "CodexConfig", Config)
    monkeypatch.setattr(codex_client, "CodexClient", Client)
    monkeypatch.setattr(chatgpt, "HOME", tmp_path / "home")
    monkeypatch.setattr(chatgpt, "WORK", tmp_path / "work")

    client = REAL_MAKE_CLIENT()

    assert made["config"]["env"] == {"CODEX_HOME": str(tmp_path / "home")}
    assert made["config"]["cwd"] == str(tmp_path / "work")
    assert made["config"]["config_overrides"] == chatgpt.config_overrides()
    assert made["approval"] is chatgpt.refuse
    assert client.calls == ["start", "initialize"]
    assert (tmp_path / "home").is_dir() and (tmp_path / "work").is_dir()


def test_make_client_closes_the_client_when_initialize_fails(tmp_path, monkeypatch):
    made = {}

    class Config:
        def __init__(self, **kwargs):
            pass

    class Client:
        def __init__(self, config=None, approval_handler=None):
            self.closed = False
            made["client"] = self

        def start(self):
            pass

        def initialize(self):
            raise RuntimeError("no answer")

        def close(self):
            self.closed = True

    monkeypatch.setattr(codex_client, "CodexConfig", Config)
    monkeypatch.setattr(codex_client, "CodexClient", Client)
    monkeypatch.setattr(chatgpt, "HOME", tmp_path / "home")
    monkeypatch.setattr(chatgpt, "WORK", tmp_path / "work")
    with pytest.raises(RuntimeError):
        REAL_MAKE_CLIENT()
    assert made["client"].closed is True


# ---------------------------------------------------------------------------
# Account
# ---------------------------------------------------------------------------
def test_a_chatgpt_account_is_connected_with_its_plan_and_no_email_is_logged(caplog):
    caplog.set_level(logging.DEBUG)
    assert chat_with(FakeClient()).account() == ("connected", "plus")
    assert "person@example.test" not in caplog.text


@pytest.mark.parametrize("account", [None, SimpleNamespace(type="apiKey")])
def test_no_account_or_an_api_key_counts_as_signed_out(account):
    assert chat_with(FakeClient(account=account)).account() == ("signed_out", "")


def test_a_failing_account_read_is_signed_out_and_its_text_is_not_logged(caplog):
    caplog.set_level(logging.DEBUG)

    class Broken(FakeClient):
        def account_read(self, params=None):
            raise RuntimeError("person@example.test")

    assert chat_with(Broken()).account() == ("signed_out", "")
    assert "person@example.test" not in caplog.text


def test_sign_in_returns_at_once_and_reports_once(monkeypatch):
    client = FakeClient()
    opened, done = [], []
    finished = threading.Event()
    chat = chat_with(client)
    chat.sign_in(opened.append, lambda ok, message: (done.append((ok, message)), finished.set()))
    assert finished.wait(5)
    assert opened == ["https://auth.example.test/start?state=SECRET-URL"]
    assert done[0][0] is True and len(done) == 1
    assert ("account_login_start", {"type": "chatgpt"}) in client.calls


def test_a_second_sign_in_while_one_waits_opens_the_same_page(monkeypatch):
    client = FakeClient()
    opened_first, opened_second, done = [], [], []
    finished = threading.Event()
    chat = chat_with(client)
    chat.sign_in(opened_first.append, lambda ok, message: (done.append(ok), finished.set()))
    for _ in range(200):
        if opened_first:
            break
        time.sleep(0.01)
    chat.sign_in(opened_second.append, lambda ok, message: done.append("second"))
    assert opened_second == opened_first
    client.released.set()
    assert finished.wait(5)
    assert done == [True]


def test_a_sign_in_that_runs_too_long_is_cancelled(monkeypatch):
    monkeypatch.setattr(chatgpt, "SIGN_IN_SECONDS", 0.05)
    client = FakeClient()
    done, finished = [], threading.Event()
    chat_with(client).sign_in(lambda url: None, lambda ok, message: (done.append(ok), finished.set()))
    assert finished.wait(5)
    assert ("account_login_cancel", "login-1") in client.calls
    assert done == [False]


def test_sign_out_logs_out_and_forgets_the_threads(usage):
    client = FakeClient()
    chat = chat_with(client)
    chat.ask("first")
    chat.sign_out()
    assert ("account_logout",) in client.calls
    chat.ask("second")
    assert client.threads == 2                       # the thread was forgotten: a new one was made


def test_stop_closes_the_client():
    client = FakeClient()
    chat = chat_with(client)
    chat.account()
    chat.stop()
    assert client.closed is True


# ---------------------------------------------------------------------------
# Turns
# ---------------------------------------------------------------------------
def test_a_reply_is_stored_as_a_chatgpt_turn_and_the_model_is_kept(usage):
    chat = chat_with(FakeClient())
    assert chat.ask("What is the capital?") == "Hello there."
    turns = stored()
    assert [t["role"] for t in turns] == ["user", "assistant"]
    assert all(t["engine"] == "chatgpt" for t in turns)
    assert turns[1]["text"] == "Hello there." and turns[1]["model"] == "gpt-6-luna"
    assert chat.model == "gpt-6-luna"


def test_the_first_message_carries_the_system_prompt_and_the_thread_is_made_with_thread_params(tmp_path, monkeypatch):
    monkeypatch.setattr(chatgpt, "WORK", tmp_path / "work")
    client = FakeClient()
    chat_with(client, system_prompt="You are Friday.").ask("Hi")
    params = [c[1] for c in client.calls if c[0] == "thread/start"][0]
    assert params == chatgpt.thread_params("You are Friday.")
    assert client.turns[0] == ("th-1", "Hi")


def test_a_second_turn_reuses_the_thread_and_sends_no_history(usage):
    client = FakeClient()
    chat = chat_with(client)
    chat.ask("first question")
    chat.ask("second question")
    assert client.threads == 1
    assert [thread for thread, _ in client.turns] == ["th-1", "th-1"]
    assert "Earlier in this conversation" not in client.turns[1][1]


def test_a_new_thread_is_given_the_earlier_history_of_the_conversation(usage):
    conversations.append({"role": "user", "text": "earlier question", "engine": "local", "model": "m"})
    conversations.append({"role": "assistant", "text": "earlier answer", "engine": "local", "model": "m"})
    client = FakeClient()
    chat_with(client).ask("now")
    sent = client.turns[0][1]
    assert "[Earlier in this conversation" in sent
    assert "earlier question" in sent and "earlier answer" in sent
    assert sent.endswith("now")


def test_a_command_item_is_refused_nothing_is_stored_and_the_turn_is_interrupted(usage):
    client = FakeClient(turn_script=[item("item/started", "commandExecution"), completed()])
    reply = chat_with(client).ask("run a command")
    assert reply == chatgpt.SORRY
    assert stored() == []
    assert ("interrupt", "tu-1") in client.calls
    assert client.closed is True


@pytest.mark.parametrize("kind", ["fileChange", "mcpToolCall", "webSearch"])
def test_any_other_item_type_also_stops_the_turn(usage, kind):
    client = FakeClient(turn_script=[delta("Partly."), item("item/completed", kind), completed()])
    assert chat_with(client).ask("do something") == chatgpt.SORRY
    assert stored() == []


def test_signed_out_and_api_key_accounts_make_no_turn(usage):
    for account in (None, SimpleNamespace(type="apiKey")):
        client = FakeClient(account=account)
        assert chat_with(client).ask("hello") == chatgpt.NOT_SIGNED_IN
        assert client.turns == []
        assert stored() == []


def test_a_thread_with_instruction_files_is_not_used(usage):
    client = FakeClient(instruction_sources=["AGENTS.md"])
    assert chat_with(client).ask("hello") == chatgpt.SORRY
    assert client.turns == []
    assert stored() == []


def test_streamed_sentences_are_spoken_and_streamed_chars_is_the_spoken_start(usage):
    client = FakeClient(turn_script=[delta("First sentence here. "), delta("Second one."), completed()])
    spoken = []
    chat = chat_with(client)
    reply = chat.ask("tell me", on_sentence=spoken.append, cancel=threading.Event())
    assert reply == "First sentence here. Second one."
    assert spoken == ["First sentence here.", "Second one."]
    assert chat.streamed_chars == len(reply)


def test_without_a_sentence_callback_nothing_is_spoken_and_streamed_chars_is_zero(usage):
    chat = chat_with(FakeClient())
    chat.ask("hello")
    assert chat.streamed_chars == 0


def test_cancel_interrupts_the_turn_and_stops_the_speech(usage):
    cancel = threading.Event()
    client = FakeClient(turn_script=[delta("First sentence here. Second"), HOLD, completed("interrupted")])
    spoken = []

    def on_sentence(text):
        spoken.append(text)
        cancel.set()                                 # the Stop button, while the first sentence is spoken

    chat = chat_with(client)
    reply = chat.ask("tell me", on_sentence=on_sentence, cancel=cancel)
    assert ("interrupt", "tu-1") in client.calls
    assert spoken == ["First sentence here."]
    assert reply == "First sentence here. Second"    # a cancelled turn with partial text returns that text
    assert chat.streamed_chars == len("First sentence here.")
    assert [t["text"] for t in stored()][-1] == reply


def test_a_cancelled_turn_with_no_text_is_sorry_and_stores_nothing(usage):
    cancel = threading.Event()
    cancel.set()
    client = FakeClient(turn_script=[HOLD, completed("interrupted")])
    assert chat_with(client).ask("tell me", on_sentence=lambda text: None, cancel=cancel) == chatgpt.SORRY
    assert stored() == []


def test_a_turn_that_failed_is_sorry_and_stores_nothing(usage):
    client = FakeClient(turn_script=[delta("Half"), completed("failed")])
    assert chat_with(client).ask("hello") == chatgpt.SORRY
    assert stored() == []


def test_a_hung_server_is_closed_after_the_timeout(usage, monkeypatch):
    monkeypatch.setattr(chatgpt, "TIMEOUT_SECONDS", 0.2)
    client = FakeClient(turn_script=[HOLD, delta("late"), completed()])
    assert chat_with(client).ask("hello") == chatgpt.SORRY
    assert client.closed is True
    assert stored() == []


def test_errors_log_only_the_type_and_never_the_question_or_the_reply(usage, caplog):
    caplog.set_level(logging.DEBUG)
    client = FakeClient()
    client.raise_on_notification = RuntimeError("SECRET-QUESTION SECRET-REPLY")
    assert chat_with(client).ask("SECRET-QUESTION") == chatgpt.SORRY
    assert "SECRET" not in caplog.text
    assert usage[-1][0][0] == "chatgpt" and usage[-1][1]["ok"] is False
    assert usage[-1][1]["error"] == "RuntimeError"


def test_each_turn_is_one_usage_record_with_the_model(usage):
    chat_with(FakeClient()).ask("hello")
    assert len(usage) == 1
    args, kwargs = usage[0]
    assert args[:3] == ("chatgpt", "gpt-6-luna", "chat")
    assert kwargs["ok"] is True and kwargs["error"] == ""


def test_a_client_that_raised_is_dropped_and_the_next_call_makes_a_new_one(usage):
    good = FakeClient()
    factories = [RuntimeError("cannot start"), good]

    def factory():
        made = factories.pop(0)
        if isinstance(made, Exception):
            raise made
        return made

    chat = chatgpt.ChatGPT(system_prompt="SYS", client_factory=factory)
    assert chat.ask("first") == chatgpt.NOT_SIGNED_IN
    assert chat.ask("second") == "Hello there."


def test_probe_reports_the_item_types_and_stores_nothing(usage):
    client = FakeClient(turn_script=[delta("Probe reply."), item("item/started", "commandExecution"), completed()])
    reply, types = chat_with(client).probe("what can you do")
    assert reply == "Probe reply."
    assert types == ["commandExecution"]
    assert stored() == []
    assert client.closed is False                     # no fail-closed abort in a probe


# ---------------------------------------------------------------------------
# Sign-in state for the Settings block and the reader's attribute names
# ---------------------------------------------------------------------------
def test_real_openai_codex_models_are_read_the_same_way(usage):
    client = FakeClient(turn_script=[
        SimpleNamespace(method="item/agentMessage/delta", payload=AgentMessageDeltaNotification.model_validate(
            {"delta": "Real reply.", "itemId": "i1", "threadId": "th-1", "turnId": "tu-1"})),
        SimpleNamespace(method="turn/completed", payload=TurnCompletedNotification.model_validate(
            {"threadId": "th-1", "turn": {"id": "tu-1", "items": [], "status": "completed"}}))])
    assert chat_with(client).ask("hello") == "Real reply."


def test_real_command_item_is_refused(usage):
    started = ItemStartedNotification.model_construct(
        item=ThreadItem.model_construct(root=CommandExecutionThreadItem.model_construct(type="commandExecution")),
        started_at_ms=0, thread_id="th-1", turn_id="tu-1")
    client = FakeClient(turn_script=[SimpleNamespace(method="item/started", payload=started), completed()])
    assert chat_with(client).ask("run") == chatgpt.SORRY
    assert ("interrupt", "tu-1") in client.calls
    assert TurnStatus.completed.value == "completed"


# ---------------------------------------------------------------------------
# Server: the Tier 2 branch, the three WebSocket answers, Settings
# ---------------------------------------------------------------------------
class FakeChatGPT:
    def __init__(self, reply="From ChatGPT.", state=("connected", "plus"), signing=False):
        self.reply = reply
        self.asks = []
        self.streamed_chars = 0
        self.model = "gpt-6-luna"
        self.ended = 0
        self.stopped = 0
        self.state = state
        self.signing = signing
        self.sign_in_calls = 0
        self.signed_out = 0

    def ask(self, text, context="", on_sentence=None, cancel=None):
        self.asks.append({"text": text, "context": context})
        return self.reply

    def end_conversation(self):
        self.ended += 1

    def stop(self):
        self.stopped += 1

    def account(self):
        return self.state

    def signing_in(self):
        return self.signing

    def sign_in(self, open_url, on_done):
        self.sign_in_calls += 1

    def sign_out(self):
        self.signed_out += 1


def _chatgpt_engine(env, monkeypatch, chat=None):
    monkeypatch.setattr(server.settings, "engine", lambda: "chatgpt")
    monkeypatch.setattr(server.settings, "stream_replies", lambda: False)
    monkeypatch.setattr(server.settings, "web_search", lambda: "off")
    monkeypatch.setattr(usage_log, "record", lambda *args, **kwargs: None)
    spoken, claude_calls = [], []

    class Claude(FakeBrain):
        def ask(self, *args, **kwargs):
            claude_calls.append(args)
            return "Claude says."

    env.j.brain = Claude()
    env.j.speak_reply = spoken.append
    env.j.chatgpt = chat if chat is not None else FakeChatGPT()
    return spoken, claude_calls, env.j.chatgpt


def test_settings_accepts_chatgpt(monkeypatch):
    assert "chatgpt" in settings.ENGINES
    monkeypatch.setattr(settings, "_read_preferences", lambda: {"engine": "chatgpt", "profile": "personal"})
    assert settings.engine() == "chatgpt"
    settings.save_engine("chatgpt")
    assert settings.engine() == "chatgpt"


def _local_answers(monkeypatch, seen):
    """Local first (the user's decision): the local model answers; its context is recorded in seen."""
    import local_chat as lc

    def turn(self, text, system_prompt, model, context="", **kwargs):
        seen.append(context)
        return lc.Turn(reply="Local reply.")
    monkeypatch.setattr(lc.LocalChat, "turn", turn)


def test_with_engine_chatgpt_the_local_model_answers_and_chatgpt_waits_for_a_yes(env, monkeypatch):
    spoken, claude_calls, chat = _chatgpt_engine(env, monkeypatch)
    seen = []
    _local_answers(monkeypatch, seen)
    _handle(env, "explain the plan in detail")
    assert spoken == ["Local reply."]
    assert chat.asks == []                     # ChatGPT is not called without a yes
    assert claude_calls == []


def test_private_facts_are_not_in_the_chatgpt_context(env, monkeypatch):
    spoken, claude_calls, chat = _chatgpt_engine(env, monkeypatch)
    asked, seen = [], []

    def known_facts(text, open_only=False):
        asked.append(open_only)
        return "PRIVATE-MAIL-FACT" if not open_only else "OPEN-FACT"

    monkeypatch.setattr(kb_search, "known_facts", known_facts)
    _local_answers(monkeypatch, seen)
    _handle(env, "explain the plan in detail")
    assert asked == [True]
    assert all("PRIVATE-MAIL-FACT" not in context for context in seen)   # the first hop: open facts only
    assert chat.asks == []


def test_a_google_calendar_request_never_reaches_chatgpt(env, monkeypatch):
    spoken, claude_calls, chat = _chatgpt_engine(env, monkeypatch)
    _handle(env, "what is on my calendar today")
    assert chat.asks == []
    assert claude_calls == []


def test_chatgpt_status_message_says_connected_with_the_plan(env, monkeypatch):
    env.j.chatgpt = FakeChatGPT(state=("connected", "plus"))
    assert env.j.chatgpt_status_message() == {"type": "chatgpt", "state": "connected", "plan": "plus", "message": ""}


def test_chatgpt_status_message_says_signing_in_while_a_sign_in_waits(env, monkeypatch):
    env.j.chatgpt = FakeChatGPT(state=("signed_out", ""), signing=True)
    assert env.j.chatgpt_status_message()["state"] == "signing_in"
    env.j.chatgpt = FakeChatGPT(state=("signed_out", ""))
    assert env.j.chatgpt_status_message()["state"] == "signed_out"


def test_chatgpt_sign_in_answers_signing_in_and_reports_the_answer_later(env, monkeypatch):
    sent = []
    env.j.send_from_thread = sent.append
    chat = FakeChatGPT(state=("signed_out", ""))

    def sign_in(open_url, on_done):
        chat.sign_in_calls += 1
        on_done(True, "Signed in with ChatGPT.")

    chat.sign_in = sign_in
    env.j.chatgpt = chat
    assert env.j.chatgpt_sign_in() == {"type": "chatgpt", "state": "signing_in", "plan": "", "message": ""}
    assert sent == [{"type": "chatgpt", "state": "signed_out", "plan": "", "message": "Signed in with ChatGPT."}]


def test_chatgpt_sign_in_does_nothing_when_already_connected(env, monkeypatch):
    chat = FakeChatGPT(state=("connected", "plus"))
    env.j.chatgpt = chat
    assert env.j.chatgpt_sign_in()["state"] == "connected"
    assert chat.sign_in_calls == 0


def test_chatgpt_sign_out_answers_signed_out(env, monkeypatch):
    chat = FakeChatGPT(state=("signed_out", ""))
    env.j.chatgpt = chat
    assert env.j.chatgpt_sign_out() == {"type": "chatgpt", "state": "signed_out", "plan": "",
                                        "message": "Signed out of ChatGPT."}
    assert chat.signed_out == 1


def test_close_the_conversation_ends_the_chatgpt_one_too(env, monkeypatch):
    spoken, claude_calls, chat = _chatgpt_engine(env, monkeypatch)
    _handle(env, "close the conversation")
    assert chat.ended == 1

# ---------------------------------------------------------------------------
# One deadline for the whole answer; no Codex process just for Settings
# ---------------------------------------------------------------------------
class BlockingClient(FakeClient):
    """Blocks in thread/start or turn/start until close() is called, as a hung server would."""

    def __init__(self, block="turn", **kwargs):
        super().__init__(**kwargs)
        self.block = block

    def _hang(self):
        self.released.wait(5)
        raise RuntimeError("closed while waiting")

    def request(self, method, params, response_model=None):
        if self.block == "thread":
            self._hang()
        return super().request(method, params, response_model)

    def turn_start(self, thread_id, input_items, params=None):
        if self.block == "turn":
            self._hang()
        return super().turn_start(thread_id, input_items, params)


@pytest.mark.parametrize("block", ["thread", "turn"])
def test_a_hung_server_is_cut_off_by_one_deadline_and_the_next_call_gets_a_new_client(usage, monkeypatch, block):
    monkeypatch.setattr(chatgpt, "TIMEOUT_SECONDS", 0.2)
    first = BlockingClient(block=block)
    second = FakeClient()
    clients = [first, second]
    chat = chatgpt.ChatGPT(system_prompt="SYS", client_factory=lambda: clients.pop(0))
    started = time.monotonic()
    assert chat.ask("hello") == chatgpt.SORRY
    assert time.monotonic() - started < 3
    assert first.closed is True
    assert stored() == []
    assert chat.ask("again") == "Hello there."
    assert second.turns and second.turns[0][1].endswith("again")


def test_a_hung_probe_is_cut_off_too(monkeypatch):
    monkeypatch.setattr(chatgpt, "TIMEOUT_SECONDS", 0.2)
    first = BlockingClient(block="turn")
    chat = chatgpt.ChatGPT(client_factory=lambda: first)
    assert chat.probe("hi") == (chatgpt.SORRY, [])
    assert first.closed is True


def test_settings_alone_does_not_start_codex(monkeypatch, tmp_path, usage):
    monkeypatch.setattr(chatgpt, "HOME", tmp_path / "never_used")
    made = []

    def factory():
        made.append(1)
        return FakeClient()

    monkeypatch.setattr(chatgpt, "make_client", factory)
    chat = chatgpt.ChatGPT()
    assert chat.account() == ("signed_out", "")
    assert chat.ask("hi") == chatgpt.NOT_SIGNED_IN
    assert made == []


def test_sign_in_still_starts_codex_when_the_home_folder_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(chatgpt, "HOME", tmp_path / "never_used")
    client, made, done = FakeClient(), [], threading.Event()

    def factory():
        made.append(1)
        return client

    monkeypatch.setattr(chatgpt, "make_client", factory)
    chatgpt.ChatGPT().sign_in(lambda url: None, lambda ok, message: done.set())
    assert done.wait(5)
    assert made == [1]
