"""Broker rows become proposed changes, and the sentences that read them back. Pure: no store, no network."""

import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import broker_sync  # noqa: E402
import portfolio_report  # noqa: E402
from brokers import Row  # noqa: E402
from instruments import Instrument  # noqa: E402
from portfolio_store import Holding, Levels  # noqa: E402

BEL = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics")
TCS = Instrument("INE000000002", "BOM:500049", "Tata Consultancy")


def row(symbol="NSE:BEL", company="Bharat Electronics", quantity="10", t1="0", pledged="0", average="2600",
        isin="INE000000001", mtf="0", discrepancy=False):
    return Row(isin=isin, symbol=symbol, company=company, quantity=Decimal(quantity), t1=Decimal(t1),
               pledged=Decimal(pledged), average=None if average is None else Decimal(average),
               mtf=Decimal(mtf), discrepancy=discrepancy)


def held(account, symbol, quantity, isin="INE000000001", company="Bharat Electronics", average=None):
    return Holding(account=account, isin=isin, symbol=symbol, company=company, quantity=Decimal(quantity),
                   as_of="2026-12-30", average=average)


def test_added_changed_gone():
    holdings = [held("Upstox", "NSE:BEL", "8"), held("Upstox", "BOM:500049", "3", "INE000000002", "Tata")]
    rows = [row(quantity="10", average="2600"), row(symbol="NSE:INFY", company="Infosys", isin="INE000000003",
                                                      quantity="4", average="1500")]
    sync = broker_sync.propose(rows, holdings, {}, "Upstox")
    assert [p.item.symbol for p in sync.added] == ["NSE:INFY"]
    assert [(p.item.symbol, old) for p, old in sync.changed] == [("NSE:BEL", Decimal("8"))]
    assert [h.symbol for h in sync.gone] == ["BOM:500049"]


def test_unsettled_and_pledged_said():
    sync = broker_sync.propose([row(quantity="10", t1="2", pledged="3")], [], {}, "Upstox")
    entry = sync.entries[0]
    assert entry.quantity == Decimal("12")                  # t1 is added to the quantity
    assert entry.t1 == Decimal("2") and entry.pledged == Decimal("3")   # pledged is said, not added
    text = broker_sync.readback(sync, hindi=False)
    assert "Unsettled" in text and "2" in text
    assert "Pledged" in text and "3" in text and "not added" in text


def test_mtf_and_discrepancy_are_said_not_added():
    sync = broker_sync.propose([row(quantity="10", mtf="4", discrepancy=True)], [], {}, "Zerodha")
    assert sync.entries[0].quantity == Decimal("10")
    text = broker_sync.readback(sync, hindi=False)
    assert "Margin" in text and "4" in text and "discrepancy" in text


def test_typed_duplicate_listed_not_removed():
    holdings = [held("1234", "NSE:BEL", "5")]
    sync = broker_sync.propose([row(quantity="10")], holdings, {}, "Upstox")
    assert [(h.account, h.symbol) for h, _ in sync.same_as_typed] == [("1234", "NSE:BEL")]
    assert sync.gone == []                                  # the typed holding is only listed


def test_typed_duplicate_by_symbol_when_typed_has_no_isin():
    holdings = [Holding(account="1234", isin="", symbol="NSE:BEL", company="BEL", quantity=Decimal("5"),
                        as_of="2026-12-30")]
    sync = broker_sync.propose([row(quantity="10")], holdings, {}, "Upstox")
    assert len(sync.same_as_typed) == 1


def test_empty_list_says_all_removed():
    holdings = [held("Upstox", "NSE:BEL", "8"), held("Upstox", "BOM:500049", "3", "INE000000002")]
    sync = broker_sync.propose([], holdings, {}, "Upstox")
    assert len(sync.gone) == 2 and sync.entries == []
    text = broker_sync.readback(sync, hindi=False)
    assert "no holdings" in text and "2 Upstox holdings" in text and "removed" in text


def test_average_zero_keeps_buy():
    sync = broker_sync.propose([row(average=None)], [], {}, "Upstox")
    assert sync.buys == []


def test_buy_price_is_weighted_across_broker_accounts():
    holdings = [held("Zerodha", "NSE:BEL", "10", average=2000.0)]
    sync = broker_sync.propose([row(quantity="10", average="3000")], holdings, {}, "Upstox")
    (item, buy), = sync.buys
    assert item.symbol == "NSE:BEL" and buy == 2500.0


def test_levels_and_watches_untouched():
    levels = {"NSE:BEL": Levels("NSE:BEL", buy=1000.0, sell=5000.0)}
    sync = broker_sync.propose([row(average="2600")], [], levels, "Upstox")
    assert [b[1] for b in sync.buys] == [2600.0]          # only the buy level is proposed; sell stays as it is


def test_skipped_row_is_named_and_not_saved():
    sync = broker_sync.propose([row(symbol="", company="Odd Name")], [], {}, "Upstox")
    assert sync.entries == [] and sync.skipped == ["Odd Name"]
    assert "Odd Name" in broker_sync.readback(sync, hindi=False)


def test_name_comes_from_the_quote_sheet_when_the_broker_has_none():
    sync = broker_sync.propose([row(symbol="NSE:INFY", company="", isin="INE000000003")], [], {}, "Zerodha",
                               names={"NSE:INFY": "Infosys Ltd"})
    assert sync.entries[0].item.name == "Infosys Ltd"


def test_readback_names_upstox_whole():
    holdings = [held("1234", "NSE:BEL", "5")]
    text = broker_sync.readback(broker_sync.propose([row()], holdings, {}, "Upstox"), hindi=False)
    assert "Upstox" in text
    assert "1234" not in text


def test_summary_says_as_of():
    quote = type("Q", (), {"symbol": "NSE:BEL", "price": 2850.4, "change_pct": 1.0, "name": "BEL",
                           "time": None, "status": "fresh"})()
    s = portfolio_report.summary([held("Upstox", "NSE:BEL", "10")], {"NSE:BEL": quote}, {},
                                 synced={"Upstox": "2026-12-31 10:30"})
    text = portfolio_report.summary_text(s, hindi=False)
    assert "Upstox as of 2026-12-31 10:30" in text
    assert "typed by you" not in text


def test_summary_labels_typed_and_mixed():
    quote = type("Q", (), {"symbol": "NSE:BEL", "price": 2850.4, "change_pct": 1.0, "name": "BEL",
                           "time": None, "status": "fresh"})()
    holdings = [held("Upstox", "NSE:BEL", "10"), held("1234", "NSE:BEL", "5")]
    s = portfolio_report.summary(holdings, {"NSE:BEL": quote}, {}, synced={"Upstox": "2026-12-31 10:30"})
    text = portfolio_report.summary_text(s, hindi=False)
    assert "Upstox as of 2026-12-31 10:30 and typed by you" in text
    assert "1234" not in text


def test_readback_lists_typed_rows_removed_with_account_digits():
    holdings = [held("1234", "NSE:BEL", "5")]
    sync = broker_sync.propose([row()], holdings, {}, "Upstox")
    text = broker_sync.readback(sync, hindi=False, drop_accounts={"1234"})
    assert "removed" in text and "1234" in text and "5" in text
    assert "removed" not in broker_sync.readback(sync, hindi=False, drop_accounts=())
    hindi = broker_sync.readback(sync, hindi=True, drop_accounts={"1234"})
    assert "1234" in hindi and "हटेगी" in hindi


def test_readback_says_buy_price_changes():
    levels = {"NSE:BEL": Levels("NSE:BEL", buy=2400.0, sell=None)}
    sync = broker_sync.propose([row(average="2600")], [], levels, "Upstox")
    text = broker_sync.readback(sync, hindi=False, drop_accounts=())
    assert "Buy price" in text and "2400" in text and "2600" in text
