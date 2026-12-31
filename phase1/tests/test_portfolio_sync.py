"""The store side of a broker sync: one write for the whole account, average kept, sync time local only, no duplicate
holding when an ISIN is set on a typed share, and old backups still restorable. Tests use a temporary store."""

import json
from decimal import Decimal

import pytest

import broker_sync
import google_auth
import portfolio_store
from brokers import Row
from instruments import Instrument

BEL = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics")


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(portfolio_store, "FILE", tmp_path / "portfolio.bin")
    monkeypatch.setattr(google_auth, "protect", lambda raw: raw)
    monkeypatch.setattr(google_auth, "unprotect", lambda raw: raw)
    return portfolio_store


def _row(quantity, average="2600", symbol="NSE:BEL", isin="INE000000001"):
    return Row(isin=isin, symbol=symbol, company="Bharat Electronics", quantity=Decimal(quantity), t1=Decimal(0),
               pledged=Decimal(0), average=None if average is None else Decimal(average))


def _sync(store, rows, account="Upstox"):
    return broker_sync.propose(rows, store.holdings(), store.levels(), account)


def test_apply_sync_is_one_revision_and_replaces_the_account(store):
    store.set_holding(BEL, "1234", 5)
    store.set_holding(Instrument("", "NSE:OLD", "Old"), "Upstox", 3)
    before = store.revision()
    store.apply_sync("Upstox", _sync(store, [_row("10")]), drop_accounts=(), when="2026-12-31 10:30")
    assert store.revision() == before + 1
    held = {(h.account, h.symbol): h.quantity for h in store.holdings()}
    assert held == {("1234", "NSE:BEL"): Decimal(5), ("Upstox", "NSE:BEL"): Decimal(10)}


def test_typed_duplicate_removed_only_on_yes(store):
    store.set_holding(BEL, "1234", 5)
    sync = _sync(store, [_row("10")])
    store.apply_sync("Upstox", sync, drop_accounts=(), when="2026-12-31 10:30")
    assert ("1234", "NSE:BEL") in {(h.account, h.symbol) for h in store.holdings()}
    store.apply_sync("Upstox", _sync(store, [_row("10")]), drop_accounts={"1234"}, when="2026-12-31 10:31")
    assert ("1234", "NSE:BEL") not in {(h.account, h.symbol) for h in store.holdings()}


def test_average_is_kept_and_sets_the_buy_level_only(store):
    store.set_watch(BEL, 2800.0, "11:00", 5.0)
    store.set_levels(BEL, None, 3500.0)
    store.apply_sync("Upstox", _sync(store, [_row("10", average="2600")]), drop_accounts=(), when="t")
    assert store.holdings()[0].average == 2600.0
    level = store.levels()["NSE:BEL"]
    assert (level.buy, level.sell) == (2600.0, 3500.0)
    assert "NSE:BEL" in store.watches()                      # watches untouched


def test_average_zero_leaves_the_buy_level_as_it_was(store):
    store.set_levels(BEL, 2400.0, None)
    store.apply_sync("Upstox", _sync(store, [_row("10", average=None)]), drop_accounts=(), when="t")
    assert store.levels()["NSE:BEL"].buy == 2400.0
    assert store.holdings()[0].average is None


def test_sync_time_is_local_only(store):
    store.apply_sync("Upstox", _sync(store, [_row("10")]), drop_accounts=(), when="2026-12-31 10:30")
    assert store.synced_at("Upstox") == "2026-12-31 10:30"
    assert "10:30" not in json.dumps(store.export())
    assert "synced_at" not in store.export()


def test_setting_an_isin_does_not_duplicate_a_typed_share(store):
    store.set_holding(Instrument("", "NSE:BEL", "BEL"), "1234", 5)      # typed: no ISIN
    store.set_holding(BEL, "1234", 7)                                    # the same share, now with its ISIN
    holdings = [h for h in store.holdings() if h.account == "1234"]
    assert len(holdings) == 1 and holdings[0].quantity == Decimal(7)


def test_old_backup_without_average_still_restores(store):
    old = {"instruments": {"NSE:BEL": {"isin": "INE000000001", "name": "BEL", "etf": False}},
           "accounts": {}, "holdings": [{"account": "1234", "isin": "INE000000001", "symbol": "NSE:BEL",
                                         "company": "BEL", "quantity": "5", "as_of": "2026-12-30"}],
           "levels": {}, "watches": {}, "revision": 3}
    store.restore(old)
    assert store.holdings()[0].average is None
    assert store.revision() == 3


def test_restore_keeps_this_pcs_sync_time(store):
    store.apply_sync("Upstox", _sync(store, [_row("10")]), drop_accounts=(), when="2026-12-31 10:30")
    store.restore(store.export())
    assert store.synced_at("Upstox") == "2026-12-31 10:30"


def test_no_synced_time_gives_an_empty_string(store):
    assert store.synced_at("Upstox") == ""


def test_yes_drops_only_the_asked_account_when_two_typed_accounts_hold_the_share(store):
    store.set_holding(BEL, "1234", 5)
    store.set_holding(BEL, "5678", 7)
    sync = _sync(store, [_row("10")])
    assert {h.account for h, _ in sync.same_as_typed} == {"1234", "5678"}
    store.apply_sync("Upstox", sync, drop_accounts={"1234"}, when="2026-12-31 10:31")
    kept = {(h.account, h.symbol) for h in store.holdings()}
    assert ("1234", "NSE:BEL") not in kept
    assert ("5678", "NSE:BEL") in kept          # the other typed account's rows stay


def test_buy_price_change_is_recorded_in_the_sync(store):
    store.set_levels(BEL, 2400.0, None)
    sync = _sync(store, [_row("10", average="2600")])
    assert sync.buy_changes == [("Bharat Electronics", 2400.0, 2600.0)]
