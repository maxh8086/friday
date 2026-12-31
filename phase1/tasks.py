"""
Friday's to-do list on the Friday calendar: each open line of data\\vault\\directives.md becomes an all-day event on its
day, so the phone and the other PCs see it, add to it and finish from it.

data\\vault\\directives.md stays the working list (it works offline and can be edited by hand). This file keeps the link
between a line and its event; calendar_sync.py does the pushes and pulls.

data\\tasks_sync.json:
{"items": [{"id": str (the event id), "text": str (the line's words), "date": "YYYY-MM-DD", "synced": bool}],
 "foreign": [str (the words of a task that was added on Google, not here)]}

A file that cannot be read starts empty. A missing or unreadable list file changes nothing. Every change to the list or
to this file is made under memory.directives_lock, so a voice command, a HUD box and the calendar sync cannot interleave.
"""

import json
import os
import threading
import uuid
from datetime import date
from pathlib import Path

import medicines
import memory

HERE = Path(__file__).parent
STATE = HERE / "data" / "tasks_sync.json"    # read at call time; the tests point it at a temporary folder
_lock = threading.RLock()


def _empty():
    return {"items": [], "foreign": []}


def _valid_date(value):
    try:
        date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


def load():
    """The saved state, checked; a damaged or missing file gives an empty state."""
    with _lock:
        try:
            data = json.loads(STATE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _empty()
        if not isinstance(data, dict):
            return _empty()
        items, foreign = data.get("items"), data.get("foreign")
        return {
            "items": [{"id": it["id"], "text": it["text"], "date": it["date"], "synced": it.get("synced") is True}
                      for it in items if isinstance(it, dict) and isinstance(it.get("id"), str)
                      and isinstance(it.get("text"), str) and _valid_date(it.get("date"))]
            if isinstance(items, list) else [],
            "foreign": [str(text) for text in foreign if isinstance(text, str)] if isinstance(foreign, list) else [],
        }


def save(state):
    with _lock:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        temporary = STATE.with_name(STATE.name + ".tmp")
        temporary.write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, STATE)


# ---------------------------------------------------------------------------
# The open lines
# ---------------------------------------------------------------------------
def _open_lines():
    """The words of each open line that can be a task, in file order. None when the list cannot be read."""
    try:
        text = memory.DIRECTIVES.read_text(encoding="utf-8")
    except OSError:
        return None
    words = []
    for line in text.splitlines():
        m = memory.CHECK_LINE.match(line)
        if not m or m.group(2).lower() == "x":
            continue
        t = m.group(3).strip()
        if t and t not in memory.STARTER_TASKS + memory.OLD_STARTER_TASKS and not medicines.names_medicine(t):
            words.append(t)
    return words


def _match(items, words, today):
    """Pairs each open line with an item of the same words (one item per line). Returns (new items, event ids gone)."""
    pool = list(items)
    kept = []
    for word in words:
        index = next((i for i, item in enumerate(pool) if item["text"] == word), None)
        if index is None:
            kept.append({"id": uuid.uuid4().hex, "text": word, "date": today.isoformat(), "synced": False})
        else:
            kept.append(pool.pop(index))
    gone = [item["id"] for item in pool if item["synced"]]
    return kept, gone


def reconcile(today):
    """Makes the items match the open lines. Returns the ids of synced events that must now be deleted."""
    with memory.directives_lock, _lock:
        words = _open_lines()
        if words is None:                 # the list is missing or unreadable: nothing changes
            return []
        state = load()
        state["items"], gone = _match(state["items"], words, today)
        save(state)
        return gone


def set_date(text, day):
    """Dates a line added just now. The newest unsynced item with its words takes the day; a new one is made if none."""
    with memory.directives_lock, _lock:
        state = load()
        waiting = [item for item in state["items"] if item["text"] == text and not item["synced"]]
        if waiting:
            waiting[-1]["date"] = day.isoformat()
        else:
            state["items"].append({"id": uuid.uuid4().hex, "text": text, "date": day.isoformat(), "synced": False})
        save(state)


def foreign_texts():
    """The words of the tasks that came from Google. Those lines stay out of the model's context."""
    with _lock:
        return set(load()["foreign"])


def pending():
    """Copies of the items not yet on the calendar, for the push."""
    with _lock:
        return [dict(item) for item in load()["items"] if not item["synced"]]


def mark_synced(event_id):
    """Marks an item's event as on the calendar. False when the item has gone meanwhile (the line was ticked)."""
    with memory.directives_lock, _lock:
        state = load()
        present = False
        for item in state["items"]:
            if item["id"] == event_id:
                item["synced"] = present = True
        if present:
            save(state)
        return present


def clear_synced():
    """Every item is unsynced again: used when the calendar is forgotten or changed, so the lines go to the new one."""
    with memory.directives_lock, _lock:
        state = load()
        for item in state["items"]:
            item["synced"] = False
        save(state)


def apply_google(events, low, high, queued=()):
    """Applies what the calendar holds. events: {event id: (day, title)} for the all-day events read from Google;
    low and high: the dates the read covered; queued: event ids already due for deletion here.
    The whole change is made under the list lock, after every page of the read arrived."""
    with memory.directives_lock, _lock:
        words = _checklist()
        if words is None:                 # the list is missing or unreadable: nothing changes
            return
        state = load()
        items, foreign = state["items"], state["foreign"]
        for item in items:                # a known event: a new title rewrites the line, a new day moves the item
            day = events.get(item["id"])
            if day is None:
                continue
            item["date"] = day[0].isoformat()
            if item["text"] != day[1]:
                index = _open_index(words, item["text"])
                if index is not None:
                    memory.rename_directive(index, day[1])
                    words[index] = (False, day[1])
                item["text"] = day[1]
        known = {item["id"] for item in items}
        for event_id, (day, title) in events.items():
            if event_id in known or event_id in queued:
                continue                  # known here, or deleted here and not yet sent
            waiting = next((item for item in items if not item["synced"] and item["text"] == title), None)
            if waiting is not None:       # a line typed here with the same words: it adopts the event
                waiting.update(id=event_id, date=day.isoformat(), synced=True)
            else:
                memory._append(memory.DIRECTIVES, f"- [ ] {title}")   # the event's words, as Google has them
                words.append((False, title))
                items.append({"id": event_id, "text": title, "date": day.isoformat(), "synced": True})
                if title not in foreign:
                    foreign.append(title)
        for item in list(items):
            if item["synced"] and item["id"] not in events and low <= date.fromisoformat(item["date"]) <= high:
                index = _open_index(words, item["text"])   # its event was deleted on the phone: the line is ticked
                if index is not None:
                    memory._set_done(memory.DIRECTIVES, index, True)
                    words[index] = (True, words[index][1])
                items.remove(item)
        save(state)


def _checklist():
    """(done, text) for each checklist line, in file order (the index memory's tick functions use). None if unreadable."""
    try:
        text = memory.DIRECTIVES.read_text(encoding="utf-8")
    except OSError:
        return None
    return [(m.group(2).lower() == "x", m.group(3).strip())
            for m in (memory.CHECK_LINE.match(line) for line in text.splitlines()) if m]


def _open_index(words, text):
    """The checklist index of the first open line with these words, or None."""
    return next((i for i, (done, line) in enumerate(words) if not done and line == text), None)
