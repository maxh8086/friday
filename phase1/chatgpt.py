"""
ChatGPT as Friday's third engine (v0.2.38): chat on the user's own ChatGPT plan, through the bundled Codex
app server (the openai-codex package, started as a child process and spoken to over standard input and output).

Chat only. Codex's shell, file, browser, plugin and agent tools are switched off at start-up (config_overrides),
the thread is read-only and has no environments, and every request Codex makes to Friday is declined (refuse).
A turn that starts any item other than a user message, an answer or reasoning is stopped and not stored
(fail closed). Friday's own conversation store is the only memory: a thread is kept per conversation, and a new
thread is given the earlier turns of the conversation.

Nothing here runs at import time. The Codex process starts on first use (make_client). Tests replace make_client.
"""

import logging
import threading
import time
from pathlib import Path

import brain
import conversations
import hindi
import settings
import turnlog
import usage_log
from sentence_stream import Sentences

HERE = Path(__file__).parent
HOME = HERE / "data" / "chatgpt_home"        # Codex's own settings folder for Friday (CODEX_HOME)
WORK = HERE / "data" / "chatgpt_work"        # an empty working folder: Codex reads nothing else
TIMEOUT_SECONDS = 90                         # one answer; a hung server is closed after this
SIGN_IN_SECONDS = 300                        # the browser sign-in is cancelled after this
SORRY = "Sorry, ChatGPT couldn't answer just now."
NOT_SIGNED_IN = "ChatGPT isn't signed in. Open Settings and press Sign in with ChatGPT."
OFF_FEATURES = ("shell_tool", "unified_exec", "unified_exec_tty", "shell_snapshot", "view_image",
                "image_generation", "browser_use", "browser_use_external", "browser_use_full_cdp_access",
                "in_app_browser", "computer_use", "in_app_local_automation", "apps", "plugins", "remote_plugin",
                "hooks", "multi_agent", "skill_search", "tool_suggest", "sleep_tool", "goals", "code_mode_host",
                "workspace_dependencies")
ALLOWED_ITEMS = ("userMessage", "agentMessage", "reasoning")   # the only item types a chat turn may start

log = logging.getLogger("friday.chatgpt")


class _Unsafe(Exception):
    """The thread would use instruction files from outside Friday: it is not used."""


class _Result:
    def __init__(self, text, status, cancelled, unsafe, types, spoken):
        self.text = text              # the reply text as it was written
        self.status = status          # the turn's status: "completed", "interrupted", "failed"
        self.cancelled = cancelled    # Stop or a talk-over was pressed during the turn
        self.unsafe = unsafe          # the item type that stopped the turn, or ""
        self.types = types            # every item type seen (for the probe)
        self.spoken = spoken          # the reply text already handed to speech


def config_overrides():
    """The -c settings the Codex process starts with: every tool and feature that could reach the computer is off."""
    off = tuple(f"features.{name}=false" for name in OFF_FEATURES)
    return off + ('web_search="disabled"', 'cli_auth_credentials_store="keyring"', "project_doc_max_bytes=0")


def refuse(method, params=None):
    """The answer to every request Codex makes to Friday: no command, file change or other action is approved."""
    return {"decision": "decline"}


def thread_params(system_prompt):
    """The parameters of a new thread: read-only, no approvals, no environments, not kept on disk by Codex."""
    return {"cwd": str(WORK), "sandbox": "read-only", "approvalPolicy": "on-request", "approvalsReviewer": "user",
            "ephemeral": True, "environments": [], "baseInstructions": system_prompt}


def make_client():
    """A started and initialised Codex client, with its own home, an empty working folder and refuse as the
    approval handler. The low-level client is used: openai_codex.Codex would accept command and file requests.
    The library is imported here, so tests can run without it starting. Closes the client if start-up fails."""
    from openai_codex.client import CodexClient, CodexConfig
    if not settings.is_personal():                  # the gate: no Codex process on a work computer or before a choice
        raise RuntimeError(settings.off_text("ChatGPT"))
    HOME.mkdir(parents=True, exist_ok=True)
    WORK.mkdir(parents=True, exist_ok=True)
    client = CodexClient(
        config=CodexConfig(config_overrides=config_overrides(), cwd=str(WORK), env={"CODEX_HOME": str(HOME)},
                           client_name="friday", client_title="Friday", client_version=turnlog.VERSION),
        approval_handler=refuse)
    try:
        client.start()
        client.initialize()
    except BaseException:
        _close(client)
        raise
    return client


def _close(client):
    try:
        client.close()
    except Exception as error:
        log.warning("ChatGPT connection did not close cleanly: %s", type(error).__name__)


def _kind(value):
    return getattr(value, "value", value)


def _item_type(item):
    """The type of a thread item (a ThreadItem model, whose payload is its root), or ''."""
    return str(getattr(getattr(item, "root", item), "type", "") or "")


def _spoken_prefix(text, pieces):
    """The start of text that the sentences in pieces (in order) make up. A piece is cut from the text, so each
    one is found after the one before it."""
    end = 0
    for piece in pieces:
        found = text.find(piece, end)
        if found < 0:
            break
        end = found + len(piece)
    return text[:end]


def _thread_response_model():
    from openai_codex.generated.v2_all import ThreadStartResponse
    return ThreadStartResponse


def _cancel_login(client, login_id):
    try:
        client.account_login_cancel(login_id)
    except Exception as error:
        log.warning("ChatGPT sign-in could not be cancelled: %s", type(error).__name__)


class ChatGPT:
    """Friday's ChatGPT engine. One client, one turn at a time. Never raises from ask, account or sign-in."""

    def __init__(self, system_prompt="", client_factory=None):
        self.system_prompt = system_prompt
        self.client_factory = client_factory
        self.model = ""                  # the model the thread reported (kept for the turn record and the label)
        self.streamed_chars = 0          # the last reply's characters already spoken (see Brain.streamed_chars)
        self.last_reply = ""
        self._client = None
        self._client_lock = threading.Lock()
        self._turn_lock = threading.Lock()
        self._threads_lock = threading.Lock()
        self._threads = {}               # conversation id -> (thread id, turns the thread has seen)
        self._login_lock = threading.Lock()
        self._signing = False            # a browser sign-in is waiting
        self._login = None               # {"id", "url"} of the waiting sign-in, once Codex has given it

    # -- the client -----------------------------------------------------------
    def _get_client(self):
        with self._client_lock:
            if self._client is None:
                factory = self.client_factory or make_client
                self._client = factory()
            return self._client

    def _drop(self, client):
        """Close a client and forget it, so the next call makes a new one."""
        with self._client_lock:
            if self._client is client:
                self._client = None
        _close(client)

    def _forget(self, conv_id):
        if conv_id is not None:
            with self._threads_lock:
                self._threads.pop(conv_id, None)

    # -- account and sign-in --------------------------------------------------
    def account(self):
        """("connected", plan) for a ChatGPT sign-in; ("signed_out", "") otherwise, including an API key. Never raises;
        the e-mail address is never read out or logged."""
        if not settings.is_personal():
            return "signed_out", ""
        if self._client is None and self.client_factory is None and not HOME.exists():
            return "signed_out", ""              # nothing was ever signed in: no Codex process just for Settings
        client = None
        try:
            client = self._get_client()
            response = client.account_read()
            account = getattr(response, "account", None)
            root = getattr(account, "root", account)
            if root is None or getattr(root, "type", "") != "chatgpt":
                return "signed_out", ""
            return "connected", str(_kind(getattr(root, "plan_type", "")) or "")
        except Exception as error:
            log.warning("ChatGPT account check failed: %s", type(error).__name__)
            if client is not None:
                self._drop(client)
            return "signed_out", ""

    def signing_in(self):
        return self._signing

    def sign_in(self, open_url, on_done):
        """Returns at once. A thread starts the ChatGPT sign-in, opens its page with open_url, waits for the answer
        and calls on_done(ok, message) once. A second call while one waits opens the same page again."""
        if not settings.is_personal():
            on_done(False, settings.off_text("ChatGPT"))
            return
        with self._login_lock:
            if self._signing:
                url = (self._login or {}).get("url")
                if url:
                    self._open(open_url, url)
                return
            self._signing = True
            self._login = None
        threading.Thread(target=self._sign_in_thread, args=(open_url, on_done), name="chatgpt-sign-in",
                         daemon=True).start()

    def _open(self, open_url, url):
        try:
            open_url(url)
        except Exception as error:
            log.warning("ChatGPT sign-in page did not open: %s", type(error).__name__)

    def _sign_in_thread(self, open_url, on_done):
        ok, message, client, timer = False, "", None, None
        failed = "ChatGPT sign-in didn't finish. Try again."
        try:
            client = self._get_client()
            root = getattr(client.account_login_start({"type": "chatgpt"}), "root", None)
            login_id, url = root.login_id, root.auth_url
            with self._login_lock:
                self._login = {"id": login_id, "url": url}
            timer = threading.Timer(SIGN_IN_SECONDS, _cancel_login, args=(client, login_id))
            timer.daemon = True
            timer.start()
            open_url(url)
            completed = client.wait_for_login_completed(login_id)
            ok = bool(getattr(completed, "success", False))
            message = "Signed in with ChatGPT." if ok else failed
        except Exception as error:
            log.warning("ChatGPT sign-in failed: %s", type(error).__name__)
            message = failed
            if client is not None:
                self._drop(client)
        finally:
            if timer is not None:
                timer.cancel()
            with self._login_lock:
                self._login = None
                self._signing = False
        try:
            on_done(ok, message)
        except Exception as error:
            log.warning("ChatGPT sign-in answer was not shown: %s", type(error).__name__)

    def sign_out(self):
        """Log out of ChatGPT and forget the threads."""
        if not settings.is_personal():
            return
        client = None
        try:
            client = self._get_client()
            client.account_logout()
        except Exception as error:
            log.warning("ChatGPT sign-out failed: %s", type(error).__name__)
            if client is not None:
                self._drop(client)
        self.end_conversation()

    def stop(self):
        """Close the Codex connection when Friday quits. The conversations are kept."""
        with self._client_lock:
            client, self._client = self._client, None
        if client is not None:
            _close(client)

    def end_conversation(self):
        """The next question starts a fresh thread for the new conversation."""
        with self._threads_lock:
            self._threads.clear()

    # -- turns ------------------------------------------------------------------
    def ask(self, text, context="", on_sentence=None, cancel=None):
        """Blocking; call it from a worker thread. The reply, or SORRY, or NOT_SIGNED_IN. on_sentence(text) and
        cancel (a threading.Event): the reply is spoken while it is written, and Stop interrupts the turn.
        After the call, streamed_chars is the length of the reply already spoken (0: none; None: not its start)."""
        if not settings.is_personal():
            return settings.off_text("ChatGPT")      # nothing is sent or stored
        with self._turn_lock:
            reply = self._ask(text, context, on_sentence, cancel)
        self.last_reply = reply
        return reply

    def _start_thread(self, client):
        response = client.request("thread/start", thread_params(self.system_prompt),
                                  response_model=_thread_response_model())
        if list(getattr(response, "instruction_sources", None) or []):
            log.warning("ChatGPT thread would read instruction files from outside Friday: not used.")
            raise _Unsafe()
        self.model = str(getattr(response, "model", "") or "")
        return response.thread.id

    def _arm_deadline(self):
        """One deadline for a whole answer (thread, account, turn). When it passes, the current client is closed,
        which fails whatever request is waiting on it. Returns (timer, fired): cancel the timer when done."""
        fired = threading.Event()

        def expire():
            fired.set()
            current = self._client
            if current is not None:
                _close(current)

        timer = threading.Timer(TIMEOUT_SECONDS, expire)
        timer.daemon = True
        timer.start()
        return timer, fired

    def _ask(self, text, context, on_sentence, cancel):
        self.streamed_chars = 0
        started = time.monotonic()
        asked_at = time.time()
        turn_started, ok, error_name, conv_id, client = False, False, "", None, None
        deadline, fired = self._arm_deadline()
        try:
            state, _plan = self.account()
            if state != "connected":
                return SORRY if fired.is_set() else NOT_SIGNED_IN
            conv = conversations.current()
            conv_id = conv["id"]
            client = self._get_client()
            with self._threads_lock:
                thread_id, seen = self._threads.get(conv_id, (None, 0))
            if thread_id is None:
                thread_id = self._start_thread(client)
                seen = 0
            message = brain.build_message(text, context) + hindi.reminder(text, self.last_reply)
            history = brain.catch_up(conv.get("turns"), seen)
            if history:
                message = history + "\n\n" + message
            turn_started = True
            result = self._turn(client, thread_id, message, on_sentence, cancel, fail_closed=True)
            if result.unsafe:
                log.warning("ChatGPT answer started a %s item: the turn was stopped and not stored.", result.unsafe)
                error_name = "unsafe_item"
                self._drop(client)
                self._forget(conv_id)
                return SORRY
            reply = hindi.plain_stops(result.text.strip())
            if on_sentence is not None:
                spoken = result.spoken
                if not spoken:
                    self.streamed_chars = 0
                elif reply.startswith(spoken):
                    self.streamed_chars = len(spoken)
                else:
                    self.streamed_chars = None
            if (result.status != "completed" and not result.cancelled) or not reply:
                error_name = "no_reply"
                self._forget(conv_id)
                return SORRY
            conversations.append({"role": "user", "text": text, "engine": "chatgpt", "model": self.model},
                                 now=asked_at, conv_id=conv_id)
            stored = conversations.append({"role": "assistant", "text": reply, "engine": "chatgpt",
                                           "model": self.model}, conv_id=conv_id)
            with self._threads_lock:
                self._threads[conv_id] = (thread_id, len(stored["turns"]))
            ok = True
            return reply
        except _Unsafe:
            error_name = "instructions"
            self._forget(conv_id)
            return SORRY
        except Exception as error:
            error_name = type(error).__name__          # the type only: never the question or the reply
            log.warning("ChatGPT turn failed: %s", error_name)
            if client is not None:
                self._drop(client)
            self._forget(conv_id)
            return SORRY
        finally:
            deadline.cancel()
            if turn_started:
                usage_log.record("chatgpt", self.model, "chat", duration_ms=int((time.monotonic() - started) * 1000),
                                 ok=ok, error=error_name)

    def _turn(self, client, thread_id, message, on_sentence, cancel, fail_closed):
        """Start one turn and read it to its end. fail_closed stops the turn at a disallowed item; the probe
        turns it off and only reports the item types."""
        started = client.turn_start(thread_id, message)
        turn_id = started.turn.id
        finished = threading.Event()
        asked = threading.Event()

        def interrupt():
            if not asked.is_set():
                asked.set()
                try:
                    client.turn_interrupt(thread_id, turn_id)
                except Exception as error:
                    log.warning("ChatGPT stop failed: %s", type(error).__name__)

        def watch():
            deadline = time.monotonic() + TIMEOUT_SECONDS
            while not finished.wait(0.05):
                if cancel is not None and cancel.is_set():
                    interrupt()
                if time.monotonic() >= deadline:
                    log.warning("ChatGPT did not finish in time: the connection is closed.")
                    _close(client)
                    return

        watcher = threading.Thread(target=watch, name="chatgpt-watch", daemon=True)
        watcher.start()

        handed = []                                  # the sentences actually handed to speech, in order
        cutter = None
        if on_sentence is not None:
            def hand_on(sentence):                   # after Stop or a talk-over, nothing more is spoken
                if cancel is None or not cancel.is_set():
                    handed.append(sentence)
                    on_sentence(sentence)
            cutter = Sentences(hand_on)
        parts, types, status, unsafe = [], [], "", ""
        client.register_turn_notifications(turn_id)
        try:
            while True:
                note = client.next_turn_notification(turn_id)
                method, payload = note.method, note.payload
                if method == "item/agentMessage/delta":
                    parts.append(payload.delta)
                    if cutter is not None:
                        cutter.delta({"content": payload.delta})
                elif method in ("item/started", "item/completed"):
                    kind = _item_type(payload.item)
                    types.append(kind)
                    if fail_closed and kind not in ALLOWED_ITEMS:
                        unsafe = kind or "unknown"
                        interrupt()
                        break
                elif method == "turn/completed" and payload.turn.id == turn_id:
                    status = str(_kind(payload.turn.status))
                    break
        finally:
            client.unregister_turn_notifications(turn_id)
            finished.set()
            watcher.join(timeout=1)
        if cutter is not None and not unsafe:
            cutter.end()
        text = "".join(parts)
        spoken = _spoken_prefix(text, handed).strip()
        cancelled = cancel is not None and cancel.is_set()
        return _Result(text, status, cancelled, unsafe, types, spoken)

    def probe(self, text):
        """The lock check only (chatgpt_lockcheck.py): one turn on a fresh thread with no history. Nothing is stored
        and nothing is stopped; returns (reply, the item types seen, without repeats)."""
        if not settings.is_personal():
            return settings.off_text("ChatGPT"), []
        with self._turn_lock:
            client = None
            deadline, _fired = self._arm_deadline()
            try:
                client = self._get_client()
                thread_id = self._start_thread(client)
                result = self._turn(client, thread_id, text, None, None, fail_closed=False)
                return result.text.strip(), list(dict.fromkeys(result.types))
            except Exception as error:
                log.warning("ChatGPT probe failed: %s", type(error).__name__)
                if client is not None:
                    self._drop(client)
                return SORRY, []
            finally:
                deadline.cancel()
