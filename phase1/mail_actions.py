"""
What Friday changed in the user's mail, and how to put it back (mail_actions.py).

Every change (trash, archive, mark read, mark unread, tag) is written to an encrypted list (data\\google_actions.bin,
Windows DPAPI) BEFORE Google is called, so a later undo can tell Friday's changes from the user's own. A call that
fails takes its entry off the list again. Entries older than 45 days are dropped. Only Gmail ids, the action, the time
and the batch are kept: no sender, no subject, no text. Mail is moved to Trash, never deleted.

Skip (v0.2.53) is an entry too, with the action "skip", but it calls nothing on Google and is not counted as Friday's
habit change: the mail is only left off the lists that show mail waiting (skipped_ids). Undo puts it back with no call.
"""

import json
import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import google_auth
import mail
import mail_habits

HERE = Path(__file__).parent
LOG_FILE = HERE / "data" / "google_actions.bin"   # module global: the tests and the e2e isolation point it elsewhere
KEEP_SECONDS = 45 * 86400
WORKERS = 4                                        # calls to Google at the same time
ACTIONS = ("trash", "archive", "read", "unread", "tag", "skip")   # tag: adds one of your own tags (label id Label_...)
NEEDED = ("at", "batch", "id", "action", "was_unread", "was_inbox")
log = logging.getLogger(__name__)
_lock = threading.RLock()


def new_batch():
    return uuid.uuid4().hex


# ---------------------------------------------------------------------------
# The encrypted list
# ---------------------------------------------------------------------------
def _load():
    """The saved entries. A file that cannot be read is set aside as .bad and an empty list is used."""
    with _lock:
        if not LOG_FILE.exists():
            return []
        data = google_auth._read_protected(LOG_FILE)
        entries = None
        if data is not None:
            try:
                entries = json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                entries = None
        if not isinstance(entries, list):
            aside = LOG_FILE.with_suffix(LOG_FILE.suffix + ".bad")
            try:
                os.replace(LOG_FILE, aside)
            except OSError:
                pass
            log.error("The mail action list could not be read; it was set aside")
            return []
        return [e for e in entries if isinstance(e, dict) and all(k in e for k in NEEDED)]


def _save(entries):
    with _lock:
        google_auth._write_protected(LOG_FILE, json.dumps(entries).encode("utf-8"))


def _pruned(entries, now=None):
    now = time.time() if now is None else now
    return [e for e in entries if e["at"] >= now - KEEP_SECONDS]


def _midnight():
    now = datetime.now()
    return now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


# ---------------------------------------------------------------------------
# Changing mail
# ---------------------------------------------------------------------------
def _url(mail_id, action):
    return f"{mail.LIST_URL}/{mail_id}/{action}"


def _check_label(action, label):
    """A tag needs one of the user's own label ids; no other action takes a label."""
    if action == "tag":
        if not isinstance(label, str) or google_auth.USER_LABEL.fullmatch(label) is None:
            raise ValueError("a tag needs one of your own label ids")
    elif label is not None:
        raise ValueError("only a tag takes a label")


def _skip(action, mail_row, label=None):
    """A mail already in the state the action makes it is not touched, and not logged."""
    if action == "archive":
        return not mail_row.get("inbox")
    if action == "read":
        return not mail_row.get("unread")
    if action == "unread":
        return bool(mail_row.get("unread"))
    if action == "tag":
        return label in (mail_row.get("labels") or [])
    return False


def _request(action, mail_id, label=None):
    """(url, payload) for an action on one mail. An unknown action raises ValueError: it never becomes another one."""
    if action == "trash":
        return _url(mail_id, "trash"), None
    if action == "archive":
        return _url(mail_id, "modify"), {"removeLabelIds": ["INBOX"]}
    if action == "read":
        return _url(mail_id, "modify"), {"removeLabelIds": ["UNREAD"]}
    if action == "unread":
        return _url(mail_id, "modify"), {"addLabelIds": ["UNREAD"]}
    if action == "tag":
        return _url(mail_id, "modify"), {"addLabelIds": [label]}
    raise ValueError("unknown mail action")


def _change(action, mail_row, label=None):
    """"ok", "fail" (this mail could not be changed) or "stop" (no sign-in that can change mail)."""
    url, payload = _request(action, mail_row["id"], label)
    try:
        google_auth.post(url, payload)
        return "ok"
    except google_auth.NotConnected:
        return "stop"
    except google_auth.GoogleError:
        return "fail"
    except Exception as error:   # the type only: an error text can hold a sender or a subject
        log.error("Mail change failed: %s", type(error).__name__)
        return "fail"


def _record_skip(mails, batch):
    """Skip: an entry per mail not already skipped, written to the list. No call to Google, no habit count."""
    now = time.time()
    with _lock:
        entries = _pruned(_load(), now)
        already = {e["id"] for e in entries if e["action"] == "skip"}
        todo = []
        for m in mails:
            if m["id"] not in already and m["id"] not in {t["id"] for t in todo}:
                todo.append(m)
        entries += [{"at": now, "batch": batch, "id": m["id"], "action": "skip",
                     "was_unread": bool(m.get("unread")), "was_inbox": bool(m.get("inbox"))} for m in todo]
        _save(entries)
    return [m["id"] for m in todo], []


def skipped_ids():
    """The ids of mail Friday's user skipped and has not undone (kept up to KEEP_SECONDS, as the list is)."""
    with _lock:
        return {e["id"] for e in _pruned(_load()) if e["action"] == "skip"}


def apply(action, mails, batch, label=None):
    """Changes the mails (the metadata from mail.fetch or mail.page). Returns (done_ids, failed_ids). A mail already
    in the state the action makes it is neither done nor failed. Up to WORKERS calls at a time; a sign-in that cannot
    change mail stops everything at once. A tag takes label (one of your Label_ ids); the others take none.
    Skip only records the mails (see _record_skip): nothing is sent to Google."""
    if action not in ACTIONS:
        raise ValueError("unknown mail action")
    _check_label(action, label)
    if action == "skip":
        return _record_skip(mails, batch)
    todo = [m for m in mails if not _skip(action, m, label)]
    if not todo:
        return [], []
    mail_habits.note_friday([m["id"] for m in todo])   # before any call to Google: never counted as yours
    now = time.time()
    with _lock:
        entries = _pruned(_load(), now)
        entries += [dict({"at": now, "batch": batch, "id": m["id"], "action": action,
                          "was_unread": bool(m.get("unread")), "was_inbox": bool(m.get("inbox"))},
                         **({"label": label} if action == "tag" else {})) for m in todo]
        _save(entries)                       # written before any call: a later undo can tell these apart
    results, stopped = {}, False
    for start in range(0, len(todo), WORKERS):
        chunk = todo[start:start + WORKERS]
        if stopped:
            results.update({m["id"]: "stop" for m in chunk})
            continue
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            outcomes = list(pool.map(lambda m: _change(action, m, label), chunk))
        for m, outcome in zip(chunk, outcomes):
            results[m["id"]] = outcome
            stopped = stopped or outcome == "stop"
    with _lock:
        drop = {mid for mid, outcome in results.items() if outcome != "ok"}
        entries = [e for e in _load() if not (e["batch"] == batch and e["action"] == action and e["id"] in drop)]
        _save(_pruned(entries))
    done = [m["id"] for m in todo if results[m["id"]] == "ok"]
    failed = [m["id"] for m in todo if results[m["id"]] != "ok"]
    return done, failed


def _revert(entry):
    """Puts one mail back as it was. "ok", "fail" or "stop" as in _change. An entry with an unknown action raises
    ValueError before any call: it is never counted as put back. A skip has nothing to put back on Google."""
    mail_id, action = entry["id"], entry["action"]
    if action not in ACTIONS:
        raise ValueError("unknown mail action in the list")
    if action == "skip":
        return "ok"
    try:
        if action == "trash":
            google_auth.post(_url(mail_id, "untrash"), None)
            add = [label for label, wanted in (("INBOX", entry["was_inbox"]), ("UNREAD", entry["was_unread"]))
                   if wanted]
            if add:
                google_auth.post(_url(mail_id, "modify"), {"addLabelIds": add})
        elif action == "archive":
            if entry["was_inbox"]:
                google_auth.post(_url(mail_id, "modify"), {"addLabelIds": ["INBOX"]})
        elif action == "read":
            if entry["was_unread"]:
                google_auth.post(_url(mail_id, "modify"), {"addLabelIds": ["UNREAD"]})
        elif action == "unread":
            if not entry["was_unread"]:
                google_auth.post(_url(mail_id, "modify"), {"removeLabelIds": ["UNREAD"]})
        elif action == "tag":
            _check_label("tag", entry.get("label"))
            google_auth.post(_url(mail_id, "modify"), {"removeLabelIds": [entry["label"]]})
        return "ok"
    except google_auth.NotConnected:
        return "stop"
    except google_auth.GoogleError:
        return "fail"
    except Exception as error:
        log.error("Mail undo failed: %s", type(error).__name__)
        return "fail"


UNDO_CHUNK = 50   # mails put back between two saves of the list and two progress reports


def _revert_mail(entries):
    """Puts one mail back, its entries newest first; stops at the first failure. (reverted entries, outcome)."""
    reverted = []
    for entry in entries:
        outcome = _revert(entry)
        if outcome != "ok":
            return reverted, outcome
        reverted.append(entry)
    return reverted, "ok"


def _forget(entries):
    keys = {(e["at"], e["id"], e["action"], e["batch"]) for e in entries}
    with _lock:
        _save([e for e in _load() if (e["at"], e["id"], e["action"], e["batch"]) not in keys])


def _scope_entries(scope, batches=None):
    """The entries undo(scope) would put back now. batches, when given, is the set of batch ids counted by the
    question: only those are taken, so a batch made since then is never undone by the answer."""
    if scope not in ("last", "today"):
        raise ValueError("unknown undo scope")
    with _lock:
        entries = _pruned(_load())
    if batches is not None:
        return [e for e in entries if e["batch"] in batches]
    if scope == "last":
        if not entries:
            return []
        newest = max(entries, key=lambda e: e["at"])["batch"]
        return [e for e in entries if e["batch"] == newest]
    midnight = _midnight()
    return [e for e in entries if e["at"] >= midnight]


def pending_undo(scope):
    """Read only: (batch ids, mails) that undo(scope) would put back now. Nothing is changed and no call is made."""
    chosen = _scope_entries(scope)
    return {e["batch"] for e in chosen}, len({e["id"] for e in chosen})


def undo(scope, on_progress=None, should_stop=None, batches=None):
    """Puts back the newest batch ("last") or every batch since local midnight ("today"); with batches (a set of batch
    ids from pending_undo) only those batches. Works up to WORKERS mails at a time, each mail's own entries newest
    first. Returns (mails put back, mails that failed). Undone entries leave the list every UNDO_CHUNK mails; failed
    ones stay. on_progress(done, total) is called after each chunk; should_stop() is checked before each chunk."""
    chosen = _scope_entries(scope, batches)
    chosen.sort(key=lambda e: e["at"], reverse=True)
    groups = {}
    for entry in chosen:                  # newest first inside each mail
        groups.setdefault(entry["id"], []).append(entry)
    # before any call to Google: Friday's own undo is never counted as yours; a skip is not a change to Gmail
    noticed = [mid for mid, es in groups.items() if any(e["action"] != "skip" for e in es)]
    if noticed:
        mail_habits.note_friday(noticed)
    mail_ids = list(groups)
    total, done, failed = len(mail_ids), 0, 0
    for start in range(0, total, UNDO_CHUNK):
        if should_stop and should_stop():
            break
        block = mail_ids[start:start + UNDO_CHUNK]
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            results = list(pool.map(lambda mid: _revert_mail(groups[mid]), block))
        reverted_all, stop = [], False
        for reverted, outcome in results:
            reverted_all.extend(reverted)
            if outcome == "ok":
                done += 1
            else:
                failed += 1
                stop = stop or outcome == "stop"
        if reverted_all:
            _forget(reverted_all)
        if on_progress:
            on_progress(start + len(block), total)
        if stop:                          # no sign-in that can change mail: the rest stays on the list
            break
    return done, failed


def ours(since):
    """(id, action, at) for Friday's changes at or after since (a time.time() value), for the daily summary."""
    with _lock:
        return [(e["id"], e["action"], e["at"]) for e in _load() if e["at"] >= since]
