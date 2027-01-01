"""
Copies reminders (not timers) to a secondary calendar named "Friday" in the user's Google Calendar, so every PC signed
in to the same account says them, and the phone's calendar app can notify too. The to-do list (tasks.py) is copied
the same way: each open line is an all-day event on its day, and the all-day events are read back into the list.

data\\reminders.json stays the working list: reminders still ring offline, and changes made offline are sent later.
sync() is called by server.py every minute and after a reminder request. It never raises: it returns "off" (not
signed in, or the sign-in cannot write the calendar; nothing is called), "ok", or "error" (only the status is logged).
Only google_auth.calendar_write() writes, and only to this calendar. Private details (a mail's sender and subject) go
into the event description and are never logged.
"""

import base64
import logging
import re
import threading
import time
import urllib.parse
from datetime import date, datetime, timedelta

import calendar_state
import google_auth
import medicines
import reminders
import tasks

MARKER = "friday-reminders-v1"
PAST_SECONDS = 12 * 3600          # events from this far back are read (so announced ones are not re-added)
AHEAD_SECONDS = 60 * 86400        # events up to this far ahead are read
TASK_PAST_SECONDS = 365 * 86400   # all-day task events within this far either side of now are read
CALENDAR_NAME = "Friday"
CALENDAR_DESCRIPTION = "Reminders from Friday. " + MARKER
EVENT_MINUTES = 5
TITLE_CHARS = 200
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
DONE_KEEP_SECONDS = 86400         # "done" entries are dropped a day after the window that could show them

log = logging.getLogger("friday")
_sync_lock = threading.Lock()     # one sync at a time


def sync(now=None):
    """'off', 'ok' or 'error'. Never raises."""
    with _sync_lock:
        try:
            return _sync(time.time() if now is None else now)
        except google_auth.GoogleError as error:
            log.warning("Calendar sync stopped (Google status %s).", error.status)
            return "error"
        except Exception as error:   # the sync is never allowed to stop the server
            log.warning("Calendar sync stopped: %s.", type(error).__name__)
            return "error"


def _sync(now):
    if google_auth.status() != "connected" or not google_auth.can_write_calendar():
        return "off"
    cal = _ensure_calendar()
    today = date.fromtimestamp(now)
    try:
        _queue_task_deletes(today)       # a line ticked or removed since the last sync: its event goes
        _send_deletes(cal)
        _push(cal)                       # the reminders go first: a failure in the task step below cannot stop them
        _send_deletes(cal)               # a cancel made while its insert was in flight is deleted here
        _pull(cal, now)
        _send_deletes(cal)               # a cancel made during the read is deleted in this same sync
        _pull_tasks(cal, now)            # before the task push, so a line typed here adopts a phone event with its words
        _queue_task_deletes(today)       # a tick made during the read is deleted in this same sync
        _send_deletes(cal)
        _push_tasks(cal)
        _send_deletes(cal)               # a line ticked while its insert was in flight is deleted here
    except google_auth.GoogleError as error:
        if error.status == 404:          # the calendar itself is gone: the next sync makes a new one
            _forget_calendar()
            return "ok"
        raise
    calendar_state.update(lambda state: state.update(done={
        event_id: due for event_id, due in state["done"].items() if due >= now - PAST_SECONDS - DONE_KEEP_SECONDS}))
    return "ok"


# ---------------------------------------------------------------------------
# The calendar
# ---------------------------------------------------------------------------
def _ensure_calendar():
    """The saved calendar id, or the owned calendar carrying MARKER, or a new one. A different id clears what was synced."""
    before = calendar_state.load()["calendar_id"]
    if before:
        return before
    found = _find_calendar()
    if not found:
        reply = google_auth.calendar_write("POST", _calendars_url(),
                                           {"summary": CALENDAR_NAME, "description": CALENDAR_DESCRIPTION})
        found = reply.get("id")
        if not isinstance(found, str) or not found:
            raise google_auth.GoogleError("Google did not make the Friday calendar.")
    calendar_state.update(lambda state: state.update(calendar_id=found, delete=[]))
    _clear_synced()
    return found


def _find_calendar():
    token = None
    while True:
        params = {"pageToken": token} if token else None
        reply = google_auth.api(f"{google_auth.CALENDAR_ROOT}/users/me/calendarList", params)
        for entry in reply.get("items") or []:
            if (isinstance(entry, dict) and entry.get("accessRole") == "owner" and isinstance(entry.get("id"), str)
                    and MARKER in str(entry.get("description", ""))):
                return entry["id"]
        token = reply.get("nextPageToken")
        if not token:
            return ""


def _forget_calendar():
    calendar_state.update(lambda state: state.update(calendar_id=""))
    _clear_synced()


def _clear_synced():
    with reminders._lock:
        items = reminders._load()
        for item in items:
            item.pop("synced", None)
        reminders._save(items)
    tasks.clear_synced()


def _calendars_url():
    return f"{google_auth.CALENDAR_ROOT}/calendars"


def _events_url(cal, event_id=None):
    base = f"{google_auth.CALENDAR_ROOT}/calendars/{urllib.parse.quote(cal, safe='')}/events"
    return base if event_id is None else f"{base}/{urllib.parse.quote(event_id, safe='')}"


# ---------------------------------------------------------------------------
# Deletes and pushes (local to Google)
# ---------------------------------------------------------------------------
def _send_deletes(cal):
    for event_id in list(calendar_state.load()["delete"]):
        try:
            google_auth.calendar_write("DELETE", _events_url(cal, event_id))
        except google_auth.GoogleError as error:
            if error.status not in (404, 410):   # already gone counts as deleted
                raise
        calendar_state.update(lambda state, gone=event_id: state["delete"].remove(gone)
                              if gone in state["delete"] else None)


def _push(cal):
    with reminders._lock:
        waiting = [dict(item) for item in reminders._load()
                   if not item.get("synced") and item["text"] != reminders.TIMER_TEXT
                   and not medicines.names_medicine(item["text"])]   # a medicine reminder stays off the calendar
    for item in waiting:
        try:
            google_auth.calendar_write("POST", _events_url(cal), _event(item))
        except google_auth.GoogleError as error:
            if error.status != 409:      # 409: the event is already there (an earlier push got through)
                raise
        _mark_synced(item["id"])


def _queue_task_deletes(today):
    """The events of lines ticked or removed since the last sync go on the delete list (calendar_state)."""
    gone = tasks.reconcile(today)
    if gone:
        calendar_state.update(lambda state: state["delete"].extend(i for i in gone if i not in state["delete"]))


def _push_tasks(cal):
    """Each open line not yet on the calendar becomes an all-day event on its day."""
    for item in tasks.pending():
        try:
            google_auth.calendar_write("POST", _events_url(cal), _task_event(item))
        except google_auth.GoogleError as error:
            if error.status != 409:      # 409: the event is already there (an earlier push got through)
                raise
        if not tasks.mark_synced(item["id"]):   # ticked while its insert was in flight: the event must go too
            calendar_state.update(lambda state, gone=item["id"]: state["delete"].append(gone)
                                  if gone not in state["delete"] else None)


def _task_event(item):
    day = date.fromisoformat(item["date"])
    return {
        "id": item["id"],                                   # the id links the event to its line
        "summary": _title(item["text"]),
        "start": {"date": day.isoformat()},
        "end": {"date": (day + timedelta(days=1)).isoformat()},
        "reminders": {"useDefault": False, "overrides": []},
        "extendedProperties": {"private": {"friday": "task"}},
    }


def _pull_tasks(cal, now):
    """Reads the all-day events of the window and applies them to the list. Every page is read before anything changes:
    a failing page raises here, and nothing below runs."""
    low, high = now - TASK_PAST_SECONDS, now + TASK_PAST_SECONDS
    events, token = {}, None
    while True:
        params = {"timeMin": _iso(low), "timeMax": _iso(high), "singleEvents": "true", "maxResults": "250"}
        if token:
            params["pageToken"] = token
        reply = google_auth.api(_events_url(cal), params)
        for event in reply.get("items") or []:
            parsed = _task_of(event)
            if parsed:
                events[parsed[0]] = parsed[1]
        token = reply.get("nextPageToken")
        if not token:
            break
    queued = set(calendar_state.load()["delete"])
    tasks.apply_google(events, date.fromtimestamp(low), date.fromtimestamp(high), queued)


def _task_of(event):
    """(event id, (day, title)) for an all-day event; None for a timed, recurring or cancelled one."""
    if not isinstance(event, dict) or event.get("status") == "cancelled" or event.get("recurringEventId"):
        return None
    event_id = event.get("id")
    day = (event.get("start") or {}).get("date")         # timed events have a dateTime and no date
    if not isinstance(event_id, str) or not isinstance(day, str):
        return None
    try:
        return event_id, (date.fromisoformat(day), _title(event.get("summary")))
    except ValueError:
        return None


def _event(item):
    start = datetime.fromtimestamp(int(item["due"])).astimezone()
    body = {
        "id": item["id"],                                   # a uuid hex is a valid event id; the id links the two
        "summary": _title(item["text"]),
        "start": {"dateTime": start.isoformat(timespec="seconds")},
        "end": {"dateTime": (start + timedelta(minutes=EVENT_MINUTES)).isoformat(timespec="seconds")},
        "reminders": {"useDefault": False, "overrides": [{"method": "popup", "minutes": 0}]},
        "extendedProperties": {"private": {"friday": "reminder"}},
    }
    detail = reminders._private_text(item)
    if detail:
        body["description"] = detail
    return body


def _mark_synced(event_id):
    with reminders._lock:
        items = reminders._load()
        present = False
        for item in items:
            if item["id"] == event_id:
                item["synced"] = True
                present = True
        if present:
            reminders._save(items)
        elif event_id not in calendar_state.load()["done"]:
            # cancelled while its insert was in flight: the event must go too. An announced one keeps its event.
            calendar_state.update(lambda state: state["delete"].append(event_id)
                                  if event_id not in state["delete"] else None)


# ---------------------------------------------------------------------------
# Pull (Google to local)
# ---------------------------------------------------------------------------
def _pull(cal, now):
    params = {"timeMin": _iso(now - PAST_SECONDS), "timeMax": _iso(now + AHEAD_SECONDS),
              "singleEvents": "true", "maxResults": "250"}
    events, token = [], None
    while True:
        query = dict(params, pageToken=token) if token else params
        reply = google_auth.api(_events_url(cal), query)   # any failure raises here: nothing below runs
        events.extend(reply.get("items") or [])
        token = reply.get("nextPageToken")
        if not token:
            break
    timed = {}
    for event in events:
        if not isinstance(event, dict) or event.get("status") == "cancelled":
            continue
        event_id = event.get("id")
        start = (event.get("start") or {}).get("dateTime")   # all-day events have no dateTime: ignored
        if not isinstance(event_id, str) or not isinstance(start, str):
            continue
        try:
            due = _parse(start)
        except ValueError:
            continue
        timed[event_id] = (int(round(due)), _title(event.get("summary")), str(event.get("description") or ""))
    _apply(timed, now)


def _apply(timed, now):
    low, high = now - PAST_SECONDS, now + AHEAD_SECONDS
    with reminders._lock:            # the state is read under the list lock: a change in between cannot be missed
        state = calendar_state.load()
        done, delete = state["done"], set(state["delete"])
        items = reminders._load()
        by_id = {item["id"]: item for item in items}
        kept, learned = [], []            # learned: titles made on Google, kept out of the chat's context
        for item in items:
            if item.get("synced") and item["id"] in timed:
                due, title, _ = timed[item["id"]]
                if due != item["due"] or title != item["text"]:
                    if title != item["text"]:
                        learned.append(title)
                    item["due"], item["text"] = due, title
            elif item.get("synced") and low <= item["due"] <= high:
                continue     # its event is gone from the calendar: cancelled elsewhere
            kept.append(item)
        for event_id, (due, title, detail) in timed.items():
            if event_id in by_id or event_id in done or event_id in delete:
                continue     # on the list already, announced here, or cancelled here
            added = {"id": event_id, "text": title, "due": due, "created": int(now), "synced": True}
            learned.append(title)
            if detail:
                added["private"] = base64.b64encode(google_auth.protect(detail.encode("utf-8"))).decode("ascii")
            kept.append(added)
        reminders._save(kept)
        calendar_state.add_foreign(learned)     # after the save, still under the list lock


def _title(summary):
    return tasks.title(summary)      # the same words for reminders and tasks: see tasks.title


def _iso(ts):
    return datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def _parse(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
