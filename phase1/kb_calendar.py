"""
Calendar facts for memory (M6): the events from 7 days back to 30 days ahead, read from Google, linked to people and
projects in the local memory store (kb_store.apply_calendar). Read-only: Google is only asked for events.

Local only: the titles, dates and guests stay on this computer. Claude and ChatGPT never get them, and the lookup
for them shows them only with the private items gate open (kb_search, kb_commands).
sync() never raises. It returns None when nothing was done (a work computer, not connected, or a sync already
running), True when the read was stored, and False when Google or the store failed. Only the error's type name is
logged, never a title or a name.
"""

import logging
import threading
import time
from datetime import datetime, timedelta

import calendar_read
import google_auth
import kb_store
import settings

BEHIND_DAYS = 7           # the read starts this many days before now
AHEAD_DAYS = 30           # and ends this many days after now
DUE_SECONDS = 23 * 3600   # the hourly sweep syncs when the last sync is older than this
SYNC_EVERY = 300          # a calendar request starts a background sync at most this often

log = logging.getLogger("kb_calendar")
LOCK = threading.Lock()          # one sync at a time
BACKGROUND = {"at": None}        # when a background sync last started (see start_background)


def sync(now=None):
    """Reads the calendar window and stores it. True when stored, False when it failed, None when nothing was done."""
    now = time.time() if now is None else now
    if kb_store.read_only():         # a copy of another PC's memory: no read, no write
        return None
    if not LOCK.acquire(blocking=False):
        return None
    try:
        if not settings.is_personal() or google_auth.status() != "connected":
            return None
        moment = datetime.fromtimestamp(now)
        start, end = moment - timedelta(days=BEHIND_DAYS), moment + timedelta(days=AHEAD_DAYS)
        events = calendar_read.between(start, end, now=moment)
        kb_store.apply_calendar(events, start.timestamp(), end.timestamp(), now)
        kb_store.meta_set("calendar_synced_at", repr(now))
        return True
    except Exception as error:
        log.warning("Calendar memory sync stopped (%s)", type(error).__name__)
        return False
    finally:
        LOCK.release()


def due(now=None):
    """True when the calendar was never synced for memory, or was last synced more than 23 hours ago."""
    now = time.time() if now is None else now
    if kb_store.read_only():
        return False
    try:
        value = kb_store.meta_get("calendar_synced_at")
        last = float(value) if value is not None else None
    except (kb_store.KBError, ValueError):
        return False
    return last is None or now - last > DUE_SECONDS


def _spawn(target):
    threading.Thread(target=target, name="calendar-memory", daemon=True).start()


def start_background(now=None):
    """Starts sync() on a worker thread, at most once in SYNC_EVERY seconds. Returns True when it started one.
    Never waits: a calendar reply is not held up by it."""
    now = time.time() if now is None else now
    if kb_store.read_only():
        return False
    last = BACKGROUND["at"]
    if last is not None and now - last < SYNC_EVERY:
        return False
    BACKGROUND["at"] = now
    _spawn(sync)
    return True
