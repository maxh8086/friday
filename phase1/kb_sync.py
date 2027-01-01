"""
Friday's memory on more than one PC (sync): who owns the memory, the encrypted copies of it in the profile's sync
folder, and restoring a copy. sync_files.py holds the file format and the folder; kb_store holds the memory. Nothing
here uses the network.

A primary saves a copy when its memory changed. A secondary restores the newest copy and cannot write memory
(kb_store.set_read_only). A locked PC's passphrase no longer opens the owner's claim: it stays read-only until the new
passphrase is typed. The state (device id, PC name, passphrase, role, last copy) is in data\\sync.bin, protected with
Windows DPAPI. Nothing is written to the folder until Turn on sync is pressed. The passphrase, the PC names and the
memory never go to a model, a log line or a reply.
"""

import base64
import functools
import hashlib
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime
from pathlib import Path

import google_auth
import kb_store
import settings
import sync_files
from sync_files import BadFile, Name, SyncError

log = logging.getLogger("kb_sync")
HERE = Path(__file__).resolve().parent
STATE = HERE / "data" / "sync.bin"      # read at call time; tests point it at a temporary folder
CHECK_SECONDS = 900
KEEP_DAYS = 7
MIN_PASSPHRASE = 10
DAY_MS = 86400000
SYNCED_SETTINGS = (settings.VOICE_KEY, settings.EFFECT_KEY, settings.SPEED_KEY, settings.LISTEN_LANGUAGE_KEY,
                   settings.SOUNDS_KEY, settings.DAILY_SUMMARY_KEY)

NO_PROFILE = "Choose Work or Personal for this PC before you turn on sync."
SHORT = "The passphrase needs at least 10 characters."
WRONG = "That passphrase doesn't open this memory."
NOT_YET = "The copy from the other PC hasn't finished syncing. Friday will try again in a few minutes."
NEWER = "This memory was saved by a newer Friday. Update Friday on this PC first."
OFF = "Sync is off. Turn it on in Settings to share this PC's memory with another PC."
ALREADY = "Sync is already on for this PC."
PRIMARY = "This PC saves the memory. A copy is saved when it changes, checked every 15 minutes."
SECONDARY = "This PC has a copy of the memory. Make it primary in Settings to change it."
MEMORY = "Friday couldn't use its memory just now. Nothing was changed; it will try again."
LOCKED = "The passphrase changed on the other PC. Type the new passphrase in Settings to read its memory."
DEMOTED = "Another PC is now primary, so this PC has a copy of the memory."
KEPT = " Changes from before are kept in memory.db.unsent."
EMPTY = {"on": False, "role": None, "name": None, "last_saved": None, "folder_ok": False, "has_claim": False}


class WrongPassphrase(SyncError):
    """The passphrase does not open the owner's claim."""


_LOCK = threading.RLock()     # one call at a time: the server's check runs in a worker thread, buttons in another


def _guarded(func):
    """Runs the call under the lock; a memory error from kb_store becomes a sentence (SyncError)."""
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with _LOCK:
            try:
                return func(*args, **kwargs)
            except kb_store.KBError:
                raise SyncError(MEMORY) from None
    return wrapper


# ---------------------------------------------------------------------------
# Saved state and the folder
# ---------------------------------------------------------------------------
def _load():
    """The saved state, or None when sync is off. Raises SyncError when the saved state cannot be read."""
    if not STATE.exists():
        return None
    try:
        return json.loads(google_auth.unprotect(STATE.read_bytes()).decode("utf-8"))
    except (OSError, ValueError, google_auth.GoogleError):
        raise SyncError("Friday couldn't read the sync settings on this PC. Turn sync off, then on again.") from None


def _save(state):
    state["saved_at"] = time.time()
    STATE.parent.mkdir(parents=True, exist_ok=True)
    temporary = STATE.with_name(STATE.name + ".tmp")
    temporary.write_bytes(google_auth.protect(json.dumps(state).encode("utf-8")))
    os.replace(temporary, STATE)


def _require_state():
    state = _load()
    if state is None:
        raise SyncError(OFF)
    return state


def _new_state(name):
    return {"device": secrets.token_hex(6), "name": _label(name), "names": {}, "role": None}


def _label(name):
    text = " ".join(str(name or "").split())[:40]
    if not text:
        raise SyncError("Give this PC a name, so the other PCs can show it.")
    return text


def _check_passphrase(passphrase):
    if len(passphrase or "") < MIN_PASSPHRASE:
        raise SyncError(SHORT)


def _folder():
    if not settings.profile():
        raise SyncError(NO_PROFILE)
    path = sync_files.onedrive_folder(settings.profile())
    if path is None:
        where = "your work OneDrive" if settings.profile() == "work" else "your OneDrive"
        raise SyncError(f"Sync needs the Friday sync folder in {where}. Sign in to that OneDrive on this PC, "
                        "then try again.")
    return sync_files.Folder(path)


def _names(folder, kind):
    return [n for n in folder.list() if n.kind == kind]


def _winner(claims, generation):
    same = [c for c in claims if c.generation == generation]
    return min(same, key=lambda c: (c.at_ms, c.device)) if same else None


def _owner(claims):
    return _winner(claims, max(c.generation for c in claims))


def _counts(claims, copy):
    winner = _winner(claims, copy.generation)
    return winner is not None and winner.device == copy.device


def _newest(claims, copies):
    """The newest copy of the owner's generation, made by that generation's winning claim; None if it has not arrived."""
    if not claims:
        return None
    generation = max(c.generation for c in claims)
    valid = [c for c in copies if c.generation == generation and _counts(claims, c)]
    return max(valid, key=lambda c: c.at_ms, default=None)


def _newer(name, text):
    old = sync_files.parse(text) if text else None
    return old is None or (name.generation, name.at_ms) > (old.generation, old.at_ms)


def _write_new(folder, kind, generation, device, blob):
    """Writes a claim or copy under a name nobody has; the time in the name moves on if the name is taken."""
    at_ms = int(time.time() * 1000)
    name = Name(kind, generation, at_ms, device)
    while (folder.path / sync_files.filename(name)).exists():
        at_ms += 1
        name = Name(kind, generation, at_ms, device)
    folder.write(name, blob)
    return name


def _open_file(folder, name, kind, passphrase):
    blob = folder.read(name)
    try:
        salt = base64.b64decode(sync_files.header(blob)["salt"], validate=True)
    except (ValueError, TypeError, KeyError):
        raise BadFile("This Friday sync file is damaged.") from None
    return sync_files.open_sealed(blob, kind, settings.profile(), sync_files.derive_key(passphrase, salt))


def _check(folder, claims, passphrase, state):
    """Opens the owner's claim with this passphrase and keeps the owner's PC name. Raises WrongPassphrase."""
    owner = _owner(claims)
    try:
        payload = json.loads(_open_file(folder, owner, "claim", passphrase))
        state["names"][owner.device] = payload["name"]
    except (BadFile, ValueError, KeyError, TypeError):
        raise WrongPassphrase(WRONG) from None


# ---------------------------------------------------------------------------
# Copies: what is saved, what is restored, what is kept
# ---------------------------------------------------------------------------
def _synced():
    prefs = settings._read_preferences()
    return {key: prefs[key] for key in SYNCED_SETTINGS if key in prefs}


def _capture():
    """The memory as one file, and a digest of its content and the synced settings. Copies of the same memory match."""
    probe = STATE.parent / "capture.db"
    STATE.parent.mkdir(parents=True, exist_ok=True)
    try:
        kb_store.snapshot(probe)
        db = probe.read_bytes()
        conn = sqlite3.connect(probe)
        try:
            dump = "\n".join(conn.iterdump())
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        raise SyncError("Friday couldn't read its memory to save a copy. It will try again later.") from None
    finally:
        probe.unlink(missing_ok=True)
    digest = hashlib.sha256((dump + json.dumps(_synced(), sort_keys=True)).encode("utf-8")).hexdigest()
    return db, digest


def _upload(folder, state, generation, db, digest):
    payload = json.dumps({"db": base64.b64encode(db).decode("ascii"), "settings": _synced()}).encode("utf-8")
    salt = sync_files.new_salt()
    blob = sync_files.seal("copy", settings.profile(), salt, sync_files.derive_key(state["passphrase"], salt), payload)
    name = _write_new(folder, "copy", generation, state["device"], blob)
    state.update(copy=sync_files.filename(name), digest=digest, generation=generation)
    _save(state)
    try:
        _prune(folder, int(time.time() * 1000), generation)
    except SyncError as error:
        log.warning("Sync: %s", error)


def _copies_to_delete(copies, now_ms):
    """All copies except the newest, and the last copy of each of the previous KEEP_DAYS days."""
    if not copies:
        return []
    today = now_ms // DAY_MS
    keep = {max(copies, key=lambda c: (c.generation, c.at_ms))}
    for day in range(today - KEEP_DAYS, today):
        on_day = [c for c in copies if c.at_ms // DAY_MS == day]
        if on_day:
            keep.add(max(on_day, key=lambda c: c.at_ms))
    return [c for c in copies if c not in keep]


def _prune(folder, now_ms, generation):
    """Deletes old copies, but only copies that count and are not newer than this PC's generation."""
    claims = _names(folder, "claim")
    counted = [c for c in _names(folder, "copy") if _counts(claims, c) and c.generation <= generation]
    for name in _copies_to_delete(counted, now_ms):
        folder.delete(name)


def _read_copy(folder, name, passphrase):
    """The memory file and the settings in a copy. A copy that is not whole yet raises NOT_YET."""
    try:
        payload = json.loads(_open_file(folder, name, "copy", passphrase))
        return base64.b64decode(payload["db"], validate=True), payload["settings"]
    except (BadFile, ValueError, KeyError, TypeError):
        raise SyncError(NOT_YET) from None


def _keep_local(changed):
    """Keeps this PC's own memory as memory.db.unsent when it has changes nobody has. Returns the path or None."""
    if changed and kb_store.has_facts():
        return kb_store.keep_unsent()
    return None


def _apply_settings(values):
    for key in SYNCED_SETTINGS:
        if key in values:
            settings._save_preference(key, values[key])


def _adopt(folder, name, passphrase, keep):
    """Restores the memory in a copy. Returns the path of this PC's memory kept as memory.db.unsent, or None."""
    db, values = _read_copy(folder, name, passphrase)
    incoming = STATE.parent / "incoming.db"
    STATE.parent.mkdir(parents=True, exist_ok=True)
    incoming.write_bytes(db)
    kept = None
    try:
        if kb_store.unknown_layout(incoming):
            raise SyncError(NEWER)
        kept = _keep_local(keep)
        kb_store.restore_from(incoming)
    except kb_store.KBError:
        if kept is not None:
            kept.unlink(missing_ok=True)
        raise SyncError("Friday couldn't restore the memory on this PC. Nothing was changed.") from None
    finally:
        incoming.unlink(missing_ok=True)
    _apply_settings(values)
    return kept


# ---------------------------------------------------------------------------
# Roles: turn on, take over, new passphrase, off
# ---------------------------------------------------------------------------
def _become_primary(folder, passphrase, state):
    """Claims the next generation, checks that the claim won, and saves a copy of this PC's memory."""
    generation = max((c.generation for c in _names(folder, "claim")), default=0) + 1
    salt = sync_files.new_salt()
    blob = sync_files.seal("claim", settings.profile(), salt, sync_files.derive_key(passphrase, salt),
                           json.dumps({"name": state["name"]}).encode("utf-8"))
    _write_new(folder, "claim", generation, state["device"], blob)
    if _owner(_names(folder, "claim")).device != state["device"]:
        raise SyncError("Another PC took over at the same moment. Try again.")
    # Saved before the upload: if the upload fails, the next check uploads the copy instead of losing the claim.
    state.update(passphrase=passphrase, role="primary", digest=None, copy=None)
    state["names"][state["device"]] = state["name"]
    _save(state)
    kb_store.set_read_only(False)
    db, digest = _capture()
    _upload(folder, state, generation, db, digest)


def _join(folder, claims, passphrase, state, keep):
    """Makes this PC secondary: the passphrase must open the owner's claim, and the newest copy is restored."""
    _check(folder, claims, passphrase, state)
    newest = _newest(claims, _names(folder, "copy"))
    if newest is None:
        raise SyncError(NOT_YET)
    kept = _adopt(folder, newest, passphrase, keep)
    state.update(passphrase=passphrase, role="secondary", generation=newest.generation,
                 copy=sync_files.filename(newest), digest=None)
    _save(state)
    kb_store.set_read_only(True)
    return kept


@_guarded
def turn_on(passphrase, name):
    """Turns sync on for this PC. The first PC to do so owns the memory; a later one restores its copy and is
    secondary. Also re-joins a locked PC once the new passphrase is typed. Returns status()."""
    state = _load()
    if state is not None and state.get("role") != "locked":
        raise SyncError(ALREADY)
    _check_passphrase(passphrase)
    folder = _folder()
    fresh = state is None
    state = state or _new_state(name)
    claims = _names(folder, "claim")
    if not claims:
        if _names(folder, "copy"):
            raise SyncError(NOT_YET)
        _become_primary(folder, passphrase, state)
    else:
        _join(folder, claims, passphrase, state, keep=fresh)
    return status()


@_guarded
def make_primary(passphrase):
    """On a secondary PC: restores the newest copy, then claims the next generation and saves a copy. If anything
    fails before the claim, nothing changes. Returns status()."""
    state = _require_state()
    if state.get("role") == "primary":
        raise SyncError("This PC is already primary.")
    folder = _folder()
    claims = _names(folder, "claim")
    if not claims:
        raise SyncError(NOT_YET)
    _check(folder, claims, passphrase, state)
    newest = _newest(claims, _names(folder, "copy"))
    if newest is None:
        raise SyncError(NOT_YET)
    _adopt(folder, newest, passphrase, keep=False)
    _become_primary(folder, passphrase, state)
    return status()


@_guarded
def new_passphrase(passphrase, name=""):
    """Sets a new passphrase and makes this PC primary, with its memory as it is now (an empty memory on a PC with
    none). The old passphrase is not asked: other PCs then ask for the new one. Returns status()."""
    _check_passphrase(passphrase)
    folder = _folder()
    state = _load() or _new_state(name)
    _become_primary(folder, passphrase, state)
    return status()


@_guarded
def turn_off():
    """Turns sync off for this PC. Its memory stays as it is, and it can be changed again. Nothing in the folder is
    touched."""
    STATE.unlink(missing_ok=True)
    kb_store.set_read_only(False)


# ---------------------------------------------------------------------------
# The check every 15 minutes
# ---------------------------------------------------------------------------
def _demote(folder, claims, state):
    """Another PC owns the memory now. This PC keeps what it had not uploaded and is read-only at once; then it
    follows the owner, and says so once. The copy itself may come later (_refresh)."""
    _, digest = _capture()
    kept = _keep_local(digest != state.get("digest"))
    state.update(role="secondary", copy=None, digest=None)
    kb_store.set_read_only(True)
    try:
        _check(folder, claims, state["passphrase"], state)
        notice = DEMOTED
    except WrongPassphrase:
        state["role"] = "locked"
        notice = LOCKED
    _save(state)
    if notice == DEMOTED:
        try:
            _refresh(folder, claims, state)         # restores the owner's copy now if it has arrived
        except SyncError:
            pass                                    # otherwise the next check restores it
    return notice + (KEPT if kept else "")


def _refresh(folder, claims, state):
    """A secondary or locked PC: follows the owner's newest copy, or is locked when the passphrase no longer opens it."""
    try:
        _check(folder, claims, state["passphrase"], state)
    except WrongPassphrase:
        kb_store.set_read_only(True)
        if state.get("role") == "locked":
            return None                             # said once, when the lock began
        state["role"] = "locked"
        _save(state)
        return LOCKED
    newest = _newest(claims, _names(folder, "copy"))
    if newest is None or (state.get("role") == "secondary" and not _newer(newest, state.get("copy"))):
        return None
    _adopt(folder, newest, state["passphrase"], keep=False)
    state.update(role="secondary", generation=newest.generation, copy=sync_files.filename(newest), digest=None)
    _save(state)
    kb_store.set_read_only(True)
    return None


@_guarded
def tick(now=None):
    """One check. A primary uploads a copy only when the memory changed; any PC follows the owner. Returns a sentence
    to show, or None. Nothing changes when a file has not arrived or cannot be read; the next check tries again."""
    state = _load()
    if state is None:
        return None
    try:
        folder = _folder()
        claims = _names(folder, "claim")
        if not claims:
            return None
        if _owner(claims).device == state["device"]:
            db, digest = _capture()
            if state.get("role") == "primary" and digest == state.get("digest"):
                return None
            state["role"] = "primary"
            kb_store.set_read_only(False)
            _upload(folder, state, _owner(claims).generation, db, digest)
            return None
        if state.get("role") == "primary":
            return _demote(folder, claims, state)
        return _refresh(folder, claims, state)
    except kb_store.KBError:
        return MEMORY
    except SyncError as error:
        return str(error)


def apply_at_start():
    """Sets the memory's read-only switch from the saved role. Touches no folder."""
    try:
        state = _load()
    except SyncError:
        kb_store.set_read_only(True)            # unknown role: the memory is kept read-only until turned off
        log.warning("Sync settings unreadable; the memory is read-only")
        return
    kb_store.set_read_only(state is not None and state.get("role") in ("secondary", "locked"))


def _device_label(state, device):
    if device == state["device"]:
        return state["name"]
    return state.get("names", {}).get(device) or "another PC"


def status():
    """What Settings shows: whether sync is on, this PC's role, the newest copy and one sentence."""
    try:
        state = _load()
    except SyncError as error:
        return dict(EMPTY, message=str(error))
    try:
        folder = _folder()
        problem = ""
    except SyncError as error:
        folder = None
        problem = str(error)
    out = dict(EMPTY, on=state is not None, folder_ok=folder is not None)
    if state is not None:
        out.update(role=state.get("role"), name=state["name"])
    if folder is None:
        out["message"] = problem
        return out
    try:
        claims, copies = _names(folder, "claim"), _names(folder, "copy")
    except SyncError as error:
        out["message"] = str(error)
        return out
    out["has_claim"] = bool(claims)
    if state is None:
        out["message"] = OFF
        return out
    newest = _newest(claims, copies)
    if newest is not None:
        out["last_saved"] = {"device": _device_label(state, newest.device),
                             "at": datetime.fromtimestamp(newest.at_ms / 1000).strftime("%d %b %Y, %H:%M")}
    out["message"] = {"primary": PRIMARY, "secondary": SECONDARY, "locked": LOCKED}.get(state.get("role"), OFF)
    if state.get("role") == "secondary" and (kb_store.PATH.parent / kb_store.UNSENT).exists():
        out["message"] += KEPT
    return out
