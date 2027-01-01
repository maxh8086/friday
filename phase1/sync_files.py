"""
Friday's sync files (memory on another PC): the encrypted copy format, the file names and the sync folder in
OneDrive. No network: the folder is an ordinary folder that OneDrive's app keeps in step.

A file is a magic line, one JSON header line (the kind, the profile, the salt and the nonce) and the AES-GCM
ciphertext. The header is the authenticated data, so a changed header fails like a wrong passphrase. The key comes
from the passphrase with scrypt (derive_key). Nothing here logs a passphrase, a key or the file's contents.

Folder(path) lists, reads, writes and deletes the files. A write goes to a temporary name first and never replaces
an existing file. Any OSError becomes SyncError, whose message is safe to show the user.
"""

import base64
import hashlib
import json
import os
import re
from collections import namedtuple
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

MAGIC = b"FRIDAYSYNC1\n"
FORMAT = 1
FOLDER_NAME = "Friday sync"
PROFILE_VARIABLES = {"personal": "OneDriveConsumer", "work": "OneDriveCommercial"}
NAME_PATTERN = re.compile(r"(claim|copy)-(\d{6,})-(\d{13})-([0-9a-f]{12})\.fsy")

Name = namedtuple("Name", "kind generation at_ms device")


class SyncError(Exception):
    """A sync step failed. The message is a sentence the user can read."""


class BadFile(SyncError):
    """A sync file cannot be read: damaged, not ours, or the passphrase is wrong."""


class OtherProfile(SyncError):
    """A sync file belongs to the other profile (Work or Personal) and is refused."""


def new_salt() -> bytes:
    return os.urandom(16)


def derive_key(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=2 ** 15, r=8, p=1,
                          maxmem=64 * 1024 * 1024, dklen=32)


def seal(kind: str, profile: str, salt: bytes, key: bytes, payload: bytes) -> bytes:
    nonce = os.urandom(12)
    head = json.dumps({"format": FORMAT, "kind": kind, "profile": profile,
                       "salt": base64.b64encode(salt).decode(), "nonce": base64.b64encode(nonce).decode()},
                      sort_keys=True, separators=(",", ":")).encode("ascii")
    return MAGIC + head + b"\n" + AESGCM(key).encrypt(nonce, payload, head)


def header(blob: bytes) -> dict:
    """The header of a sync file, without the passphrase. Raises BadFile when the start is not a Friday file."""
    if not blob.startswith(MAGIC):
        raise BadFile("This file is not a Friday sync file.")
    line, sep, _ = blob[len(MAGIC):].partition(b"\n")
    try:
        head = json.loads(line.decode("ascii"))
        if not sep or head["format"] != FORMAT or not all(k in head for k in ("kind", "profile", "salt", "nonce")):
            raise ValueError("incomplete header")
        return head
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        raise BadFile("This Friday sync file is damaged.") from None


def open_sealed(blob: bytes, kind: str, profile: str, key: bytes) -> bytes:
    head = header(blob)
    if head["profile"] != profile:
        raise OtherProfile("This copy belongs to the other profile, so Friday won't use it.")
    if head["kind"] != kind:
        raise BadFile("This Friday sync file is not the kind Friday expected.")
    line = blob[len(MAGIC):].split(b"\n", 1)[0]
    try:
        nonce = base64.b64decode(head["nonce"], validate=True)
        return AESGCM(key).decrypt(nonce, blob[len(MAGIC) + len(line) + 1:], line)
    except (InvalidTag, ValueError, TypeError):
        raise BadFile("Friday couldn't open this copy. Check the passphrase, or wait for the file to finish "
                      "syncing.") from None


def filename(name: Name) -> str:
    return f"{name.kind}-{name.generation:06d}-{name.at_ms:013d}-{name.device}.fsy"


def parse(text: str):
    """The Name for a Friday sync file name, or None for any other file (a conflict copy is one of those)."""
    match = NAME_PATTERN.fullmatch(text)
    if not match:
        return None
    kind, generation, at_ms, device = match.groups()
    return Name(kind, int(generation), int(at_ms), device)


def onedrive_folder(profile: str, env=os.environ):
    """The Friday sync folder inside this profile's OneDrive, or None when that OneDrive is not there."""
    variable = PROFILE_VARIABLES.get(profile)
    base = env.get(variable, "") if variable else ""
    if not base or not Path(base).is_dir():
        return None
    return Path(base) / FOLDER_NAME


class Folder:
    """The sync folder. Files are named by filename(); anything else in the folder is left alone."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def list(self):
        if not self.path.is_dir():
            return []
        try:
            entries = os.listdir(self.path)
        except OSError:
            raise SyncError("Friday couldn't look in the sync folder. It will try again later.") from None
        return [parsed for parsed in (parse(text) for text in entries) if parsed is not None]

    def read(self, name: Name) -> bytes:
        try:
            return (self.path / filename(name)).read_bytes()
        except OSError:
            raise SyncError("Friday couldn't read a file in the sync folder. It will try again later.") from None

    def write(self, name: Name, data: bytes):
        target = self.path / filename(name)
        temporary = self.path / ("." + filename(name) + ".tmp")
        try:
            self.path.mkdir(parents=True, exist_ok=True)
            temporary.write_bytes(data)
            os.rename(temporary, target)        # Windows refuses when the name is taken: an existing file is never replaced
        except FileExistsError:
            raise SyncError("A sync file with that name already exists. Friday won't overwrite it.") from None
        except OSError:
            raise SyncError("Friday couldn't write to the sync folder. It will try again later.") from None
        finally:
            temporary.unlink(missing_ok=True)

    def delete(self, name: Name):
        try:
            (self.path / filename(name)).unlink(missing_ok=True)
        except OSError:
            raise SyncError("Friday couldn't remove an old file from the sync folder.") from None
