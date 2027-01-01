"""
One long-lived Claude conversation for Friday, on the Claude Agent SDK.

A single ClaudeSDKClient stays connected, so the conversation and its MCP
servers start once instead of once per question. The conversation itself is kept
in the conversation store (conversations.py); the Claude session id and how many
turns it has seen are stored with it, so the next start resumes it. Turns made by
the Local engine are sent to Claude as an "earlier in this conversation" block.
Saying "close the conversation" (or "new conversation") starts a new one and
deletes nothing. Quitting Friday keeps it.

Named background tasks run with the SDK's one-shot query(); when one finishes,
on_done(name, text, ok) is called.
"""

import asyncio
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

from claude_agent_sdk import (ClaudeAgentOptions, ClaudeSDKClient, HookMatcher, PermissionResultDeny,
                              delete_session, get_session_messages, query)
import askclaude
import commandapproval
import conversations
import hindi
import kb_mcp
import settings
import usage_log
import websearch
from sentence_stream import Sentences   # the sentence cutter shared with the Local engine

HERE = Path(__file__).parent
DATA_DIR = HERE / "data"
DEFAULT_SESSION_FILE = DATA_DIR / "claude_session.json"   # read once, by the first-start import only
SEED_EXCHANGES = 20                      # unseen turns sent to Claude: the newest 20 exchanges ...
SEED_CHARS = 12000                       # ... and at most this many characters
NO_SESSION = re.compile(r"no such (conversation|session)|no conversation found|(session|conversation)\b.*not found",
                        re.IGNORECASE)   # the CLI's "cannot resume" errors (a new session is started)
DEFAULT_MODEL = "haiku"
ALLOWED_MODELS = ("haiku", "sonnet")     # never "opus"
WEB_MODES = ("ask", "auto", "off")       # web search preference (settings.web_search)
WEB_TOOLS = ["WebSearch"]                # the only extra tool, and only when search is on
CHAT_TOOLS = ["Read", "Grep", "Glob"]    # the whole tool set for chat turns (plus WebSearch per the web setting)
BACKGROUND_TOOLS = ["Read", "Grep", "Glob", "Edit", "Write", "Bash"]   # the whole set for background tasks
# Background tasks get no tool pre-approved. Edit and Write run with acceptEdits (inside cwd only), and the
# hook refuses any write under DATA_DIR. Each Bash command waits for the owner's Yes or No (commandapproval.py).
TIMEOUT_SECONDS = 180            # one answer
TASK_TIMEOUT_SECONDS = 900       # one background task
COMMAND_WAIT_SECONDS = commandapproval.MAX_WAIT_SECONDS   # the owner's clock (commandapproval) covers the queue ahead
HOOK_TIMEOUT_SECONDS = COMMAND_WAIT_SECONDS + 30         # the CLI drops a hook after 60 s by default; this is longer than the wait
SETTING_SOURCES = ["user", "project", "local"]
SORRY = "Sorry, Claude had a problem with that. Check the terminal."
SIGNED_OUT = "Claude isn't signed in on this computer. Open a terminal, run claude, sign in, then ask me again."

def failed(reply):
    """True when a reply is one of Friday's failure texts (not signed in, or any other problem)."""
    return reply in (SORRY, SIGNED_OUT)

def _is_signed_out(msg):
    """The SDK reports a signed-out Claude as an AssistantMessage with this error (its own text is never used)."""
    return type(msg).__name__ == "AssistantMessage" and getattr(msg, "error", None) == "authentication_failed"

CLOSE_PATTERN = re.compile(
    # English: the whole request only ("how do I end a chat politely" is not a close)
    r"^\s*(please\s+)?((close|end|new|start a new)\s+(the\s+|a\s+)?(conversation|chat)|new conversation)(\s+please)?[\s.!?]*$"
    # Hindi: only as the whole request, optionally with a conversation word ("लाइट बंद करो" is not a close)
    r"|^\s*(?:(?:ये|यह|conversation|chat|बातचीत)\s+)?(?:band\s+karo|बंद\s+करो)[\s।.!?]*$",
    re.IGNORECASE,
)
BACKGROUND_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:run|start)\s+(?:a\s+)?background\s+(?:task|session)"
    r"(?:\s+(?:called|named)\s+([A-Za-z][\w-]{0,29}))?\s*[:,]?\s+(.+?)\s*$",
    re.IGNORECASE,
)


async def _deny_every_tool(hook_input, tool_use_id, context):
    """PreToolUse for the one-off question: no tool is ever allowed."""
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": "No tools are available for this question."}}


def build_message(text, context=""):
    """Prefix the user's words with the current context, if there is any."""
    return f"[Where things stand: {context}]\n{text}" if context else text


def _under_data(file_path):
    """True when a file path is inside Friday's data folder (or cannot be checked: then it counts as inside)."""
    try:
        return Path(str(file_path)).resolve().is_relative_to(DATA_DIR.resolve())
    except (OSError, ValueError, RuntimeError):
        return True


GLOB_CHARS = set("*?[{")


def _is_within(child, parent):
    """True when child is parent or inside it. Case is ignored where the filesystem ignores it (Windows)."""
    c = Path(os.path.normcase(str(child)))
    p = Path(os.path.normcase(str(parent)))
    return c == p or p in c.parents


def _touches_data(folder):
    """True when a folder is the data folder, inside it, or contains it (a search there could reach it)."""
    data = DATA_DIR.resolve()
    return _is_within(folder, data) or _is_within(data, folder)


def _plain_path(text):
    """A path as the search will see it: '~' expanded, and on Windows a Git Bash drive form (/c/...) made into c:/...."""
    text = os.path.expanduser(str(text))
    if sys.platform == "win32" and re.match(r"^/[A-Za-z]/", text):
        text = text[1] + ":" + text[2:]
    return text


def _reaches_data(tool, tool_input, cwd):
    """True when a Read, Grep or Glob call could reach Friday's data folder. Relative paths resolve from cwd
    (the process folder when cwd is None). Grep and Glob search from path, or from cwd when path is absent.
    Glob's pattern may be absolute or contain '..' (refused outright). An unresolvable path counts as reaching it."""
    try:
        base = Path(cwd).resolve() if cwd else Path.cwd().resolve()
        data = tool_input or {}
        if tool == "Read":
            file_path = data.get("file_path")
            if not file_path:
                return False                          # no path named: nothing to read, nothing reached
            return _touches_data(base / Path(_plain_path(file_path)))
        if tool == "Grep":
            path = data.get("path")
            return _touches_data(base / Path(_plain_path(path)) if path else base)
        if tool == "Glob":
            pattern = data.get("pattern")
            if not pattern:
                return False                          # no pattern: the search matches nothing
            pattern = _plain_path(pattern)
            if ".." in re.split(r"[\\/]", pattern):
                return True
            path = data.get("path")
            root = base / Path(_plain_path(path)) if path else base
            parts = (root / Path(pattern)).parts     # an absolute pattern replaces the root, as the search does
            fixed = []
            for part in parts:
                if any(char in GLOB_CHARS for char in part):
                    break
                fixed.append(part)
            return _touches_data(Path(*fixed) if fixed else root)
    except (OSError, ValueError, RuntimeError, TypeError):
        return True
    return False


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


def catch_up(turns, seen):
    """A labelled block of the conversation turns that the Claude session has not seen yet (those made by
    the Local engine, or all of them for a new session): the newest 20 exchanges and 12,000 characters at
    most, and it says when older turns were left out. "" when nothing is unseen."""
    unseen = list(turns or [])[max(0, int(seen or 0)):]
    unseen = [turn for turn in unseen if not (isinstance(turn, dict) and (turn.get("private") or turn.get("local_only")))]   # engines never get them
    if not unseen:
        return ""
    kept, size = [], 0
    for turn in reversed(unseen[-2 * SEED_EXCHANGES:]):
        line = f"{'User' if turn.get('role') == 'user' else 'Friday'}: {turn.get('text', '')}"
        if size + len(line) > SEED_CHARS:
            break
        kept.append(line)
        size += len(line)
    kept.reverse()
    left_out = len(unseen) - len(kept)
    note = f" {left_out} older turn(s) were left out." if left_out else ""
    return "[Earlier in this conversation, which you have not seen yet:" + note + "\n" + "\n".join(kept) + "]"


PREFIX = re.compile(r"^\[Where things stand: .*?\]\n", re.DOTALL)   # the context build_message adds to a question


def _text_of(message):
    """The text of a transcript message: its text blocks, joined. Tool results and other blocks give ''."""
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(str(block.get("text", "")) for block in content
                     if isinstance(block, dict) and block.get("type") == "text")


def _claude_turns(session_id, reader=None):
    """The turns of a saved Claude session as {'role', 'text'} dicts, read with the SDK's transcript reader
    (or the injected reader). Tool results are skipped and the context prefix is stripped. Returns None when
    the transcript cannot be read or holds no turns, so no marker is written and the next start retries."""
    read = reader or get_session_messages
    try:
        messages = read(session_id)
    except Exception:
        return None
    turns = []
    for item in messages or []:
        if getattr(item, "type", None) not in ("user", "assistant"):
            continue
        text = _text_of(getattr(item, "message", None))
        text = PREFIX.sub("", text, count=1)
        if text.startswith("[Earlier in this conversation") and "]\n\n" in text:
            text = text.split("]\n\n", 1)[1]           # the catch-up block sent with an unseen turn
        if text.strip():
            turns.append({"role": item.type, "text": text})
    return turns or None


def delete_claude_session(session_id):
    """Delete a Claude transcript. A transcript already gone counts as deleted."""
    try:
        delete_session(session_id)
    except FileNotFoundError:
        pass


def sweep_store():
    """Archive idle conversations and delete old archived ones (startup, and hourly in the server).
    Returns the counts from conversations.sweep."""
    return conversations.sweep(delete_claude=delete_claude_session)


def import_first_start(session_file=None, local_history_file=None, transcript_reader=None):
    """First start only: import the saved Claude session and the Local history into the conversation store.
    The marker written by the store stops a second import. Returns True when the import ran."""
    path = Path(session_file) if session_file else DEFAULT_SESSION_FILE
    try:
        sid = json.loads(path.read_text(encoding="utf-8")).get("id")
    except (OSError, ValueError, AttributeError):
        sid = None
    sid = sid if isinstance(sid, str) and sid else None
    turns = _claude_turns(sid, transcript_reader) if sid else None
    return conversations.import_first_start(sid, turns, local_history_file or DATA_DIR / "local_history.json")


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


def streams(web_mode, text, conv):
    """True when the live Claude turn may be spoken while it is written: the web search mode is "auto" or "off"
    (never "ask", where Claude may need to ask first), and the request is not Hindi or Hinglish. conv: the current
    conversation, for the reply before this one (hindi.wants_hinglish)."""
    if web_mode not in ("auto", "off"):
        return False
    last = next((turn.get("text", "") for turn in reversed((conv or {}).get("turns") or [])
                 if turn.get("role") == "assistant"), "")
    return not hindi.wants_hinglish(text, last)


class Brain:
    def __init__(self, model="haiku", system_prompt="", cwd=None, session_file=None,
                 client_factory=None, query_fn=None, max_tasks=3, web_mode="off", command_approver=None):
        self.model = clean_model(model)
        # (task name, command) -> concurrent.futures.Future of True (run) or False (deny). None denies every command.
        self.command_approver = command_approver
        self.system_prompt = system_prompt
        self.cwd = Path(cwd) if cwd else None
        self.session_file = Path(session_file) if session_file else DEFAULT_SESSION_FILE
        self.client_factory = client_factory or (lambda options: ClaudeSDKClient(options=options))
        self.query_fn = query_fn or query
        self.max_tasks = max_tasks
        self.web_mode = web_mode if web_mode in WEB_MODES else "off"
        self.wanted_search = None    # the query Claude wanted to search for, when ask mode denied it
        self.searches = 0            # WebSearch calls made in the last answer (only when allowed)
        self._signed_out = False     # the request in progress was refused for sign-in (see SIGNED_OUT)
        self.last_reply = ""         # the last chat reply, for the Hindi reminder (never stored or shown)
        self._turn_search = "ask"    # the search policy of the turn in progress
        self.client = None
        self.client_model = None
        self.client_key = None
        self.streamed_chars = 0      # the last reply's characters already spoken while written (see ask); None: not the start
        self._last_consumed = None   # the text of the last top-level message handed to on_sentence
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()
        self._answer_lock = None     # created on the loop at first use
        self._tasks = {}
        self._tasks_lock = threading.Lock()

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

    def _tools(self, background=False):
        """The only built-in tools a turn may use (the SDK's tools list). Chat: read-only tools, plus WebSearch when
        search is on. Background tasks: read, edit, write and Bash. Chat turns also get the memory's ask_memory
        (MCP, see _options and _hook_output). No other MCP servers, messaging or scheduling."""
        if background:
            return list(BACKGROUND_TOOLS)
        return list(CHAT_TOOLS) + (list(WEB_TOOLS) if self.web_mode != "off" else [])

    def _hook_output(self, hook_input, background=False):
        """PreToolUse decision for every tool. Settings allow rules cannot bypass it: a tool outside the
        allow-list is denied, and web calls follow the web search policy."""
        data = hook_input or {}
        tool = data.get("tool_name", "")
        if tool == kb_mcp.TOOL and not background:          # the memory's open facts (kb_mcp.py); nothing else from MCP
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                           "permissionDecisionReason": "Friday's memory, open facts only."}}
        if tool not in self._tools(background):
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "deny",
                                           "permissionDecisionReason": "This tool is not available to Friday."}}
        if background and tool in ("Edit", "Write") and _under_data((data.get("tool_input") or {}).get("file_path", "")):
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                           "permissionDecisionReason": "Background tasks may not change Friday's data."}}
        if tool in ("Read", "Grep", "Glob") and _reaches_data(tool, data.get("tool_input"), self.cwd):
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                           "permissionDecisionReason": "Friday's data folder is not available to Claude."}}
        if tool not in ("WebSearch", "WebFetch"):
            return {}
        query = (data.get("tool_input") or {}).get("query", "")
        verdict = self._web_verdict(tool, self._turn_search, background, query)
        reason = ("Allowed by the web search setting." if verdict == "allow"
                  else "Web access is not allowed for this turn.")
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": verdict,
                                       "permissionDecisionReason": reason}}

    async def _approve_command(self, task_name, hook_input):
        """A background task's Bash command: the owner says yes or no (commandapproval.py). No approver, a no,
        or no answer in time is a deny. Awaited here on the Brain's loop, so the server's loop is not held."""
        command = str(((hook_input or {}).get("tool_input") or {}).get("command", ""))
        yes = False
        if self.command_approver is not None:
            try:
                future = self.command_approver(task_name, command)
                yes = bool(await asyncio.wait_for(asyncio.wrap_future(future), COMMAND_WAIT_SECONDS))
            except Exception:
                yes = False
        reason = "The owner approved this command." if yes else "The owner did not approve this command."
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": "allow" if yes else "deny",
                                       "permissionDecisionReason": reason}}

    def _hook(self, background=False, task_name=""):
        async def callback(hook_input, tool_use_id, context):
            if background and (hook_input or {}).get("tool_name") == "Bash":
                return await self._approve_command(task_name, hook_input)
            return self._hook_output(hook_input, background)
        return callback

    def _options(self, resume=None, model=None, allowed=(), can_use=False, note=True, background=False, task_name="",
                 stream=False):
        # The background hook waits for the owner, so it gets a longer timeout than the SDK's 60 s default.
        # A background hook that fails (raises, times out) blocks the call: it must never fall through to the
        # normal permission flow, where a settings allow rule or acceptEdits could run a command unasked.
        matcher = HookMatcher(matcher=None, hooks=[self._hook(background, task_name)],
                              timeout=HOOK_TIMEOUT_SECONDS if background else None,
                              on_failure="block" if background else None)
        kwargs = {
            "model": model or self.model,
            "cwd": self.cwd,
            # Chat turns load no user, project or local settings; background tasks keep them.
            "setting_sources": SETTING_SOURCES if background else [],
            "permission_mode": "acceptEdits" if background else "default",   # edits inside cwd only; no pre-approved tools
            "resume": resume,
            "tools": self._tools(background),
            "strict_mcp_config": True,
            "allowed_tools": list(allowed),
            "hooks": {"PreToolUse": [matcher]},
            "include_partial_messages": stream,   # text deltas for a reply spoken while it is written
        }
        if not background:                       # chat turns only: the memory's ask_memory tool (kb_mcp.py)
            kwargs["mcp_servers"] = {kb_mcp.NAME: kb_mcp.server()}
            kwargs["allowed_tools"] = [kb_mcp.TOOL, *kwargs["allowed_tools"]]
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

    async def _connect(self, resume, allowed=(), can_use=False, stream=False):
        if not settings.is_personal():           # the last line of defence: no client on a work computer
            raise RuntimeError(settings.off_text("Claude"))
        self.client = self.client_factory(self._options(resume, allowed=allowed, can_use=can_use, stream=stream))
        await self.client.connect()
        self.client_model = self.model
        self.client_key = (self.model, tuple(allowed), can_use, stream)

    async def _disconnect(self):
        client, self.client = self.client, None
        if client:
            try:
                await client.disconnect()
            except Exception:
                pass

    async def _run_query(self, text, context, conv, session, seen, allowed, can_use, stream=False,
                         on_sentence=None, cancel=None):
        """One query on the client for this conversation. Returns the ResultMessage, or None.
        stream: the sentences of the top-level text are handed to on_sentence as they are written (see ask)."""
        key = (self.model, tuple(allowed), can_use, conv["id"], stream)
        if self.client is None or self.client_key != key:
            await self._disconnect()
            await self._connect(session, allowed, can_use, stream)   # resumes the Claude session of the conversation
            self.client_key = key
        message = build_message(text, context) + hindi.reminder(text, self.last_reply)
        block = catch_up(conv.get("turns"), seen)
        if block:
            message = block + "\n\n" + message
        await self.client.query(message)
        result = None
        cutter = None                  # the sentence cutter of the current top-level message (a new one each message)
        interrupted = False
        self._last_consumed = None

        def pass_on(sentence):         # after Stop or a talk-over, nothing more is handed on
            if cancel is None or not cancel.is_set():
                on_sentence(sentence)

        async for msg in self.client.receive_response():
            if stream and not interrupted and cancel is not None and cancel.is_set():
                interrupted = True     # Stop or a talk-over: the query is interrupted; the response is still drained
                try:
                    await self.client.interrupt()
                except Exception:
                    pass
            kind = type(msg).__name__
            top = getattr(msg, "parent_tool_use_id", None) is None   # a sub-agent's text or tool input is never spoken
            if stream and kind == "StreamEvent" and top:
                event = getattr(msg, "event", None) or {}
                what = event.get("type")
                block = event.get("content_block") or {}
                delta = event.get("delta") or {}
                if what == "message_start":
                    cutter = Sentences(pass_on)
                elif cutter is None:
                    continue
                elif what == "content_block_start" and block.get("type") == "tool_use":
                    cutter.end()                                 # the text before a tool call is complete
                    cutter.delta({"tool_calls": [block]})        # nothing after it in this message is spoken
                elif what == "content_block_delta" and delta.get("type") == "text_delta":
                    cutter.delta({"content": delta.get("text", "")})
                elif what == "message_stop":
                    cutter.end()
                continue
            if _is_signed_out(msg):
                self._signed_out = True
            if kind == "AssistantMessage":
                for part in getattr(msg, "content", None) or []:
                    if type(part).__name__ == "ToolUseBlock" and part.name == "WebSearch":
                        self.searches += 1
            if kind == "ResultMessage":
                result = msg
        if stream:
            self._last_consumed = cutter.consumed() if cutter is not None else ""
        return result

    async def _ask_async(self, text, context, search="ask", on_sentence=None, cancel=None):
        if not settings.is_personal():           # before any conversation, client or query is touched
            return settings.off_text("Claude")
        started_at = time.monotonic()
        if self._answer_lock is None:
            self._answer_lock = asyncio.Lock()
        async with self._answer_lock:
            asked_at = time.time()                       # the request's time: when it was asked, not when answered
            allowed, can_use = self._policy(search)
            self._turn_search = search
            self.wanted_search = None
            self.searches = 0
            self.streamed_chars = 0
            conv = conversations.current()
            conv_id = conv["id"]
            session, seen = conv.get("claude_session"), int(conv.get("claude_seen") or 0)
            stream = on_sentence is not None and streams(self.web_mode, text, conv)
            self._signed_out = False                     # a flag never carries over to the next request
            result = None
            for attempt in range(2):
                try:
                    result = await self._run_query(text, context, conv, session, seen, allowed, can_use,
                                                   stream, on_sentence, cancel)
                    break
                except Exception as error:
                    record_claude_usage(None, self.model, "main", ok=False, error=error,
                                        duration_ms=int((time.monotonic() - started_at) * 1000))
                    await self._disconnect()
                    if attempt == 0 and session and NO_SESSION.search(str(error)):
                        # The saved session cannot be resumed: start a new one, seeded with every turn.
                        session, seen = None, 0
                        conversations.set_claude(conv_id, None, 0)
                        continue
                    return SIGNED_OUT if self._signed_out else SORRY   # any other error keeps the session id
            new_session = (result.session_id if result is not None and result.session_id else None) or session
            if result is not None:
                record_claude_usage(result, self.model, "main", ok=not result.is_error,
                                    duration_ms=int((time.monotonic() - started_at) * 1000))
            for _ in range(self.searches):                 # the number of searches only, never the query
                usage_log.record("claude", self.model, "search", session="main")
            reply = (result.result or "").strip() if result is not None and not result.is_error else ""
            reply = hindi.plain_stops(reply)
            if stream:                                     # what was spoken as the start of the reply
                consumed = self._last_consumed or ""
                if not consumed:
                    self.streamed_chars = 0                # nothing spoken yet: the whole reply is spoken
                elif reply.startswith(consumed):
                    self.streamed_chars = len(consumed)
                else:
                    self.streamed_chars = None             # the reply was tidied at its start (the server logs it)
            if search == "ask" and self.wanted_search:
                # The permission question is not stored: the server asks it, and the yes or no stores the
                # question once. The session has seen this turn, so it is not sent again.
                conversations.set_claude(conv_id, new_session, len(conv["turns"]))
                return reply
            if not reply:
                conversations.set_claude(conv_id, new_session, seen)
                return SIGNED_OUT if self._signed_out else SORRY
            conversations.append({"role": "user", "text": text, "engine": "claude", "model": self.model},
                                 now=asked_at, conv_id=conv_id)
            stored = conversations.append({"role": "assistant", "text": reply, "engine": "claude",
                                           "model": self.model, "searched": bool(self.searches)}, conv_id=conv_id)
            conversations.set_claude(conv_id, new_session, len(stored["turns"]))   # the session has now seen all
            return reply

    async def _timed_ask(self, text, context, search="ask", on_sentence=None, cancel=None):
        try:
            return await asyncio.wait_for(self._ask_async(text, context, search, on_sentence, cancel), TIMEOUT_SECONDS)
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
        # A new conversation becomes current. The old one is kept (it is archived later, never deleted here).
        await self._disconnect()
        conversations.create()

    async def _once(self, text):
        """One question with no tools and no conversation (Ask Claude from the Local engine). Never raises."""
        reply, ok, signed_out = "", False, False
        if not settings.is_personal():
            return settings.off_text("Claude")
        try:
            options = ClaudeAgentOptions(
                model=DEFAULT_MODEL, tools=[], strict_mcp_config=True, permission_mode="default",
                setting_sources=[], cwd=self.cwd,   # no user, project or local settings, CLAUDE.md, hooks or plugins
                system_prompt={"type": "custom", "prompt": askclaude.SYSTEM, "snapshot": False},
                hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[_deny_every_tool])]})
            async with asyncio.timeout(TIMEOUT_SECONDS):
                async for msg in self.query_fn(prompt=text, options=options):
                    signed_out = signed_out or _is_signed_out(msg)
                    if type(msg).__name__ == "ResultMessage":
                        ok = not msg.is_error
                        reply = (msg.result or "").strip()
                        record_claude_usage(msg, DEFAULT_MODEL, "ask", kind="ask", ok=ok)
        except Exception:
            ok = False
        return reply if ok and reply else (SIGNED_OUT if signed_out else SORRY)

    async def _run_task(self, name, prompt, on_done):
        text, ok, signed_out = SORRY, False, False
        if not settings.is_personal():           # no query on a work computer; the task is simply not run
            with self._tasks_lock:
                self._tasks.pop(name, None)
            on_done(name, settings.off_text("Claude"), False)
            return
        try:
            async with asyncio.timeout(TASK_TIMEOUT_SECONDS):
                async for msg in self.query_fn(prompt=prompt, options=self._options(
                        resume=None, model=DEFAULT_MODEL, note=False, background=True, task_name=name)):
                    signed_out = signed_out or _is_signed_out(msg)
                    if type(msg).__name__ == "ResultMessage":
                        text = (msg.result or "").strip() or SORRY
                        ok = not msg.is_error
                        record_claude_usage(msg, DEFAULT_MODEL, name, kind="task", ok=ok)
        except Exception:
            text, ok = SORRY, False
        finally:
            with self._tasks_lock:
                self._tasks.pop(name, None)
        if signed_out:                           # the CLI's own text is never spoken or stored
            text, ok = SIGNED_OUT, False
        try:
            on_done(name, text, ok)
        except Exception as error:
            print("Background task callback failed:", error)

    # -- public API -------------------------------------------------------------
    def ask(self, text, context="", search="ask", *, on_sentence=None, cancel=None):
        """Blocking. Call it from a worker thread, not from the GUI or audio thread.
        search: "ask" (deny, and report wanted_search), "allow" (WebSearch for this turn), "deny" (no search).
        on_sentence(text) and cancel (a threading.Event): a live reply spoken while it is written. Only when the web
        mode is "auto" or "off" and the request is not Hinglish (streams). Stop sets cancel: the query is interrupted.
        After the call, streamed_chars is the length of the reply already spoken (0: none; None: not its start)."""
        if not settings.is_personal():           # a work computer, or not chosen yet: no client, no query, no record
            return settings.off_text("Claude")
        try:
            reply = asyncio.run_coroutine_threadsafe(
                self._timed_ask(text, context, search, on_sentence, cancel), self.loop).result()
        except Exception:
            return SORRY
        self.last_reply = reply
        return reply

    def ask_once(self, text):
        """Blocking. One question to Claude (Haiku) with no tools and no conversation; the saved session is not
        touched. Returns the reply, or SORRY. Call it from a worker thread."""
        if not settings.is_personal():
            return settings.off_text("Claude")
        try:
            return asyncio.run_coroutine_threadsafe(self._once(text), self.loop).result()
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
        """Start a named background task. Return False if the name is in use or the limit is hit, or Claude is off here."""
        if not settings.is_personal():
            return False
        with self._tasks_lock:
            if name in self._tasks or len(self._tasks) >= self.max_tasks:
                return False
            self._tasks[name] = True
        asyncio.run_coroutine_threadsafe(self._run_task(name, prompt, on_done), self.loop)
        return True

    def running_tasks(self):
        with self._tasks_lock:
            return sorted(self._tasks)
