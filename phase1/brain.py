"""
One long-lived Claude conversation for Jarvis, on the Claude Agent SDK.

A single ClaudeSDKClient stays connected, so the conversation and its MCP
servers start once instead of once per question. The conversation id is saved
to a file, so the next start resumes it. Saying "close the conversation" (or
"new conversation") ends it. Quitting Jarvis keeps it.

Named background tasks run with the SDK's one-shot query(); when one finishes,
on_done(name, text, ok) is called.
"""

import asyncio
import json
import re
import threading
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, query

HERE = Path(__file__).parent
DEFAULT_SESSION_FILE = HERE / "data" / "claude_session.json"
TIMEOUT_SECONDS = 180            # one answer
TASK_TIMEOUT_SECONDS = 900       # one background task
SETTING_SOURCES = ["user", "project", "local"]
SORRY = "Sorry, Claude had a problem with that. Check the terminal."

CLOSE_PATTERN = re.compile(
    r"\b(close|end|new|start a new)\s+(the\s+)?(conversation|chat)\b|\bnew conversation\b",
    re.IGNORECASE,
)
BACKGROUND_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:run|start)\s+(?:a\s+)?background\s+(?:task|session)"
    r"(?:\s+(?:called|named)\s+([A-Za-z][\w-]{0,29}))?\s*[:,]?\s+(.+?)\s*$",
    re.IGNORECASE,
)


def build_message(text, context=""):
    """Prefix the user's words with the current context, if there is any."""
    return f"[Where things stand: {context}]\n{text}" if context else text


def is_close_command(text):
    """True when the user asks to end the conversation."""
    return bool(CLOSE_PATTERN.search(text or ""))


def parse_background_command(text):
    """Return (name or None, prompt) for 'run a background task ...', else None."""
    match = BACKGROUND_PATTERN.match(text or "")
    if not match:
        return None
    return match.group(1), match.group(2)


class Brain:
    def __init__(self, model="haiku", system_prompt="", cwd=None, session_file=None,
                 client_factory=None, query_fn=None, max_tasks=3):
        self.model = model
        self.system_prompt = system_prompt
        self.cwd = Path(cwd) if cwd else None
        self.session_file = Path(session_file) if session_file else DEFAULT_SESSION_FILE
        self.client_factory = client_factory or (lambda options: ClaudeSDKClient(options=options))
        self.query_fn = query_fn or query
        self.max_tasks = max_tasks
        self.session_id = self._load_id()
        self.client = None
        self.client_model = None
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self._answer_lock = None     # created on the loop at first use
        self._tasks = {}
        self._tasks_lock = threading.Lock()

    # -- saved conversation id ------------------------------------------------
    def _load_id(self):
        try:
            data = json.loads(self.session_file.read_text(encoding="utf-8"))
            sid = data.get("id")
        except (OSError, ValueError, AttributeError):
            return None
        return sid if isinstance(sid, str) and sid else None

    def _save_id(self, session_id):
        self.session_file.parent.mkdir(parents=True, exist_ok=True)
        self.session_file.write_text(
            json.dumps({"id": session_id, "model": self.model}), encoding="utf-8")

    def _clear_id(self):
        try:
            self.session_file.unlink()
        except FileNotFoundError:
            pass

    # -- SDK client -------------------------------------------------------------
    def _options(self, resume=None):
        kwargs = {
            "model": self.model,
            "cwd": self.cwd,
            "setting_sources": SETTING_SOURCES,
            "permission_mode": "default",
            "resume": resume,
        }
        if self.system_prompt:
            kwargs["system_prompt"] = {"type": "preset", "preset": "claude_code",
                                       "append": self.system_prompt}
        return ClaudeAgentOptions(**kwargs)

    async def _connect(self, resume):
        self.client = self.client_factory(self._options(resume))
        await self.client.connect()
        self.client_model = self.model

    async def _disconnect(self):
        client, self.client = self.client, None
        if client:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def _ask_async(self, text, context):
        if self._answer_lock is None:
            self._answer_lock = asyncio.Lock()
        async with self._answer_lock:
            resumed = False
            result = None
            try:
                if self.client is None or self.client_model != self.model:
                    await self._disconnect()
                    resumed = bool(self.session_id)
                    await self._connect(self.session_id)
                await self.client.query(build_message(text, context))
                async for msg in self.client.receive_response():
                    if type(msg).__name__ == "ResultMessage":
                        result = msg
                        if result.session_id and result.session_id != self.session_id:
                            self.session_id = result.session_id
                            self._save_id(self.session_id)
            except Exception:
                await self._disconnect()
                if resumed:
                    # The resume failed: start a fresh conversation next time.
                    self._clear_id()
                    self.session_id = None
                return SORRY
            if result is None or result.is_error:
                return SORRY
            return (result.result or "").strip() or SORRY

    async def _timed_ask(self, text, context):
        try:
            return await asyncio.wait_for(self._ask_async(text, context), TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            # Keep the saved id: a slow answer must not forget the conversation.
            await self._disconnect()
            return SORRY

    async def _set_model(self, model):
        if model != self.model:
            self.model = model
            await self._disconnect()   # the next ask resumes the same conversation

    async def _end(self):
        await self._disconnect()
        self.session_id = None
        self._clear_id()

    async def _run_task(self, name, prompt, on_done):
        text, ok = SORRY, False
        try:
            async with asyncio.timeout(TASK_TIMEOUT_SECONDS):
                async for msg in self.query_fn(prompt=prompt, options=self._options(resume=None)):
                    if type(msg).__name__ == "ResultMessage":
                        text = (msg.result or "").strip() or SORRY
                        ok = not msg.is_error
        except Exception:
            text, ok = SORRY, False
        finally:
            with self._tasks_lock:
                self._tasks.pop(name, None)
        try:
            on_done(name, text, ok)
        except Exception as error:
            print("Background task callback failed:", error)

    # -- public API -------------------------------------------------------------
    def ask(self, text, context=""):
        """Blocking. Call it from a worker thread, not from the GUI or audio thread."""
        try:
            return asyncio.run_coroutine_threadsafe(
                self._timed_ask(text, context), self.loop).result()
        except Exception:
            return SORRY

    def set_model(self, model):
        """Switch model. The conversation continues on the new model."""
        asyncio.run_coroutine_threadsafe(self._set_model(model), self.loop).result()

    def stop(self):
        """Stop the connection when Jarvis quits. The saved id is kept."""
        asyncio.run_coroutine_threadsafe(self._disconnect(), self.loop).result()

    def end_conversation(self):
        """End the conversation. The next question starts a fresh one."""
        asyncio.run_coroutine_threadsafe(self._end(), self.loop).result()

    def start_task(self, name, prompt, on_done):
        """Start a named background task. Return False if the name is in use or the limit is hit."""
        with self._tasks_lock:
            if name in self._tasks or len(self._tasks) >= self.max_tasks:
                return False
            self._tasks[name] = True
        asyncio.run_coroutine_threadsafe(self._run_task(name, prompt, on_done), self.loop)
        return True

    def running_tasks(self):
        with self._tasks_lock:
            return sorted(self._tasks)
