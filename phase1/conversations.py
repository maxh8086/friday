"""
One shared conversation history for Friday, used by the Claude and Local engines.

One JSON file per conversation in data\\conversations\\<id>.json. The file "current" holds the id of the
conversation in use. Writes go to a temporary file that is then renamed, so a crash cannot leave a half
file. Store-level lock: every public function takes _LOCK.

- A conversation unused for 3 days is archived. An archived one is deleted 7 days after it was archived.
  sweep() does this; the current conversation is never touched, and a file that cannot be read, or a
  conversation with a missing date, is never deleted.
- Opening an archived conversation makes it active again.
- The title is the first request, cut to 60 characters.

Names: list_conversations and open_conversation, because "list" and "open" would shadow the builtins.
"""

import json
from contextlib import contextmanager
import os
import re
import threading
import time
import uuid
from pathlib import Path

import google_titles

HERE = Path(__file__).parent
DIR = HERE / "data" / "conversations"    # tests point this at a temporary folder
TITLE_CHARS = 60
ARCHIVE_AFTER = 3 * 24 * 3600            # seconds unused before archiving
DELETE_AFTER = 7 * 24 * 3600             # seconds archived before deleting
MARKER = "imported"                      # written once the first-start import is done
SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_LOCK = threading.RLock()


def _now(now):
    return time.time() if now is None else float(now)


def _is_time(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _path(conv_id):
    """The file for a conversation id, or None when the id is not safe to use in a file name."""
    if not isinstance(conv_id, str) or not SAFE_ID.match(conv_id):
        return None
    return DIR / f"{conv_id}.json"


def _write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def _load(path):
    """The conversation in a file, or None when the file cannot be read or is not a conversation."""
    if path is None:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("id"), str) or not data["id"]:
        return None
    if not isinstance(data.get("turns"), list):
        data["turns"] = []
    return data


def _save(conv):
    _write_text(_path(conv["id"]), json.dumps(conv, ensure_ascii=False, indent=1))


def _current_id():
    try:
        text = (DIR / "current").read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text if SAFE_ID.match(text) else None


def _set_current(conv_id):
    if conv_id is None:
        try:
            (DIR / "current").unlink()
        except FileNotFoundError:
            pass
        return
    _write_text(DIR / "current", conv_id)


def _title(text):
    return " ".join(str(text).split())[:TITLE_CHARS].rstrip()


def _summary(conv):
    return {"id": conv["id"], "title": conv.get("title", ""), "created": conv.get("created"),
            "last_used": conv.get("last_used"), "archived_at": conv.get("archived_at")}


def _all_files():
    return sorted(DIR.glob("*.json")) if DIR.exists() else []


def create(now=None):
    """Start a new conversation and make it the current one. An empty current conversation (no turns and no
    Claude session) is reused instead, so closing a fresh one does not leave another untitled file."""
    with _LOCK:
        present = _load(_path(_current_id()))
        if (present is not None and not present.get("turns") and not present.get("claude_session")
                and present.get("archived_at") is None):
            _set_current(present["id"])
            return present
        t = _now(now)
        conv = {"id": uuid.uuid4().hex, "title": "", "created": t, "last_used": t, "archived_at": None,
                "claude_session": None, "claude_seen": 0, "turns": []}
        _save(conv)
        _set_current(conv["id"])
        return conv


def current(now=None):
    """The current conversation. A new one is started when there is none, or its file is unreadable."""
    with _LOCK:
        conv = _load(_path(_current_id()))
        if conv is None:
            conv = create(now)
        return conv


def set_claude(conv_id, claude_session, claude_seen, now=None):
    """Record the Claude session of a conversation and how many of its turns that session has seen.
    claude_session None clears it. Returns False when the conversation does not exist."""
    with _LOCK:
        conv = _load(_path(conv_id))
        if conv is None:
            return False
        conv["claude_session"] = str(claude_session) if claude_session else None
        conv["claude_seen"] = max(0, int(claude_seen or 0))
        _save(conv)
        return True


_UNRECORDED = [0]    # > 0 while an internal request runs (see unrecorded)


@contextmanager
def unrecorded():
    """While this is open, the engines' own turns are not written: an internal request (the note for a dropped reply,
    the request to continue a cut one) is not stored. The server stores what the user said and what Friday said."""
    with _LOCK:
        _UNRECORDED[0] += 1
    try:
        yield
    finally:
        with _LOCK:
            _UNRECORDED[0] -= 1


def append(turn, now=None, conv_id=None):
    """Add one turn: {'role', 'text', 'engine', 'model'}. To the conversation conv_id when it exists,
    otherwise to the current one. Returns the conversation. Not written while unrecorded() is open."""
    with _LOCK:
        t = _now(now)
        conv = _load(_path(conv_id)) if conv_id else None
        if conv is None:
            conv = current(now)
        if _UNRECORDED[0]:
            return conv
        entry = {"role": str(turn.get("role", "")), "text": str(turn.get("text", "")),
                 "engine": str(turn.get("engine", "")), "model": str(turn.get("model", "")), "ts": t}
        if turn.get("searched"):                 # the reply used a web search: the label shown in the Transcript
            entry["searched"] = True
        if turn.get("private"):                  # a private item: never sent to an engine, hidden while locked
            entry["private"] = True
        if turn.get("browsed"):                  # the reply used a fact learned from Chrome searches: private
            entry["browsed"] = True
        if turn.get("action"):                   # an action line (a mail change): private, and never sent to the model
            entry["action"] = True
        if turn.get("local_only") or google_titles.mentions(entry["text"]):
            entry["local_only"] = True           # names a title made on Google: kept from Claude and ChatGPT (see brain.catch_up)
        if entry["role"] == "assistant" and conv["turns"] and conv["turns"][-1].get("role") == "user":
            _pair_local(conv["turns"][-1], entry)   # a question and its reply are one exchange: both or neither
        sources = [url for url in (turn.get("sources") or []) if isinstance(url, str)]
        if sources:                              # the pages read, listed under the reply in the Transcript
            entry["sources"] = sources
        conv["turns"].append(entry)
        if not conv.get("title") and entry["role"] == "user" and entry["text"].strip() and not entry.get("private"):
            conv["title"] = _title(entry["text"])
        conv["last_used"] = t
        _save(conv)
        return conv


def _pair_local(question, reply):
    """A question and its reply are marked together: when either is local_only, both are."""
    if reply.get("local_only") or question.get("local_only"):
        question["local_only"] = reply["local_only"] = True


def mark():
    """The current conversation's id and turn count, taken at the start of a request: reply_since finds the reply the
    request adds."""
    conv = current()
    return conv["id"], len(conv["turns"])


def reply_since(mark_):
    """(conversation id, turn index) of the last assistant turn added after the mark, or None."""
    if not mark_:
        return None
    conv_id, count = mark_
    with _LOCK:
        conv = _load(_path(conv_id))
        if conv is None:
            return None
        for index in range(len(conv["turns"]) - 1, count - 1, -1):
            if conv["turns"][index].get("role") == "assistant":
                return conv_id, index
    return None


def trim_reply(ref, text):
    """The stored reply at ref (see reply_since) becomes text: what was spoken of a reply a pause dropped. Empty text
    removes the turn. Its other keys (engine, model, private) stay. Works on any conversation, not only the current one."""
    if not ref:
        return
    conv_id, index = ref
    with _LOCK:
        conv = _load(_path(conv_id))
        if conv is None or not 0 <= index < len(conv["turns"]):
            return
        if (text or "").strip():
            conv["turns"][index]["text"] = text
        else:
            del conv["turns"][index]
        _save(conv)


def visible(turns, unlocked):
    """The turns to show: private ones only while the gate is open (unlocked is True)."""
    return [turn for turn in (turns or []) if unlocked or not (isinstance(turn, dict) and turn.get("private"))]


def list_conversations(archived=False):
    """Summaries (id, title, created, last_used, archived_at), most recently used first.
    archived=False lists active ones, archived=True lists archived ones."""
    with _LOCK:
        rows = []
        for path in _all_files():
            conv = _load(path)
            if conv is None or (conv.get("archived_at") is not None) != bool(archived):
                continue
            rows.append(_summary(conv))
        rows.sort(key=lambda row: row["last_used"] if _is_time(row["last_used"]) else 0, reverse=True)
        return rows


def timed_turns():
    """Every turn of every stored conversation (active and archived) whose time (ts) is a number, oldest first.
    A file that cannot be read is skipped."""
    with _LOCK:
        rows = []
        for path in _all_files():
            conv = _load(path)
            if conv is None:
                continue
            for turn in conv.get("turns") or []:
                if isinstance(turn, dict) and _is_time(turn.get("ts")):
                    rows.append(dict(turn, ts=float(turn["ts"])))
        rows.sort(key=lambda row: row["ts"])
        return rows


def find(words):
    """Conversations (active or archived) whose title contains every word given, most recent first."""
    needles = str(words or "").lower().split()
    if not needles:
        return []
    with _LOCK:
        rows = []
        for path in _all_files():
            conv = _load(path)
            if conv is None:
                continue
            title = str(conv.get("title", "")).lower()
            if all(needle in title for needle in needles):
                rows.append(_summary(conv))
        rows.sort(key=lambda row: row["last_used"] if _is_time(row["last_used"]) else 0, reverse=True)
        return rows


def open_conversation(conv_id, now=None):
    """Make a conversation current and active again (archived_at cleared, last_used now).
    Returns the full conversation, or None when it does not exist."""
    with _LOCK:
        conv = _load(_path(conv_id))
        if conv is None:
            return None
        conv["archived_at"] = None
        conv["last_used"] = _now(now)
        _save(conv)
        _set_current(conv["id"])
        return conv


def archive(conv_id, now=None):
    """Archive a conversation. Archiving the current one clears the current pointer, so the next
    request starts a new conversation. Returns False when the conversation does not exist."""
    with _LOCK:
        conv = _load(_path(conv_id))
        if conv is None:
            return False
        if conv.get("archived_at") is None:
            conv["archived_at"] = _now(now)
            _save(conv)
        if _current_id() == conv["id"]:
            _set_current(None)
        return True


def sweep(now=None, delete_claude=None):
    """Archive idle conversations and delete old archived ones. Never touches the current conversation.
    delete_claude(session_id), if given, deletes a Claude transcript before its file is removed; if it
    raises, the file stays and the next sweep tries again. A transcript that another conversation file
    still records is not deleted (its file is). Returns counts of archived, deleted, kept."""
    counts = {"archived": 0, "deleted": 0, "kept": 0}
    with _LOCK:
        t = _now(now)
        current_id = _current_id()
        owners = {}                                  # Claude session id -> conversation ids that record it
        for path in _all_files():
            other = _load(path)
            if other is not None and other.get("claude_session"):
                owners.setdefault(other["claude_session"], []).append(other["id"])
        for path in _all_files():
            conv = _load(path)
            if conv is None or conv["id"] != path.stem or conv["id"] == current_id:
                continue
            archived_at = conv.get("archived_at")
            if archived_at is None:
                last_used = conv.get("last_used")
                if _is_time(last_used) and t - last_used > ARCHIVE_AFTER:
                    conv["archived_at"] = t
                    _save(conv)
                    counts["archived"] += 1
                continue
            if not _is_time(archived_at) or t - archived_at <= DELETE_AFTER:
                continue
            session = conv.get("claude_session")
            shared = bool(session) and any(other_id != conv["id"] for other_id in owners.get(session, []))
            if session and delete_claude is not None and not shared:
                try:
                    delete_claude(session)
                except Exception:
                    counts["kept"] += 1
                    continue
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                counts["kept"] += 1
                continue
            counts["deleted"] += 1
    return counts


def _turns_from(items, engine):
    """Turns from (role, text) pairs. Anything else is skipped."""
    turns = []
    for item in items:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        text = item.get("text", item.get("content"))
        if role in ("user", "assistant") and isinstance(text, str):
            turns.append({"role": role, "text": text, "engine": engine, "model": ""})
            if google_titles.mentions(text):
                turns[-1]["local_only"] = True
    for question, reply in zip(turns, turns[1:]):      # a question and its reply are one exchange
        if question["role"] == "user" and reply["role"] == "assistant":
            _pair_local(question, reply)
    return turns


def _new_from(turns, t, claude_session=None):
    conv = {"id": uuid.uuid4().hex, "title": "", "created": t, "last_used": t, "archived_at": None,
            "claude_session": claude_session, "claude_seen": len(turns), "turns": []}
    for turn in turns:
        turn = dict(turn, ts=None)               # imported turns have no known time: shown with none
        conv["turns"].append(turn)
        if not conv["title"] and turn["role"] == "user" and turn["text"].strip():
            conv["title"] = _title(turn["text"])
    return conv


def import_first_start(claude_session, claude_turns, local_history_file, now=None):
    """Import the current Claude conversation and the Local history, once.

    claude_session: the saved Claude session id, or None. claude_turns: its turns as {'role', 'text'}
    dicts, or None when the transcript could not be read. local_history_file: the old local_history.json
    (a list of {'role', 'content'}), which may be missing.
    The Claude conversation becomes current. Returns True when the import ran. If anything cannot be
    read, nothing is written, the old files stay and no marker is written, so the next start retries."""
    with _LOCK:
        t = _now(now)
        if (DIR / MARKER).exists():
            return False
        if claude_session and claude_turns is None:
            return False
        try:
            local_items = json.loads(Path(local_history_file).read_text(encoding="utf-8"))
        except FileNotFoundError:
            local_items = []
        except (OSError, ValueError):
            return False
        if not isinstance(local_items, list):
            return False
        new = []
        claude_conv = None
        if claude_session:
            # An empty transcript still keeps the session, so the Claude conversation resumes.
            claude_turns = _turns_from(claude_turns or [], "claude")
            claude_conv = _new_from(claude_turns, t, claude_session=str(claude_session))
            new.append(claude_conv)
        local_turns = _turns_from(local_items, "local")
        local_conv = None
        if local_turns:
            local_conv = _new_from(local_turns, t)
            new.append(local_conv)
        for conv in new:
            _save(conv)
        if claude_conv is not None:
            _set_current(claude_conv["id"])
        elif local_conv is not None:                 # Local-only history: it stays the conversation in use
            _set_current(local_conv["id"])
        _write_text(DIR / MARKER, "1")
        return True


LIST_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:list|show)\s+(?:my\s+|all\s+|the\s+)?conversations(?:\s+please)?[\s.!?]*$",
    re.IGNORECASE)
RESUME_LAST_PATTERN = re.compile(
    r"^\s*(?:please\s+)?resume\s+(?:the\s+)?last\s+(?:conversation|chat)(?:\s+please)?[\s.!?]*$", re.IGNORECASE)
RESUME_PATTERN = re.compile(
    r"^\s*(?:please\s+)?resume\s+(?:the\s+)?(?:conversation\s+)?(?:called\s+|named\s+|about\s+)?(.+?)(?:\s+please)?[\s.!?]*$",
    re.IGNORECASE)
ARCHIVE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?archive\s+(?:this|the\s+current)\s+(?:conversation|chat)(?:\s+please)?[\s.!?]*$", re.IGNORECASE)
NUMBER_WORDS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "one": 1, "two": 2, "three": 3,
                "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9}
CHOICE_FILLER = ("number", "option", "the", "no")


def parse_command(text):
    """The conversation command in a whole request, or None. Returns (kind, words) with kind one of
    'list', 'resume_last', 'resume' (words: what to match in the titles) or 'archive'. The request must be
    the whole utterance: 'list conversations' yes, 'tell me how to list conversations' no."""
    text = str(text or "")
    if LIST_PATTERN.match(text):
        return ("list", "")
    if RESUME_LAST_PATTERN.match(text):
        return ("resume_last", "")
    if ARCHIVE_PATTERN.match(text):
        return ("archive", "")
    match = RESUME_PATTERN.match(text)
    if match:
        words = match.group(1).strip(" .!?")
        if words:
            return ("resume", words)
    return None


def parse_choice(text):
    """The 0-based index for a short reply that picks a numbered item: 'two', 'number 2', 'second' or '2'.
    None for anything else, so a longer request is never taken as a pick."""
    words = re.sub(r"[^\w\s]", " ", str(text or "").lower()).split()
    words = [word for word in words if word not in CHOICE_FILLER]
    if len(words) != 1:
        return None
    word = words[0]
    if word.isdigit() and int(word) > 0:
        return int(word) - 1
    if word in NUMBER_WORDS:
        return NUMBER_WORDS[word] - 1
    return None


def exchange(user_text, reply, engine, model="", now=None, asked_at=None):
    """Store one question and its reply in the current conversation: instant, research and task replies.
    The question takes asked_at (when it came in) and the reply takes now, so the stored times match the live lines.
    The Claude and Local engines store their own turns, so they do not use this."""
    with _LOCK:
        append({"role": "user", "text": user_text, "engine": engine, "model": model},
               now=asked_at if asked_at is not None else now)
        return append({"role": "assistant", "text": reply, "engine": engine, "model": model}, now=now)
