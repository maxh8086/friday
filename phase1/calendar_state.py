"""
The state of copying reminders to the Friday calendar: data\\reminders_sync.json, written by calendar_sync.py and by
reminders.py (when an announced or cancelled reminder must be remembered for the calendar).

{"calendar_id": str (the Friday calendar's id, "" when none), "delete": [event ids to delete],
 "done": {event id: due time of an announced reminder}, "foreign": [reminder titles made on Google]}

It lives in its own module so reminders.py and calendar_sync.py can both use it without importing each other.
A file that cannot be read starts empty. Every change goes through update(), under one lock.
"""

import json
import os
import threading
from pathlib import Path

HERE = Path(__file__).parent
STATE = HERE / "data" / "reminders_sync.json"    # read at call time; the tests point it at a temporary folder
_lock = threading.RLock()


def _empty():
    return {"calendar_id": "", "delete": [], "done": {}, "foreign": []}


def load():
    """The saved state, checked; a damaged or missing file gives an empty state."""
    with _lock:
        try:
            data = json.loads(STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _empty()
        if not isinstance(data, dict):
            return _empty()
        calendar_id = data.get("calendar_id")
        delete = data.get("delete")
        done = data.get("done")
        foreign = data.get("foreign")
        return {
            "calendar_id": calendar_id if isinstance(calendar_id, str) else "",
            "delete": [str(i) for i in delete] if isinstance(delete, list) else [],
            "done": {str(k): int(v) for k, v in done.items() if isinstance(v, (int, float))}
            if isinstance(done, dict) else {},
            "foreign": [str(t) for t in foreign if isinstance(t, str)] if isinstance(foreign, list) else [],
        }


def save(state):
    with _lock:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        temporary = STATE.with_name(STATE.name + ".tmp")
        temporary.write_text(json.dumps(state, indent=1), encoding="utf-8")
        os.replace(temporary, STATE)


def update(change):
    """Loads the state, calls change(state) to edit it in place, and saves it. Returns the saved state."""
    with _lock:
        state = load()
        change(state)
        save(state)
        return state


def add_foreign(titles):
    """Records reminder titles that came from Google, so the conversation keeps them out of what Claude and ChatGPT read.
    Kept through calendar changes. The empty-summary fallback is not recorded."""
    words = [str(t) for t in titles if isinstance(t, str) and t.strip() and t.strip().casefold() != "reminder"]
    if words:
        update(lambda state: state["foreign"].extend(t for t in words if t not in state["foreign"]))


def in_use(items=()):
    """True when a calendar is known, or any of the given items was copied to it."""
    return bool(load()["calendar_id"]) or any(item.get("synced") for item in items)
