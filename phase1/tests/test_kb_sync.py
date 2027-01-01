"""
Tests for phase1/kb_sync.py: roles, claims, encrypted copies and restore, with two temporary "PCs" sharing one
temporary OneDrive folder. Made-up memory only. DPAPI is replaced by a reversible fake, as in the other tests, and no
test reads the real OneDrive folder or the real data folder.
"""

import json
import sqlite3
import threading
from datetime import datetime

import pytest

import google_auth
import kb_store
import kb_sync
import settings
import sync_files
from kb_store import KBError
from sync_files import Name, SyncError

PASS = "moss garden 2027"
NEW = "river stone 2028"
DAY_MS = 86400000
T0 = 1_767_000_000.0


def _xor(raw):
    return bytes(b ^ 0x5A for b in raw)


@pytest.fixture(autouse=True)
def fake_dpapi(monkeypatch):
    monkeypatch.setattr(google_auth, "protect", _xor)
    monkeypatch.setattr(google_auth, "unprotect", _xor)
    yield
    kb_store.set_read_only(False)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """The shared sync folder: the Personal OneDrive of this test, under a temporary root."""
    root = tmp_path / "OneDrive"
    root.mkdir()
    monkeypatch.setenv("OneDriveConsumer", str(root))
    return root / sync_files.FOLDER_NAME


@pytest.fixture
def machines(tmp_path, monkeypatch, folder):
    """at(name) switches to a PC: its own memory, sync state and preferences. It starts Friday the way a restart does."""
    def at(name):
        root = tmp_path / name
        root.mkdir(parents=True, exist_ok=True)
        prefs = root / "preferences.json"
        if not prefs.exists():
            prefs.write_text(json.dumps({"profile": "personal"}), encoding="utf-8")
        monkeypatch.setattr(kb_store, "PATH", root / "memory.db")
        monkeypatch.setattr(kb_sync, "STATE", root / "sync.bin")
        monkeypatch.setattr(settings, "PREFERENCES_FILE", prefs)
        kb_sync.apply_at_start()
        return name
    return at


def remember(name, obj):
    parsed = {"subject": {"name": name, "type": "Person", "other_names": []}, "link": "helps_with",
              "object": {"name": obj, "type": "Project", "other_names": []}}
    return kb_store.remember(parsed, f"{name} helps with {obj}.", now=T0)


def notes(path):
    conn = sqlite3.connect(path)
    try:
        return " ".join(row[0] for row in conn.execute("SELECT note FROM link"))
    finally:
        conn.close()


def files(folder):
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def claims_of(folder):
    return sync_files.Folder(folder).list()


def kinds(folder, kind):
    return [n for n in claims_of(folder) if n.kind == kind]


def test_first_pc_writes_generation_1_and_a_copy(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    names = files(folder)
    assert any(n.startswith("claim-000001-") for n in names)
    assert any(n.startswith("copy-000001-") for n in names)
    status = kb_sync.status()
    assert status["on"] is True and status["role"] == "primary"
    assert kb_store.read_only() is False


def test_second_pc_becomes_secondary_and_keeps_unsent(machines, folder):
    machines("desk")
    remember("Kavya", "SVM project")
    kb_sync.turn_on(PASS, "Desk")

    machines("laptop")
    remember("Ravi", "Tea project")
    kb_sync.turn_on(PASS, "Laptop")
    assert kb_sync.status()["role"] == "secondary"
    assert kb_store.read_only() is True
    assert [f.subject for f in kb_store.search("Kavya")] == ["Kavya"]
    assert kb_store.search("Ravi") == []
    assert "Ravi helps with Tea project." in notes(kb_store.PATH.parent / "memory.db.unsent")
    assert "memory.db.unsent" in kb_sync.status()["message"]


def test_wrong_passphrase_changes_nothing(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    machines("laptop")
    remember("Ravi", "Tea project")
    with pytest.raises(SyncError):
        kb_sync.turn_on("wrong passphrase 1", "Laptop")
    assert kb_sync.status()["on"] is False
    assert kb_store.search("Ravi") != []
    assert not (kb_store.PATH.parent / "memory.db.unsent").exists()
    assert kb_store.read_only() is False


def test_short_passphrase_refused(machines, folder):
    machines("desk")
    with pytest.raises(SyncError):
        kb_sync.turn_on("short", "Desk")
    assert files(folder) == []                      # nothing is written to the folder
    assert kb_sync.status()["on"] is False


def test_secondary_pulls_newer_copy_only(machines, folder):
    machines("desk")
    remember("Kavya", "SVM project")
    kb_sync.turn_on(PASS, "Desk")
    machines("laptop")
    kb_sync.turn_on(PASS, "Laptop")

    machines("desk")
    remember("Ivy", "Garden project")
    assert kb_sync.tick() is None
    copies_after_upload = files(folder)

    machines("laptop")
    kb_sync.tick()
    assert kb_store.search("Ivy") != []             # the newer copy came down

    # A second check with nothing newer leaves this PC's memory alone, even when it was changed locally.
    with sqlite3.connect(kb_store.PATH) as conn:
        conn.execute("INSERT INTO meta (key, value) VALUES ('marker', 'laptop-only')")
    kb_sync.tick()
    with sqlite3.connect(kb_store.PATH) as conn:
        assert conn.execute("SELECT value FROM meta WHERE key = 'marker'").fetchone() == ("laptop-only",)

    machines("desk")
    assert kb_sync.tick() is None
    assert files(folder) == copies_after_upload     # unchanged memory: no new copy


def test_primary_uploads_only_when_changed(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    before = files(folder)
    kb_sync.tick()
    assert files(folder) == before                  # nothing changed, nothing uploaded
    first = kinds(folder, "copy")[0]
    remember("Kavya", "SVM project")
    kb_sync.tick()
    assert kinds(folder, "copy")[-1] != first    # a new copy; today's older one is not kept (newest only)
    assert len(kinds(folder, "copy")) == 1


def test_settings_travel(machines, folder):
    machines("desk")
    settings._save_preference(settings.SPEED_KEY, 1.5)
    settings._save_preference(settings.VOICE_KEY, "bm_george")
    settings._save_preference(settings.ENGINE_KEY, "claude")     # not synced: stays on each PC
    kb_sync.turn_on(PASS, "Desk")
    machines("laptop")
    kb_sync.turn_on(PASS, "Laptop")
    assert settings.local_voice() == "bm_george"
    assert settings.speech_speed() == 1.5
    assert settings._read_preferences().get(settings.ENGINE_KEY) is None


def test_take_over_adds_next_generation(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    machines("laptop")
    kb_sync.turn_on(PASS, "Laptop")
    kb_sync.make_primary(PASS)
    assert kb_sync.status()["role"] == "primary"
    assert max(n.generation for n in kinds(folder, "claim")) == 2
    machines("desk")
    kb_sync.tick()
    assert kb_sync.status()["role"] == "secondary"


def test_old_primary_demotes_before_upload_and_keeps_unsent(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    machines("laptop")
    kb_sync.turn_on(PASS, "Laptop")
    kb_sync.make_primary(PASS)

    machines("desk")
    remember("Wrong", "Old project")                # a change the desk never uploaded
    before = files(folder)
    notice = kb_sync.tick()
    assert notice and "memory.db.unsent" in notice
    assert files(folder) == before                  # the desk did not upload its change
    assert kb_sync.status()["role"] == "secondary"
    assert kb_store.search("Wrong") == []
    assert "Wrong helps with Old project." in notes(kb_store.PATH.parent / "memory.db.unsent")


def test_take_over_fails_cleanly_when_copy_unreadable(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    machines("laptop")
    kb_sync.turn_on(PASS, "Laptop")
    copy = kinds(folder, "copy")[0]
    (folder / sync_files.filename(copy)).write_bytes(b"half a file")
    claims_before = files(folder)
    with pytest.raises(SyncError):
        kb_sync.make_primary(PASS)
    assert kb_sync.status()["role"] == "secondary"
    assert files(folder) == claims_before           # no claim was added


def test_new_passphrase_locks_other_pc_until_typed(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    machines("laptop")
    kb_sync.turn_on(PASS, "Laptop")
    machines("desk")
    kb_sync.new_passphrase(NEW, "Desk")
    machines("laptop")
    assert kb_sync.tick() == kb_sync.LOCKED
    assert kb_sync.tick() is None                   # reported once, not on every check
    status = kb_sync.status()
    assert status["role"] == "locked"
    assert kb_store.read_only() is True
    kb_sync.turn_on(NEW, "Laptop")                  # typing the new passphrase unlocks it
    assert kb_sync.status()["role"] == "secondary"


def test_new_passphrase_on_empty_pc_starts_fresh(machines, folder):
    machines("laptop")
    kb_sync.new_passphrase(NEW, "Laptop")
    assert kb_sync.status()["role"] == "primary"
    assert len(kinds(folder, "copy")) == 1          # an empty memory is uploaded too
    machines("desk")
    kb_sync.turn_on(NEW, "Desk")
    assert kb_sync.status()["role"] == "secondary"
    assert not (kb_store.PATH.parent / "memory.db.unsent").exists()


def test_newer_layout_refused_with_update_message(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    with sqlite3.connect(kb_store.PATH) as conn:
        conn.execute("CREATE TABLE future_thing (id INTEGER)")
    kb_sync.tick()                                  # the desk now uploads the newer layout
    machines("laptop")
    remember("Ravi", "Tea project")
    with pytest.raises(SyncError, match="newer Friday"):
        kb_sync.turn_on(PASS, "Laptop")
    assert kb_sync.status()["on"] is False
    assert kb_store.search("Ravi") != []


def test_same_generation_earlier_claim_wins(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    first = kinds(folder, "claim")[0]
    salt = sync_files.new_salt()
    later = Name("claim", 1, first.at_ms + 10_000, "ffffffffffff")
    blob = sync_files.seal("claim", "personal", salt, sync_files.derive_key(PASS, salt),
                           json.dumps({"name": "Late PC"}).encode())
    sync_files.Folder(folder).write(later, blob)
    kb_sync.tick()
    assert kb_sync.status()["role"] == "primary"    # the earlier claim still owns the memory
    machines("laptop")
    kb_sync.turn_on(PASS, "Laptop")
    assert kb_sync.status()["role"] == "secondary"


def test_losers_copy_is_ignored(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    first = kinds(folder, "claim")[0]
    salt = sync_files.new_salt()
    blob = sync_files.seal("claim", "personal", salt, sync_files.derive_key(PASS, salt),
                           json.dumps({"name": "Late PC"}).encode())
    sync_files.Folder(folder).write(Name("claim", 1, first.at_ms + 10_000, "ffffffffffff"), blob)
    sync_files.Folder(folder).write(Name("copy", 1, first.at_ms + 20_000, "ffffffffffff"), b"not a copy")
    machines("laptop")
    kb_sync.turn_on(PASS, "Laptop")                 # the losing PC's copy is never opened, so this works
    assert kb_sync.status()["role"] == "secondary"


def test_half_synced_newest_copy_changes_nothing(machines, folder):
    machines("desk")
    remember("Kavya", "SVM project")
    kb_sync.turn_on(PASS, "Desk")
    for copy in kinds(folder, "copy"):
        (folder / sync_files.filename(copy)).unlink()   # OneDrive has the claim but not the copy yet
    machines("laptop")
    remember("Ravi", "Tea project")
    with pytest.raises(SyncError):
        kb_sync.turn_on(PASS, "Laptop")
    assert kb_sync.status()["on"] is False
    assert kb_store.search("Ravi") != []


def test_no_onedrive_cannot_turn_on(machines, folder, monkeypatch):
    machines("desk")
    monkeypatch.delenv("OneDriveConsumer")
    status = kb_sync.status()
    assert status["folder_ok"] is False and "OneDrive" in status["message"]
    with pytest.raises(SyncError, match="OneDrive"):
        kb_sync.turn_on(PASS, "Desk")
    assert kb_sync.status()["on"] is False


def test_work_pc_uses_only_the_work_folder(machines, tmp_path, monkeypatch):
    consumer = tmp_path / "Personal OneDrive"
    commercial = tmp_path / "Work OneDrive"
    consumer.mkdir()
    commercial.mkdir()
    monkeypatch.setenv("OneDriveConsumer", str(consumer))
    machines("office")
    settings._save_preference(settings.PROFILE_KEY, "work")
    with pytest.raises(SyncError):
        kb_sync.turn_on(PASS, "Office")             # only the personal OneDrive exists: a work PC will not use it
    assert not (consumer / sync_files.FOLDER_NAME).exists()
    monkeypatch.setenv("OneDriveCommercial", str(commercial))
    kb_sync.turn_on(PASS, "Office")
    assert (commercial / sync_files.FOLDER_NAME).is_dir()
    assert not (consumer / sync_files.FOLDER_NAME).exists()


def test_no_profile_cannot_turn_on(machines, folder):
    machines("desk")
    settings._save_preference(settings.PROFILE_KEY, "")
    with pytest.raises(SyncError, match="Work or Personal"):
        kb_sync.turn_on(PASS, "Desk")
    assert files(folder) == []


def test_copy_from_other_profile_refused(machines, folder, monkeypatch):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    machines("office")
    settings._save_preference(settings.PROFILE_KEY, "work")
    monkeypatch.setenv("OneDriveCommercial", str(folder.parent))   # the same folder, but a work profile
    with pytest.raises(SyncError):
        kb_sync.turn_on(PASS, "Office")
    assert kb_sync.status()["on"] is False


def test_no_readable_text_in_folder(machines, folder):
    machines("desk")
    remember("Asha", "tea garden")
    kb_sync.turn_on(PASS, "Hall Desk")
    assert files(folder)
    for path in folder.iterdir():
        data = path.read_bytes()
        for secret in (b"Asha", b"tea garden", b"Hall Desk", PASS.encode()):
            assert secret not in data, path.name


def test_retention_keeps_newest_and_seven_days():
    today = 20_000
    copies = [Name("copy", 1, today * DAY_MS + 5, "aaaaaaaaaaaa"),      # today, newest
              Name("copy", 1, today * DAY_MS + 1, "bbbbbbbbbbbb"),      # today, older: deleted
              Name("copy", 1, (today - 1) * DAY_MS + 9, "cccccccccccc"),  # last of yesterday: kept
              Name("copy", 1, (today - 1) * DAY_MS + 2, "dddddddddddd"),  # earlier yesterday: deleted
              Name("copy", 1, (today - 7) * DAY_MS + 3, "eeeeeeeeeeee"),  # 7 days back: kept
              Name("copy", 1, (today - 8) * DAY_MS + 3, "ffffffffffff")]  # 8 days back: deleted
    doomed = kb_sync._copies_to_delete(copies, today * DAY_MS + 100)
    assert {n.device for n in doomed} == {"bbbbbbbbbbbb", "dddddddddddd", "ffffffffffff"}


def test_retention_never_deletes_foreign_files(folder):
    today = 20_000
    store = sync_files.Folder(folder)
    for n in range(3):
        store.write(Name("copy", 1, today * DAY_MS + n, "aaaaaaaaaaaa"), b"x")
    store.write(Name("claim", 1, today * DAY_MS, "aaaaaaaaaaaa"), b"x")
    (folder / "notes.txt").write_bytes(b"kept")
    (folder / "claim-000001-1767225600000-a1b2c3d4e5f6 (DESKTOP-PC).fsy").write_bytes(b"conflict")
    kb_sync._prune(store, today * DAY_MS + 100, 1)
    remaining = files(folder)
    assert "notes.txt" in remaining
    assert "claim-000001-1767225600000-a1b2c3d4e5f6 (DESKTOP-PC).fsy" in remaining
    assert len(kinds(folder, "copy")) == 1
    assert len(kinds(folder, "claim")) == 1


def test_status_names_the_newest_copy_without_the_passphrase_in_it(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Hall Desk")
    status = kb_sync.status()
    assert status["name"] == "Hall Desk"
    assert status["last_saved"]["device"] == "Hall Desk"
    assert status["last_saved"]["at"] == datetime.fromtimestamp(kinds(folder, "copy")[0].at_ms / 1000).strftime(
        "%d %b %Y, %H:%M")
    assert PASS not in json.dumps(status)


def test_failed_first_upload_is_retried_by_the_next_tick(machines, folder, monkeypatch):
    machines("desk")
    real_write = sync_files.Folder.write
    failed = []

    def flaky(self, name, data):
        if name.kind == "copy" and not failed:
            failed.append(name)
            raise SyncError("Friday couldn't write to the sync folder. It will try again later.")
        return real_write(self, name, data)

    monkeypatch.setattr(sync_files.Folder, "write", flaky)
    with pytest.raises(SyncError):
        kb_sync.turn_on(PASS, "Desk")
    assert kb_sync.status()["role"] == "primary"    # the claim won, so the state is saved before the upload
    assert kinds(folder, "copy") == []
    assert kb_sync.tick() is None
    assert len(kinds(folder, "copy")) == 1


def test_memory_errors_become_sentences(machines, folder, monkeypatch):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")

    def broken(*args, **kwargs):
        raise kb_store.KBError("the memory database failed")

    monkeypatch.setattr(kb_store, "snapshot", broken)
    notice = kb_sync.tick()
    assert notice and "Friday couldn't use its memory" in notice
    assert isinstance(kb_sync.status(), dict)
    machines("laptop")
    with pytest.raises(SyncError):
        kb_sync.new_passphrase(NEW, "Laptop")


def test_older_generation_copy_is_never_restored(machines, folder):
    machines("desk")
    remember("Kavya", "SVM project")
    kb_sync.turn_on(PASS, "Desk")
    old = [(c, (folder / sync_files.filename(c)).read_bytes()) for c in kinds(folder, "copy")]
    machines("laptop")
    kb_sync.turn_on(PASS, "Laptop")
    kb_sync.make_primary(PASS)                      # generation 2; its retention removes generation 1's copy
    for copy in kinds(folder, "copy"):
        if copy.generation == 2:
            (folder / sync_files.filename(copy)).unlink()   # the owner's copy has not arrived
    for name, data in old:                          # generation 1's copy is still there
        sync_files.Folder(folder).write(name, data)
    machines("tower")
    with pytest.raises(SyncError, match="finished syncing"):
        kb_sync.turn_on(PASS, "Tower")              # generation 1's copy is not restored over it
    assert kb_sync.status()["on"] is False
    assert kb_store.search("Kavya") == []


def test_demotion_is_read_only_before_the_new_copy_arrives(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    machines("laptop")
    kb_sync.turn_on(PASS, "Laptop")
    kb_sync.make_primary(PASS)
    for copy in kinds(folder, "copy"):
        if copy.generation == 2:
            (folder / sync_files.filename(copy)).unlink()
    machines("desk")
    remember("Wrong", "Old project")
    notice = kb_sync.tick()
    assert notice and "memory.db.unsent" in notice
    assert kb_store.read_only() is True
    assert kb_sync.status()["role"] == "secondary"
    assert kb_sync.tick() is None                   # said once
    assert len(list(kb_store.PATH.parent.glob("memory.db.unsent*"))) == 1


def test_losers_later_copy_never_deletes_the_winners(folder):
    store = sync_files.Folder(folder)
    today = 20_000
    store.write(Name("claim", 1, today * DAY_MS, "aaaaaaaaaaaa"), b"x")
    store.write(Name("claim", 1, today * DAY_MS + 1000, "bbbbbbbbbbbb"), b"x")       # the loser
    store.write(Name("copy", 1, today * DAY_MS + 1, "aaaaaaaaaaaa"), b"x")
    store.write(Name("copy", 1, today * DAY_MS + 2, "aaaaaaaaaaaa"), b"x")
    store.write(Name("copy", 1, today * DAY_MS + 5000, "bbbbbbbbbbbb"), b"x")        # the loser's later copy
    kb_sync._prune(store, today * DAY_MS + 100, 1)
    winners = [c.at_ms for c in kinds(folder, "copy") if c.device == "aaaaaaaaaaaa"]
    assert winners == [today * DAY_MS + 2]          # the winner's newest survives; its older same-day copy goes
    assert len([c for c in kinds(folder, "copy") if c.device == "bbbbbbbbbbbb"]) == 1


def test_newer_generation_copy_is_never_deleted(folder):
    store = sync_files.Folder(folder)
    today = 20_000
    store.write(Name("claim", 1, today * DAY_MS, "aaaaaaaaaaaa"), b"x")
    store.write(Name("claim", 2, today * DAY_MS + 1, "bbbbbbbbbbbb"), b"x")
    store.write(Name("copy", 1, today * DAY_MS + 1, "aaaaaaaaaaaa"), b"x")
    store.write(Name("copy", 2, today * DAY_MS + 2, "bbbbbbbbbbbb"), b"x")
    kb_sync._prune(store, today * DAY_MS + 100, 1)
    assert [c.generation for c in kinds(folder, "copy")] == [1, 2]


def test_tick_waits_for_the_lock(machines, folder):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")
    done = threading.Event()
    kb_sync._LOCK.acquire()
    try:
        worker = threading.Thread(target=lambda: (kb_sync.tick(), done.set()))
        worker.start()
        assert not done.wait(0.3)                   # the worker waits while another call holds the lock
    finally:
        kb_sync._LOCK.release()
    assert done.wait(10)
    worker.join()


def test_status_turns_a_folder_error_into_a_message(machines, folder, monkeypatch):
    machines("desk")
    kb_sync.turn_on(PASS, "Desk")

    def broken(self):
        raise SyncError("Friday couldn't look in the sync folder. It will try again later.")

    monkeypatch.setattr(sync_files.Folder, "list", broken)
    assert kb_sync.status()["message"].startswith("Friday couldn't look")
