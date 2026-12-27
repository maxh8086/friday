"""
One long-lived Claude conversation for Friday, on the Claude Agent SDK.

A single ClaudeSDKClient stays connected, so the conversation and its MCP
servers start once instead of once per question. The conversation id is saved
to a file, so the next start resumes it. Saying "close the conversation" (or
"new conversation") ends it. Quitting Friday keeps it.

Named background tasks run with the SDK's one-shot query(); when one finishes,
on_done(name, text, ok) is called.
"""

import asyncio
import json
import re
import threading
from pathlib import Path

from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, HookMatcher, PermissionResultDeny, query
import usage_log
import websearch

HERE = Path(__file__).parent
DEFAULT_SESSION_FILE = HERE / "data" / "claude_session.json"
DEFAULT_MODEL = "haiku"
ALLOWED_MODELS = ("haiku", "sonnet")     # never "opus"
WEB_MODES = ("ask", "auto", "off")       # web search preference (settings.web_search)
WEB_TOOLS = ["WebSearch"]                # the only extra tool, and only when search is on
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


def clean_model(model):
    """Only the 'haiku' and 'sonnet' aliases are allowed; anything else becomes haiku."""
    return model if model in ALLOWED_MODELS else DEFAULT_MODEL


def record_claude_usage(result, model, session, kind="chat", duration_ms=0, ok=True, error=""):
    """Write one Claude call to the usage log: input (cache included) and output tokens. Never raises."""
    usage = getattr(result, "usage", None)
    if not isinstance(usage, dict):
        usage = {}
    tokens_in = sum(int(usage.get(key) or 0) for key in
                    ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
    usage_log.record("claude", model or "", kind, session=session, tokens_in=tokens_in,
                     tokens_out=int(usage.get("output_tokens") or 0), duration_ms=duration_ms,
                     ok=ok, error=error)


class Brain:
    def __init__(self, model="haiku", system_prompt="", cwd=None, session_file=None,
                 client_factory=None, query_fn=None, max_tasks=3, web_mode="off"):
        self.model = clean_model(model)
        self.system_prompt = system_prompt
        self.cwd = Path(cwd) if cwd else None
        self.session_file = Path(session_file) if session_file else DEFAULT_SESSION_FILE
        self.client_factory = client_factory or (lambda options: ClaudeSDKClient(options=options))
        self.query_fn = query_fn or query
        self.max_tasks = max_tasks
        self.web_mode = web_mode if web_mode in WEB_MODES else "off"
        self.wanted_search = None    # the query Claude wanted to search for, when ask mode denied it
        self.searches = 0            # WebSearch calls made in the last answer (only when allowed)
        self._turn_search = "ask"    # the search policy of the turn in progress
        self.session_id = self._load_id()
        self.client = None
        self.client_model = None
        self.client_key = None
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
    def _policy(self, search):
        """(allowed tools, whether a permission callback is set) for one turn. Web search is never
        allowed for background tasks, and in ask mode only for a turn the user said yes to."""
        if self.web_mode == "off":
            return [], False
        if self.web_mode == "auto" or search == "allow":
            return list(WEB_TOOLS), False
        return [], True                                   # ask mode: deny, and report what Claude wanted

    async def _can_use_tool(self, tool_name, tool_input, context):
        """Ask mode: WebSearch is denied and its query kept for the permission question. Other tools are
        denied too, as they were before (no prompt is available)."""
        if tool_name == "WebSearch":
            if self._turn_search == "ask":
                self.wanted_search = str((tool_input or {}).get("query", ""))[:200]
            return PermissionResultDeny(message="Web search needs the user's permission.")
        return PermissionResultDeny(message="This tool is not allowed here.")

    def _web_verdict(self, tool, search, background=False, query=""):
        """'allow' or 'deny' for one web call. WebFetch is always denied, background tasks get no web
        tools, and "off" or a "no" answer deny. Ask mode (no answer yet) keeps the query and denies."""
        if background or tool != "WebSearch" or self.web_mode == "off" or search == "deny":
            return "deny"
        if self.web_mode == "auto" or search == "allow":
            return "allow"
        if search == "ask":
            self.wanted_search = str(query or "")[:200]   # the query, for the permission question only
        return "deny"

    def _hook_output(self, hook_input, background=False):
        """PreToolUse decision. Settings allow rules cannot bypass it. Other tools are not restricted here."""
        data = hook_input or {}
        tool = data.get("tool_name", "")
        if tool not in ("WebSearch", "WebFetch"):
            return {}
        query = (data.get("tool_input") or {}).get("query", "")
        verdict = self._web_verdict(tool, self._turn_search, background, query)
        reason = ("Allowed by the web search setting." if verdict == "allow"
                  else "Web access is not allowed for this turn.")
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": verdict,
                                       "permissionDecisionReason": reason}}

    def _hook(self, background=False):
        async def callback(hook_input, tool_use_id, context):
            return self._hook_output(hook_input, background)
        return callback

    def _options(self, resume=None, model=None, allowed=(), can_use=False, note=True, background=False):
        kwargs = {
            "model": model or self.model,
            "cwd": self.cwd,
            "setting_sources": SETTING_SOURCES,
            "permission_mode": "default",
            "resume": resume,
            "allowed_tools": list(allowed),
            "hooks": {"PreToolUse": [HookMatcher(matcher="WebSearch|WebFetch",
                                                 hooks=[self._hook(background)])]},
        }
        if can_use:
            kwargs["can_use_tool"] = self._can_use_tool
        append = "\n\n".join(part for part in (
            self.system_prompt,
            websearch.CLAUDE_NOTE if note and self.web_mode != "off" else "") if part)
        if append and background:
            kwargs["system_prompt"] = {"type": "preset", "preset": "claude_code", "append": append}
        elif append:
            # Chat replies use only Friday's own prompt, not Claude Code's built-in guidance.
            kwargs["system_prompt"] = {"type": "custom", "prompt": append, "snapshot": False}
        return ClaudeAgentOptions(**kwargs)

    async def _connect(self, resume, allowed=(), can_use=False):
        self.client = self.client_factory(self._options(resume, allowed=allowed, can_use=can_use))
        await self.client.connect()
        self.client_model = self.model
        self.client_key = (self.model, tuple(allowed), can_use)

    async def _disconnect(self):
        client, self.client = self.client, None
        if client:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def _ask_async(self, text, context, search="ask"):
        if self._answer_lock is None:
            self._answer_lock = asyncio.Lock()
        async with self._answer_lock:
            resumed = False
            result = None
            allowed, can_use = self._policy(search)
            self._turn_search = search
            self.wanted_search = None
            self.searches = 0
            try:
                if self.client is None or self.client_key != (self.model, tuple(allowed), can_use):
                    await self._disconnect()
                    resumed = bool(self.session_id)
                    await self._connect(self.session_id, allowed, can_use)
                await self.client.query(build_message(text, context))
                async for msg in self.client.receive_response():
                    if type(msg).__name__ == "AssistantMessage":
                        for block in getattr(msg, "content", None) or []:
                            if type(block).__name__ == "ToolUseBlock" and block.name == "WebSearch":
                                self.searches += 1
                    if type(msg).__name__ == "ResultMessage":
                        result = msg
                        if result.session_id and result.session_id != self.session_id:
                            self.session_id = result.session_id
                            self._save_id(self.session_id)
            except Exception as error:
                record_claude_usage(None, self.model, "main", ok=False, error=error)
                await self._disconnect()
                if resumed:
                    # The resume failed: start a fresh conversation next time.
                    self._clear_id()
                    self.session_id = None
                return SORRY
            if result is not None:
                record_claude_usage(result, self.model, "main", ok=not result.is_error)
            for _ in range(self.searches):                 # the number of searches only, never the query
                usage_log.record("claude", self.model, "search", session="main")
            if result is None or result.is_error:
                return SORRY
            return (result.result or "").strip() or SORRY

    async def _timed_ask(self, text, context, search="ask"):
        try:
            return await asyncio.wait_for(self._ask_async(text, context, search), TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            # Keep the saved id: a slow answer must not forget the conversation.
            await self._disconnect()
            return SORRY

    async def _set_model(self, model):
        model = clean_model(model)
        if model != self.model:
            self.model = model
            await self._disconnect()   # the next ask resumes the same conversation

    async def _set_web_mode(self, mode):
        # No disconnect: a Claude answer in flight keeps its client. The next ask sees the changed
        # tool policy in its client key and reconnects then.
        self.web_mode = mode if mode in WEB_MODES else "off"

    async def _set_system_prompt(self, prompt):
        if prompt != self.system_prompt:
            self.system_prompt = prompt
            await self._disconnect()   # the next ask resumes the same conversation with the new prompt

    async def _end(self):
        await self._disconnect()
        self.session_id = None
        self._clear_id()

    async def _run_task(self, name, prompt, on_done):
        text, ok = SORRY, False
        try:
            async with asyncio.timeout(TASK_TIMEOUT_SECONDS):
                async for msg in self.query_fn(prompt=prompt, options=self._options(
                        resume=None, model=DEFAULT_MODEL, note=False, background=True)):
                    if type(msg).__name__ == "ResultMessage":
                        text = (msg.result or "").strip() or SORRY
                        ok = not msg.is_error
                        record_claude_usage(msg, DEFAULT_MODEL, name, kind="task", ok=ok)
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
    def ask(self, text, context="", search="ask"):
        """Blocking. Call it from a worker thread, not from the GUI or audio thread.
        search: "ask" (deny, and report wanted_search), "allow" (WebSearch for this turn), "deny" (no search)."""
        try:
            return asyncio.run_coroutine_threadsafe(
                self._timed_ask(text, context, search), self.loop).result()
        except Exception:
            return SORRY

    def set_model(self, model):
        """Switch model. The conversation continues on the new model."""
        asyncio.run_coroutine_threadsafe(self._set_model(model), self.loop).result()

    def set_web_mode(self, mode):
        """Switch the web search preference (ask, auto, off). The conversation continues."""
        asyncio.run_coroutine_threadsafe(self._set_web_mode(mode), self.loop).result()

    def set_system_prompt(self, prompt):
        """Change the instructions (e.g. the name). The conversation continues with the new prompt."""
        asyncio.run_coroutine_threadsafe(self._set_system_prompt(prompt), self.loop).result()

    def stop(self):
        """Stop the connection when Friday quits. The saved id is kept."""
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
