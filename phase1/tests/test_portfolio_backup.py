"""The portfolio backup in Drive: backup() never overwrites a newer remote copy, and restore() brings back the holdings.
Google is a FakeGoogle; the portfolio file is a temporary one (conftest)."""

import json

import pytest

import google_auth
import google_fakes
import portfolio_backup
import portfolio_store
from instruments import Instrument

BEL = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")


def _drive(fake, files=(), read=None):
    """Answers the Drive find (GET .../files?q=...) with `files`, and a read of a file id with `read`."""
    def answer(method, url, headers, body):
        if method == "GET" and "alt=media" in url:
            return google_fakes.json_reply(read)
        if method == "GET":
            return google_fakes.json_reply({"files": list(files)})
        return google_fakes.json_reply({"id": "made_1"})
    fake.route(google_auth.DRIVE_URL, answer)
    fake.route(google_auth.DRIVE_UPLOAD_URL, answer)


def _writes(fake):
    """The Drive uploads and updates only (the token refresh is a POST too, and is not a write here)."""
    return [c for c in fake.calls if c[0] in ("POST", "PATCH") and c[1].startswith(google_auth.DRIVE_UPLOAD_URL)]


def test_first_backup_creates_the_file(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    _drive(fake)
    portfolio_store.set_holding(BEL, "1234", "50", "Broker")
    status, message = portfolio_backup.backup()
    assert status == "saved"
    assert [c[0] for c in _writes(fake)] == ["POST"]
    assert portfolio_store.backup_revision() == portfolio_store.revision() == 1
    assert message


def test_next_backup_updates_it(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    portfolio_store.set_holding(BEL, "1234", "50", "Broker")
    portfolio_store.mark_backed_up(portfolio_store.revision())
    portfolio_store.set_holding(BEL, "1234", "60", "Broker")
    _drive(fake, files=[{"id": "f1", "appProperties": {"revision": "1"}}])
    status, _message = portfolio_backup.backup()
    assert status == "saved"
    writes = _writes(fake)
    assert [c[0] for c in writes] == ["PATCH"]
    assert "/f1" in writes[0][1]
    assert portfolio_store.backup_revision() == 2


def test_newer_remote_is_never_written(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    portfolio_store.set_holding(BEL, "1234", "50", "Broker")   # local file lost and rebuilt: backup_revision is 0
    _drive(fake, files=[{"id": "f1", "appProperties": {"revision": "7"}}])
    status, message = portfolio_backup.backup()
    assert status == "newer"
    assert _writes(fake) == []
    assert portfolio_store.backup_revision() == 0
    assert "Drive" in message


def test_failure_is_returned_not_raised(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    portfolio_store.set_holding(BEL, "1234", "50", "Broker")
    fake.route(google_auth.DRIVE_URL, lambda m, u, h, b: google_fakes.json_reply({"error": {}}, status=500))
    status, message = portfolio_backup.backup()
    assert status == "failed"
    assert message
    assert portfolio_store.backup_revision() == 0


def test_restore_brings_back_holdings(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    portfolio_store.set_holding(BEL, "1234", "50", "Broker")
    stored = json.loads(json.dumps(portfolio_store.export()))
    portfolio_store.FILE.unlink()                              # the local file is lost
    _drive(fake, files=[{"id": "f1", "appProperties": {"revision": "1"}}], read=stored)
    assert portfolio_backup.restore() == 1
    assert [h.symbol for h in portfolio_store.holdings()] == ["NSE:BEL"]
    assert portfolio_store.backup_revision() == 1


def test_restore_without_a_backup_is_an_error(monkeypatch):
    fake = google_fakes.install(monkeypatch)
    google_fakes.connect()
    _drive(fake)                                               # Drive has no file with this name
    with pytest.raises(portfolio_store.StoreError):
        portfolio_backup.restore()
    assert portfolio_store.holdings() == []
