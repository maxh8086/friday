"""
Live registry of Friday's conversations, background tasks and local voice, for the HUD's Sessions tab.

One entry per conversation actor: "Claude conversation", "Local conversation" (Ollama), each background
task by name, "Local ears and voice" (Whisper and Kokoro) and "Research". Usage rows from usage_log feed the
call and token counts (on_usage); the server reports task start and finish and state changes.
Finished tasks stay listed as done or failed until restart; only the last 20 are kept.

Pure: the clock is injected and nothing here touches the network or the disk. Thread-safe.
Items carry no text from any conversation: only names, models, states, times and counts.
"""

import threading
import time

CLAUDE_ID = "claude"
LOCAL_ID = "local"
LOCAL_CONV_ID = "local_conv"
CLAUDE_NAME = "Claude conversation"
LOCAL_NAME = "Local ears and voice"
LOCAL_CONV_NAME = "Local conversation"
LOCAL_MODEL = "Whisper + Kokoro"
RESEARCH_ID = "research"
RESEARCH_NAME = "Research"
STATES = ("idle", "working", "done", "failed")
KEEP_FINISHED = 20       # finished tasks kept in the list
MIN_INTERVAL = 0.25      # at most 4 updates a second


def task_id(name):
    return "task:" + str(name)


def entry_for_usage(row):
    """The entry id a usage row counts under, or None when it belongs to none."""
    if not isinstance(row, dict):
        return None
    provider = row.get("provider")
    kind = row.get("kind")
    if kind == "wake" or provider in ("whisper", "kokoro"):
        return LOCAL_ID
    if provider == "claude":
        if kind == "task":
            return task_id(row.get("session") or "task")
        return CLAUDE_ID
    if provider == "ollama" and kind == "research":
        return RESEARCH_ID
    if provider == "ollama" and kind == "chat":
        return LOCAL_CONV_ID
    return None


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


class Registry:
    def __init__(self, clock=None, keep_finished=KEEP_FINISHED, min_interval=MIN_INTERVAL):
        self.clock = clock or time.time
        self.keep_finished = keep_finished
        self.min_interval = min_interval
        self._lock = threading.Lock()
        self._entries = {}          # id -> dict; insertion order is the listing order
        self._version = 0           # bumped on every change
        self._sent_version = -1
        self._sent_at = None
        now = self.clock()
        self._add(CLAUDE_ID, CLAUDE_NAME, "conversation", "claude", "", now)
        self._add(LOCAL_ID, LOCAL_NAME, "local", "local", LOCAL_MODEL, now)
        self._add(LOCAL_CONV_ID, LOCAL_CONV_NAME, "conversation", "ollama", "", now)
        self._add(RESEARCH_ID, RESEARCH_NAME, "research", "ollama", "", now)

    # ----- internal (call with the lock held) -----

    def _add(self, entry_id, name, kind, provider, model, now):
        self._entries[entry_id] = {
            "id": entry_id, "name": name, "kind": kind, "provider": provider, "model": model,
            "state": "idle", "started": now, "last_active": now, "ended": None,
            "calls": 0, "tokens_in": 0, "tokens_out": 0, "audio_seconds": 0.0,
        }

    def _changed(self):
        self._version += 1

    def _prune_finished(self):
        finished = [key for key, entry in self._entries.items()
                    if entry["kind"] == "task" and entry["state"] in ("done", "failed")]
        for key in finished[:max(0, len(finished) - self.keep_finished)]:
            del self._entries[key]

    def _snapshot_locked(self):
        return [dict(entry) for entry in self._entries.values()]

    # ----- changes -----

    def set_state(self, entry_id, state):
        if state not in STATES:
            return
        with self._lock:
            entry = self._entries.get(entry_id)
            if entry is None or entry["state"] == state:
                return
            now = self.clock()
            entry["state"] = state
            entry["last_active"] = now
            entry["ended"] = now if state in ("done", "failed") else None
            self._changed()

    def start_task(self, name, model=""):
        """Register a background task. False when a task with that name is still running."""
        key = task_id(name)
        with self._lock:
            if key in self._entries and self._entries[key]["state"] == "working":
                return False
            self._entries.pop(key, None)           # a finished task with the same name is replaced
            now = self.clock()
            self._add(key, str(name), "task", "claude", str(model or ""), now)
            self._entries[key]["state"] = "working"
            self._prune_finished()
            self._changed()
            return True

    def finish_task(self, name, ok):
        key = task_id(name)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return
            now = self.clock()
            entry["state"] = "done" if ok else "failed"
            entry["ended"] = now
            entry["last_active"] = now
            self._prune_finished()
            self._changed()

    def set_model(self, entry_id, model):
        """Show the model an entry is set to, before its first call (e.g. the Local conversation's model)."""
        with self._lock:
            entry = self._entries.get(entry_id)
            if entry is None or entry["model"] == str(model or ""):
                return
            entry["model"] = str(model or "")
            self._changed()

    def start_research(self, model=""):
        """The Research entry starts working; its counts and model restart for this run."""
        with self._lock:
            entry = self._entries[RESEARCH_ID]
            now = self.clock()
            entry.update(state="working", started=now, last_active=now, ended=None,
                         model=str(model or ""), calls=0, tokens_in=0, tokens_out=0, audio_seconds=0.0)
            self._changed()

    def finish_research(self, ok):
        with self._lock:
            entry = self._entries[RESEARCH_ID]
            now = self.clock()
            entry.update(state="done" if ok else "failed", ended=now, last_active=now)
            self._changed()

    def discard_task(self, name):
        """Forget a task that was refused before it started."""
        with self._lock:
            if self._entries.pop(task_id(name), None) is not None:
                self._changed()

    def on_usage(self, row):
        """Count one usage row under its entry. Never raises: a listener must not break the call."""
        try:
            key = entry_for_usage(row)
            if key is None:
                return
            with self._lock:
                entry = self._entries.get(key)
                if entry is None and key.startswith("task:"):
                    self._add(key, str(row.get("session") or "task"), "task", "claude",
                              str(row.get("model") or ""), self.clock())
                    entry = self._entries[key]
                if entry is None:
                    return
                now = self.clock()
                entry["calls"] += 1
                entry["tokens_in"] += int(_number(row.get("tokens_in")))
                entry["tokens_out"] += int(_number(row.get("tokens_out")))
                entry["audio_seconds"] = round(entry["audio_seconds"]
                                               + float(_number(row.get("audio_seconds"))), 3)
                entry["last_active"] = now
                model = str(row.get("model") or "")
                # Only chat calls name the conversation's model. Speech (TTS) and summaries are
                # counted but never overwrite it; the local entry keeps its fixed label.
                if model and row.get("kind") == "chat" and key in (CLAUDE_ID, LOCAL_CONV_ID):
                    entry["model"] = model
                elif model and key.startswith("task:"):
                    entry["model"] = model
                elif model and key == RESEARCH_ID:
                    entry["model"] = model
                self._changed()
        except Exception:
            pass

    # ----- reading -----

    def items(self):
        with self._lock:
            return self._snapshot_locked()

    def take_update(self):
        """The items when something changed and at least min_interval has passed since the last
        update; otherwise None. Call it often (every 0.1 s); it keeps the rate at most 4 a second."""
        with self._lock:
            if self._version == self._sent_version:
                return None
            now = self.clock()
            if self._sent_at is not None and now - self._sent_at < self.min_interval:
                return None
            self._sent_version = self._version
            self._sent_at = now
            return self._snapshot_locked()
