"""
Friday counts what you do with mail (mail_habits.py, M2). Counting only: no mail is changed here and no rule is made.

sync() reads what changed since the last sync from Gmail's history list (read requests only), then writes in one go:
each mail's sender, subject and state (never its body), what you did with it (read, trash, archive, restore, replied)
and the daily counts. Friday's own changes are recorded before each call (note_friday) and never counted as yours.
Bulk changes (mark all as read, a mass trash) update the saved state but are not counted.
Errors are logged by type only. When Google cannot be read, nothing is written.
"""

import logging
import threading
import time
from collections import Counter, defaultdict

import google_auth
import kb_store
import mail

PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
HISTORY_URL = "https://gmail.googleapis.com/gmail/v1/users/me/history"
HISTORY_TYPES = ("messageAdded", "labelAdded", "labelRemoved")
MAX_PAGES = 20            # history pages read in one sync
MAX_FETCHES = 500         # mails read in one sync
BULK = 20                 # more than this many of one change is a bulk change
BULK_SECONDS = 600        # within this many seconds of the last sync, the change is counted over the whole sync
FRIDAY_GRACE = 300        # Friday's changes from this long before the last sync on still count as Friday's
SYNC_EVERY = 300          # a mail request starts a background sync at most this often
DUE_SECONDS = 23 * 3600   # the hourly sweep syncs when the last sync is older than this
GAP_DAYS = 30             # when the history has expired: the saved mails of this many days are compared
GAP_LIMIT = 200
TRACKED = ("TRASH", "INBOX", "UNREAD", "SPAM")
OWN = frozenset(("SENT", "DRAFT", "CHAT"))     # your own mail: never saved
CATEGORIES = (("SPAM", "spam"), ("CATEGORY_PROMOTIONS", "promotions"), ("CATEGORY_SOCIAL", "social"),
              ("CATEGORY_UPDATES", "updates"), ("CATEGORY_FORUMS", "forums"))

log = logging.getLogger("mail_habits")
LOCK = threading.Lock()          # one sync at a time
BACKGROUND = {"at": None}        # when a background sync last started (see start_background)


def category_of(labels):
    for label, name in CATEGORIES:
        if label in labels:
            return name
    return "primary"


def _state(labels):
    return {"unread": "UNREAD" in labels, "inbox": "INBOX" in labels, "trash": "TRASH" in labels}


def _meta_float(key):
    value = kb_store.meta_get(key)
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


def _day(moment):
    return time.strftime("%Y-%m-%d", time.localtime(moment))


def _fetch(mail_id):
    """The mail's details from mail.fetch, or None when Gmail has deleted it for good (404)."""
    try:
        return mail.fetch(mail_id)
    except google_auth.GoogleError as error:
        if getattr(error, "status", None) == 404:
            return None
        raise


def _profile():
    reply = google_auth.api(PROFILE_URL)
    history_id = reply.get("historyId")
    if not history_id:
        raise google_auth.GoogleError("Google sent no mail position.")
    return str(history_id)


def _history(start):
    """(records, newest history id). A history that is too old, or too long to read in one sync, is raised as
    GoogleError with status 404: both are then compared instead, so the sync never stays stuck."""
    records, token, newest = [], None, str(start)
    for _ in range(MAX_PAGES):
        params = [("startHistoryId", start), ("maxResults", "500")] + [("historyTypes", t) for t in HISTORY_TYPES]
        if token:
            params.append(("pageToken", token))
        reply = google_auth.api(HISTORY_URL, params)
        records += [r for r in reply.get("history") or [] if isinstance(r, dict)]
        newest = str(reply.get("historyId") or newest)
        token = reply.get("nextPageToken")
        if not token:
            return records, newest
    raise google_auth.GoogleError("The mail history is too long for one sync.", status=404)


def _event(number, mid, message, kind, sign, label):
    return {"rec": number, "id": mid, "thread": message.get("threadId") or "", "kind": kind,
            "key": kind if label is None else f"{sign}:{label}", "label": label,
            "labels": list(message.get("labelIds") or [])}


def _events(records):
    """The changes in order. kind: new (a mail arrived), sent (you sent a mail), add or remove (a tracked label)."""
    events = []
    for number, record in enumerate(records):
        for item in record.get("messagesAdded") or []:
            message = (item or {}).get("message") or {}
            labels = set(message.get("labelIds") or [])
            if not isinstance(message.get("id"), str):
                continue
            if "SENT" in labels and "DRAFT" not in labels:
                events.append(_event(number, message["id"], message, "sent", None, None))
            elif not labels & {"SENT", "DRAFT", "CHAT"}:
                events.append(_event(number, message["id"], message, "new", None, None))
        for field, sign in (("labelsAdded", "add"), ("labelsRemoved", "remove")):
            for item in record.get(field) or []:
                message = (item or {}).get("message") or {}
                if not isinstance(message.get("id"), str):
                    continue
                for label in (item or {}).get("labelIds") or []:
                    if label in TRACKED or google_auth.USER_LABEL.fullmatch(label):
                        events.append(_event(number, message["id"], message, sign, sign, label))
    return events


def _bulk_test(events, previous, now):
    """A function telling whether an event is part of a bulk change."""
    per_record, overall = defaultdict(set), defaultdict(set)
    for ev in events:
        per_record[(ev["rec"], ev["key"])].add(ev["id"])
        overall[ev["key"]].add(ev["id"])
    recent = previous is not None and now - previous < BULK_SECONDS

    def is_bulk(ev):
        return len(per_record[(ev["rec"], ev["key"])]) > BULK or (recent and len(overall[ev["key"]]) > BULK)
    return is_bulk


def _apply_label(state, ev):
    value = ev["kind"] == "add"
    if ev["label"] == "TRASH":
        state["trash"] = value
    elif ev["label"] == "INBOX":
        state["inbox"] = value
    elif ev["label"] == "UNREAD":
        state["unread"] = value


def _count_rows(counted, day):
    """Turns (mail id, action, category, address) rows into the store's counts, one per day, action and category."""
    totals = Counter((day, action, category, address) for _, action, category, address in counted)
    return [{"day": d, "what": w, "category": c, "address": a, "n": n} for (d, w, c, a), n in totals.items()]


def _sync(now):
    start = kb_store.meta_get("mail_history_id")
    if start is None:
        # The first run only records where Gmail's history is now. Nothing else is read.
        kb_store.write_sync(meta={"mail_history_id": _profile(), "mail_learning_since": repr(now),
                                  "mail_synced_at": repr(now)})
        return {"first": True, "gap": False, "fetched": 0, "counted": 0, "received": 0}
    previous = _meta_float("mail_synced_at")
    try:
        records, newest = _history(start)
    except google_auth.GoogleError as error:
        if getattr(error, "status", None) != 404:
            raise
        return _compare(now, previous)
    events = _events(records)
    is_bulk = _bulk_test(events, previous, now)
    friday = kb_store.friday_ids_since((previous or 0) - FRIDAY_GRACE)
    known = kb_store.mail_known(ev["id"] for ev in events)
    wanted = []     # mails not saved yet: read from Google, in order
    for ev in events:
        if ev["kind"] != "sent" and ev["id"] not in known and ev["id"] not in wanted:
            wanted.append(ev["id"])
    fetched, own = {}, {}     # own: your sent mail or drafts, which history can list without saying so
    for mid in wanted[:MAX_FETCHES]:
        row = _fetch(mid)
        if row is not None:
            (own if OWN & set(row["labels"]) else fetched)[mid] = row

    arrivals = {ev["id"] for ev in events if ev["kind"] == "new"}
    sent_threads = {ev["thread"] for ev in events if ev["kind"] == "sent" and ev["thread"]}
    sent_threads |= {row["thread"] for mid, row in own.items()
                     if mid in arrivals and "SENT" in row["labels"] and "DRAFT" not in row["labels"]}
    replied_ids = kb_store.mails_in_threads(sent_threads)
    known.update(kb_store.mail_known(replied_ids))

    received, arrived = [], set()
    for ev in events:
        mid = ev["id"]
        if ev["kind"] == "new" and mid in fetched and mid not in known and mid not in arrived:
            arrived.add(mid)
            received.append((mid, category_of(fetched[mid]["labels"]), fetched[mid]["address"]))

    states = {}     # saved mails whose state changed: mail id -> state
    for ev in events:
        mid = ev["id"]
        if mid in fetched or mid not in known or ev["kind"] == "sent":
            continue
        if ev["kind"] == "new":
            states[mid] = _state(ev["labels"])
        else:
            state = states.get(mid) or {"unread": known[mid]["unread"], "inbox": known[mid]["inbox"],
                                        "trash": known[mid]["trash"]}
            _apply_label(state, ev)
            states[mid] = state

    # A mail that leaves the inbox for Trash or Spam was not archived.
    moved = {ev["id"] for ev in events if ev["key"] in ("add:TRASH", "add:SPAM")}
    moved |= {mid for mid, row in fetched.items() if "SPAM" in row["labels"]}
    chosen = {}     # (mail id, action) in order: each at most once per sync

    def want(mid, action):
        if (mid in friday and action != "replied") or (mid not in known and mid not in fetched):
            return
        chosen.setdefault((mid, action), None)

    for ev in events:
        if ev["kind"] in ("new", "sent") or is_bulk(ev):
            continue
        if ev["key"] == "add:TRASH":
            want(ev["id"], "trash")
        elif ev["key"] == "remove:TRASH":
            want(ev["id"], "restore")
        elif ev["key"] == "remove:INBOX" and ev["id"] not in moved:
            want(ev["id"], "archive")
        elif ev["key"] == "remove:UNREAD":
            want(ev["id"], "read")
        elif ev["kind"] == "add" and ev["label"] and google_auth.USER_LABEL.fullmatch(ev["label"]):
            want(ev["id"], "tag:" + ev["label"])     # a tag you added in Gmail (never Friday's own: want() skips it)
    for mid in replied_ids:
        want(mid, "replied")

    def who(mid):
        if mid in fetched:
            return fetched[mid]["address"], category_of(fetched[mid]["labels"])
        return known[mid]["address"], known[mid]["category"]

    day = _day(now)
    counted = []
    for mid, action in chosen:
        address, category = who(mid)
        counted.append((mid, action, category, address))
    actions = [{"msg_id": mid, "action": action, "actor": "you", "at": now} for mid, action in chosen]
    counts = _count_rows(counted + [(mid, "received", category, address) for mid, category, address in received], day)
    kb_store.write_sync(
        mails=[dict({"msg_id": mid, "thread_id": row["thread"], "address": row["address"], "name": row["sender"],
                     "category": category_of(row["labels"]), "subject": row["subject"],
                     "received_at": row["received"] or now}, **_state(row["labels"]))
               for mid, row in fetched.items()],
        states=[dict(state, msg_id=mid) for mid, state in states.items() if mid not in fetched],
        actions=actions, counts=counts,
        meta={"mail_history_id": newest, "mail_synced_at": repr(now)})
    kb_store.recount_habits()
    kb_store.prune(now)
    return {"first": False, "gap": False, "fetched": len(fetched), "counted": len(actions),
            "received": len(received)}


def _compare(now, previous):
    """The history has expired: the saved mails of the last GAP_DAYS are compared with Gmail, one by one."""
    position = _profile()
    rows = kb_store.known_mails_since(now - GAP_DAYS * 86400, GAP_LIMIT)
    friday = kb_store.friday_ids_since((previous or 0) - FRIDAY_GRACE)
    by_id, found, states = {}, [], []
    for row in rows:
        mid = row["msg_id"]
        current = _fetch(mid)
        if current is None:
            continue
        by_id[mid] = row
        now_state = _state(current["labels"])
        if now_state["trash"] and not row["trash"]:
            found.append((mid, "trash"))
        elif row["inbox"] and not now_state["inbox"] and not now_state["trash"] and "SPAM" not in current["labels"]:
            found.append((mid, "archive"))
        if row["unread"] and not now_state["unread"]:
            found.append((mid, "read"))
        states.append(dict(now_state, msg_id=mid))
    kept = [(mid, action) for mid, action in found if mid not in friday]
    actions = [{"msg_id": mid, "action": action, "actor": "you", "at": now} for mid, action in kept]
    counts = _count_rows([(mid, action, by_id[mid]["category"], by_id[mid]["address"]) for mid, action in kept],
                         _day(now))
    kb_store.write_sync(states=states, actions=actions, counts=counts,
                        meta={"mail_history_id": position, "mail_gap_at": repr(now), "mail_synced_at": repr(now)})
    kb_store.recount_habits()
    kb_store.prune(now)
    return {"first": False, "gap": True, "fetched": len(rows), "counted": len(actions), "received": 0}


def sync(now=None):
    """Reads what changed in the mail and counts it. Returns a summary dict, or None when nothing was done: not
    connected, a sync already running, or an error (logged by its type only; nothing is written then)."""
    now = time.time() if now is None else now
    if kb_store.read_only():         # a copy of another PC's memory: nothing is read from Google or written
        return None
    if not LOCK.acquire(blocking=False):
        return None
    try:
        if google_auth.status() != "connected":
            return None
        return _sync(now)
    except Exception as error:
        log.error("Mail habits sync stopped (%s)", type(error).__name__)
        return None
    finally:
        LOCK.release()


def due(now=None):
    """True when the mail was never synced, or was last synced more than 23 hours ago."""
    now = time.time() if now is None else now
    if kb_store.read_only():
        return False
    try:
        last = _meta_float("mail_synced_at")
    except kb_store.KBError:
        return False
    return last is None or now - last > DUE_SECONDS


def note_friday(mail_ids, now=None):
    """Records that Friday is about to change these mails, so the next sync never counts that change as yours.
    Called before Google is. Never raises. On a copy (read-only memory) nothing is recorded, and the change still happens:
    the copy's own undo and buttons work, and nothing is logged."""
    now = time.time() if now is None else now
    if kb_store.read_only():
        return
    try:
        kb_store.add_friday_changes(list(mail_ids), now)
    except Exception as error:
        log.error("Could not record Friday's mail change (%s)", type(error).__name__)


def start_background(now=None):
    """Starts sync() on a worker thread, at most once in SYNC_EVERY seconds. Returns True when it started one.
    Never waits: a mail reply is not held up by it."""
    now = time.time() if now is None else now
    if kb_store.read_only():
        return False
    last = BACKGROUND["at"]
    if last is not None and now - last < SYNC_EVERY:
        return False
    BACKGROUND["at"] = now
    threading.Thread(target=sync, name="mail-habits", daemon=True).start()
    return True
