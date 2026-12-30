"""The protected portfolio store: confirmed companies and the quote sheet's id. Tests never use the network or DPAPI
outside this Windows user's own temporary files."""

import pytest

import google_auth
import portfolio_store
from instruments import Instrument


def test_confirm_is_kept_and_encrypted():
    portfolio_store.confirm(Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited"))
    assert [i.symbol for i in portfolio_store.known()] == ["NSE:BEL"]
    assert b"BEL" not in portfolio_store.FILE.read_bytes()


def test_etf_flag_is_saved_and_restored():
    portfolio_store.confirm(Instrument("INE000000009", "NSE:LIQUIDBEES", "Nippon India ETF Liquid BeES", etf=True))
    restored = portfolio_store.known()
    assert restored == [Instrument("INE000000009", "NSE:LIQUIDBEES", "Nippon India ETF Liquid BeES", etf=True)]
    assert restored[0].etf is True


def test_damaged_file_is_an_error_and_is_not_overwritten():
    portfolio_store.FILE.parent.mkdir(parents=True, exist_ok=True)
    portfolio_store.FILE.write_bytes(b"junk")
    with pytest.raises(portfolio_store.StoreError):
        portfolio_store.load()
    assert portfolio_store.FILE.read_bytes() == b"junk"


def test_damaged_file_is_not_overwritten_by_confirm():
    portfolio_store.FILE.parent.mkdir(parents=True, exist_ok=True)
    portfolio_store.FILE.write_bytes(b"junk")
    with pytest.raises(portfolio_store.StoreError):
        portfolio_store.confirm(Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited"))
    assert portfolio_store.FILE.read_bytes() == b"junk"


def test_missing_file_loads_as_empty():
    assert portfolio_store.load() == {"version": 1, "sheet_id": "", "instruments": {}}
    assert portfolio_store.known() == []


def test_sheet_is_created_once(monkeypatch):
    calls = []
    monkeypatch.setattr(google_auth, "sheet_create", lambda title: calls.append(title) or "abc_1")
    assert portfolio_store.sheet_id() == portfolio_store.sheet_id() == "abc_1"
    assert calls == ["Friday quotes"]
