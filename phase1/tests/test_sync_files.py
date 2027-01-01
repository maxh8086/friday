"""
Tests for phase1/sync_files.py: the encrypted copy format, the file names and the OneDrive folder. Every folder here
is temporary and every name is made up. No OneDrive folder is read, and no key is derived from a real passphrase.
"""

import json

import pytest

import sync_files

PASSPHRASE = "correct horse battery"
SECRET = b"Asha likes tea"


def _key(salt):
    return sync_files.derive_key(PASSPHRASE, salt)


def test_seal_round_trip():
    salt = sync_files.new_salt()
    blob = sync_files.seal("copy", "personal", salt, _key(salt), b"memory bytes")
    assert sync_files.open_sealed(blob, "copy", "personal", _key(salt)) == b"memory bytes"


def test_wrong_key_is_bad_file():
    salt = sync_files.new_salt()
    blob = sync_files.seal("copy", "personal", salt, _key(salt), b"memory bytes")
    wrong = sync_files.derive_key("another passphrase", salt)
    with pytest.raises(sync_files.BadFile):
        sync_files.open_sealed(blob, "copy", "personal", wrong)


def test_truncated_file_is_bad_file():
    salt = sync_files.new_salt()
    blob = sync_files.seal("copy", "personal", salt, _key(salt), b"memory bytes")
    for cut in (5, len(blob) // 2, len(blob) - 1):
        with pytest.raises(sync_files.BadFile):
            sync_files.open_sealed(blob[:cut], "copy", "personal", _key(salt))


def test_changed_header_is_bad_file():
    salt = sync_files.new_salt()
    blob = sync_files.seal("copy", "personal", salt, _key(salt), b"memory bytes")
    head = sync_files.header(blob)
    other_salt = sync_files.new_salt()
    head["salt"] = other_salt.hex()
    line = json.dumps(head, sort_keys=True, separators=(",", ":")).encode()
    tampered = blob.split(b"\n", 1)[0] + b"\n" + line + b"\n" + blob.split(b"\n", 2)[2]
    with pytest.raises(sync_files.BadFile):
        sync_files.open_sealed(tampered, "copy", "personal", _key(salt))


def test_other_profile_refused():
    salt = sync_files.new_salt()
    blob = sync_files.seal("copy", "work", salt, _key(salt), b"memory bytes")
    with pytest.raises(sync_files.OtherProfile):
        sync_files.open_sealed(blob, "copy", "personal", _key(salt))


def test_other_kind_refused():
    salt = sync_files.new_salt()
    blob = sync_files.seal("claim", "personal", salt, _key(salt), b"{}")
    with pytest.raises(sync_files.BadFile):
        sync_files.open_sealed(blob, "copy", "personal", _key(salt))


def test_no_plain_text_in_sealed_file():
    salt = sync_files.new_salt()
    blob = sync_files.seal("copy", "personal", salt, _key(salt), SECRET)
    assert SECRET not in blob
    assert blob.startswith(b"FRIDAYSYNC1\n")


def test_names_round_trip_and_foreign_names_ignored(tmp_path):
    name = sync_files.Name("claim", 1, 1767225600000, "a1b2c3d4e5f6")
    text = sync_files.filename(name)
    assert text == "claim-000001-1767225600000-a1b2c3d4e5f6.fsy"
    assert sync_files.parse(text) == name
    copy = sync_files.Name("copy", 3, 1767229200000, "0f0e0d0c0b0a")
    assert sync_files.parse(sync_files.filename(copy)) == copy

    # OneDrive adds the PC's name to a conflict copy; such names, and any other file, are not ours.
    assert sync_files.parse("claim-000001-1767225600000-a1b2c3d4e5f6 (DESKTOP-PC).fsy") is None
    assert sync_files.parse("notes.txt") is None

    folder = sync_files.Folder(tmp_path / "Friday sync")
    assert folder.list() == []            # a missing folder is empty, not an error
    folder.path.mkdir()
    (folder.path / text).write_bytes(b"x")
    (folder.path / "claim-000001-1767225600000-a1b2c3d4e5f6 (DESKTOP-PC).fsy").write_bytes(b"x")
    (folder.path / "readme.txt").write_bytes(b"x")
    assert folder.list() == [name]


def test_folder_write_never_overwrites_and_delete_removes(tmp_path):
    folder = sync_files.Folder(tmp_path / "Friday sync")
    name = sync_files.Name("copy", 1, 1767225600000, "a1b2c3d4e5f6")
    folder.write(name, b"first")
    assert folder.read(name) == b"first"
    with pytest.raises(sync_files.SyncError):
        folder.write(name, b"second")
    assert folder.read(name) == b"first"
    folder.delete(name)
    assert folder.list() == []


def test_onedrive_folder_follows_the_profile(tmp_path):
    consumer = tmp_path / "OneDrive - Personal"
    commercial = tmp_path / "OneDrive - Contoso"
    consumer.mkdir()
    commercial.mkdir()
    both = {"OneDriveConsumer": str(consumer), "OneDriveCommercial": str(commercial)}
    assert sync_files.onedrive_folder("personal", both) == consumer / "Friday sync"
    assert sync_files.onedrive_folder("work", both) == commercial / "Friday sync"

    # A plain OneDrive folder is never used, and a missing or empty profile gets nothing.
    assert sync_files.onedrive_folder("personal", {"OneDrive": str(consumer)}) is None
    assert sync_files.onedrive_folder("", both) is None
    assert sync_files.onedrive_folder("personal", {"OneDriveConsumer": str(tmp_path / "missing")}) is None
    assert sync_files.onedrive_folder("work", {"OneDriveConsumer": str(consumer)}) is None
