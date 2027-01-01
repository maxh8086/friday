"""Friday's company news memory: the announcements already seen (so each is told once, also after a restart), the
items waiting for a summary, the summary days already done and the feeds that failed. Standard library only.

- The file is data\\news.bin, encrypted with Windows DPAPI for the current user (google_auth.protect).
- A damaged or unreadable file raises StoreError and is never overwritten.
- Writes go to a temporary file first, then replace the real one.
- Items and seen keys are kept for ten days (prune).
"""

import json
import os
from datetime import datetime, timedelta, timezone

import google_auth

FILE = google_auth.DATA / "news.bin"   # read at call time; tests point it at a temporary folder
KEEP = timedelta(days=10)
IST = timezone(timedelta(hours=5, minutes=30))


class StoreError(Exception):
    """Its message is safe to show: the file could not be read or written. The file is left as it was."""


def _empty():
    return {"seen": {}, "items": [], "done": {"evening": "", "morning": "", "weekly": ""}, "failed": {},
            "told_failed": ""}


def _bad():
    return StoreError("Friday couldn't read its news file, so it was left as it is.")


def _aware(moment):
    return moment.replace(tzinfo=IST) if moment.tzinfo is None else moment


def _parsed(text):
    """An ISO time as an aware datetime; None when it is not one."""
    try:
        return _aware(datetime.fromisoformat(text))
    except (TypeError, ValueError):
        return None


def _check(data):
    """Raises StoreError unless the data has the shape the store writes."""
    if not isinstance(data["seen"], dict) or not all(isinstance(v, str) for v in data["seen"].values()):
        raise _bad()
    if not isinstance(data["items"], list) or not all(isinstance(item, dict) for item in data["items"]):
        raise _bad()
    if not isinstance(data["done"], dict) or not all(isinstance(v, str) for v in data["done"].values()):
        raise _bad()
    if not isinstance(data["failed"], dict) or not all(isinstance(v, str) for v in data["failed"].values()):
        raise _bad()
    if not isinstance(data["told_failed"], str):
        raise _bad()


def load():
    """The stored news state, or an empty one when there is no file yet. An unreadable file raises StoreError."""
    if not FILE.exists():
        return _empty()
    try:
        data = json.loads(google_auth.unprotect(FILE.read_bytes()).decode("utf-8"))
    except (OSError, ValueError, google_auth.GoogleError) as error:
        raise _bad() from error
    if not isinstance(data, dict):
        raise _bad()
    state = _empty()
    state.update({key: data[key] for key in state if key in data})
    state["done"] = {**_empty()["done"], **state["done"]} if isinstance(state["done"], dict) else state["done"]
    _check(state)
    return state


def save(state):
    """Encrypts and writes the whole news state: a temporary file first, then replaces the real one."""
    try:
        payload = google_auth.protect(json.dumps(state).encode("utf-8"))
        FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = FILE.with_name(FILE.name + ".tmp")
        temporary.write_bytes(payload)
        os.replace(temporary, FILE)
    except (OSError, google_auth.GoogleError) as error:
        raise StoreError("Friday couldn't save its news file.") from error


def add(state, key, entry, moment):
    """Remembers an announcement and keeps its entry for a summary. False when the key was already seen (nothing is
    added). Saving is the caller's job."""
    if key in state["seen"]:
        return False
    state["seen"][key] = _aware(moment).isoformat()
    state["items"].append(dict(entry))
    return True


def prune(state, moment):
    """Drops seen keys and items older than ten days. An item with no filing time is kept; one with a time that does
    not parse is dropped."""
    limit = _aware(moment) - KEEP
    state["seen"] = {key: text for key, text in state["seen"].items()
                     if (_parsed(text) or limit - timedelta(seconds=1)) >= limit}
    kept = []
    for item in state["items"]:
        at = item.get("at", "")
        if not at:
            kept.append(item)
        elif (_parsed(at) or limit - timedelta(seconds=1)) >= limit:
            kept.append(item)
    state["items"] = kept
