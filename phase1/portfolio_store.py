"""Friday's portfolio store: the companies the user confirmed and the id of its quote sheet. Standard library only.

- The file is data\\portfolio.bin, encrypted with Windows DPAPI for the current user (google_auth.protect).
- A damaged or unreadable file raises StoreError and is never overwritten.
- Writes go to a temporary file first, then replace the real one.
"""

import json
import os

import google_auth
from instruments import Instrument

FILE = google_auth.DATA / "portfolio.bin"   # read at call time; tests point it at a temporary folder
VERSION = 1
SHEET_TITLE = "Friday quotes"


class StoreError(Exception):
    """Its message is safe to show: the file could not be read or written. The file is left as it was."""


def _empty():
    return {"version": VERSION, "sheet_id": "", "instruments": {}}


def load():
    """The stored data, or an empty store when there is no file yet."""
    if not FILE.exists():
        return _empty()
    try:
        data = json.loads(google_auth.unprotect(FILE.read_bytes()).decode("utf-8"))
    except (OSError, ValueError, google_auth.GoogleError) as error:
        raise StoreError("Friday couldn't read its portfolio file, so it was left as it is.") from error
    if not isinstance(data, dict) or not isinstance(data.get("instruments"), dict):
        raise StoreError("Friday couldn't read its portfolio file, so it was left as it is.")
    data.setdefault("sheet_id", "")
    return data


def save(data):
    """Encrypts and writes the whole store: a temporary file first, then replaces the real one."""
    try:
        payload = google_auth.protect(json.dumps(data).encode("utf-8"))
        FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary = FILE.with_name(FILE.name + ".tmp")
        temporary.write_bytes(payload)
        os.replace(temporary, FILE)
    except (OSError, google_auth.GoogleError) as error:
        raise StoreError("Friday couldn't save its portfolio file.") from error


def known():
    """Every confirmed company, in the order they were confirmed."""
    return [Instrument(isin=fields.get("isin", ""), symbol=symbol, name=fields.get("name", ""),
                       etf=bool(fields.get("etf", False)))
            for symbol, fields in load()["instruments"].items()]


def confirm(item):
    """Keeps a company the user confirmed. Confirming the same symbol again replaces its entry."""
    data = load()
    data["instruments"][item.symbol] = {"isin": item.isin, "name": item.name, "etf": item.etf}
    save(data)


def sheet_id():
    """The id of Friday's quote sheet. It is created the first time, then kept."""
    data = load()
    if not data["sheet_id"]:
        data["sheet_id"] = google_auth.sheet_create(SHEET_TITLE)
        save(data)
    return data["sheet_id"]
