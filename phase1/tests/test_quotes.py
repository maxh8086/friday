"""Quotes from the sheet: their status, the NIFTY trade time, and when the sheet is written."""

import dataclasses
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

import google_auth
import quotes

IST = timezone(timedelta(hours=5, minutes=30))


def dt(year, month, day, hour, minute):
    return datetime(year, month, day, hour, minute, tzinfo=IST)


BEL = "NSE:BEL"
NIFTY = "INDEXNSE:NIFTY_50"


@pytest.fixture(autouse=True)
def fresh_memory():
    quotes._written.clear()
    yield
    quotes._written.clear()


@pytest.fixture
def sheet(monkeypatch):
    """Replaces google_auth.sheet_read and sheet_write. The rows answer every read; writes are recorded."""
    state = {"rows": [], "writes": [], "fail_write": None, "fail_read": None}

    def read(sheet_id, count):
        if state["fail_read"] is not None:
            raise state["fail_read"]
        return state["rows"]

    def write(sheet_id, rows):
        if state["fail_write"] is not None:
            raise state["fail_write"]
        state["writes"].append((sheet_id, rows))

    monkeypatch.setattr(google_auth, "sheet_read", read)
    monkeypatch.setattr(google_auth, "sheet_write", write)
    return state


def fake_sheet(sheet, rows):
    sheet["rows"] = rows


def test_status():
    now = dt(2026, 12, 30, 11, 0)
    assert quotes.status_for(dt(2026, 12, 30, 10, 45), now, True) == "fresh"
    assert quotes.status_for(dt(2026, 12, 30, 10, 29), now, True) == "stale"
    assert quotes.status_for(dt(2026, 12, 29, 15, 30), now, False) == "closed"
    assert quotes.status_for(None, now, True) == "unavailable"


def test_holiday_is_closed_after_0945():
    now = dt(2026, 12, 30, 9, 45)
    assert not quotes.market_open(now, dt(2026, 12, 29, 15, 30))
    assert quotes.market_open(dt(2026, 12, 30, 9, 30), dt(2026, 12, 29, 15, 30))
    assert not quotes.market_open(dt(2027, 1, 2, 11, 0), None)      # Saturday


def test_failed_nifty_read_does_not_close_the_market():
    # Ruling 2: with no NIFTY time, a weekday in market hours is open, so old quotes are stale, not closed.
    assert quotes.market_open(dt(2026, 12, 30, 9, 15), None)
    assert quotes.market_open(dt(2026, 12, 30, 11, 0), None)
    assert quotes.market_open(dt(2026, 12, 30, 15, 30), None)
    assert not quotes.market_open(dt(2026, 12, 30, 9, 14), None)
    assert not quotes.market_open(dt(2026, 12, 30, 15, 31), None)


@pytest.mark.parametrize("cell", ["", "#N/A", "n/a", None])
def test_bad_price_is_unavailable(sheet, cell):
    fake_sheet(sheet, [[BEL, cell, 1.0, "Bharat Electronics Ltd", 46386.5]])
    q = quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))[BEL]
    assert q.price is None and q.status == "unavailable"


def test_short_row_is_unavailable(sheet):
    fake_sheet(sheet, [[BEL]])
    assert quotes.get([BEL], "abc_1")[BEL].status == "unavailable"


def test_text_change_pct_keeps_a_good_price(sheet):
    fake_sheet(sheet, [[BEL, 400.0, "#N/A", "Bharat Electronics Ltd", 46386.5],
                       [NIFTY, 26000.0, 0.5, "Nifty 50", 46386.5]])
    q = quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))[BEL]
    assert q.price == 400.0 and q.change_pct is None and q.status == "fresh"


def test_missing_trade_time_is_unavailable(sheet):
    fake_sheet(sheet, [[BEL, 400.0, 1.0, "Bharat Electronics Ltd", ""]])
    q = quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))[BEL]
    assert q.price == 400.0 and q.time is None and q.status == "unavailable"


def test_serial_date():
    # sheet serial: days since 1899-12-30, in the sheet's time zone (Asia/Kolkata)
    assert quotes.from_serial(46386.5) == dt(2026, 12, 30, 12, 0)


def test_quote_is_frozen():
    q = quotes.Quote(BEL, 1.0, 0.0, "x", None, "unavailable")
    with pytest.raises(dataclasses.FrozenInstanceError):
        q.price = 2.0


def test_nifty_is_added_to_the_written_rows(sheet):
    fake_sheet(sheet, [[BEL, 400.0, 1.0, "Bharat Electronics Ltd", 46386.5],
                       [NIFTY, 26000.0, 0.5, "Nifty 50", 46386.5]])
    result = quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))
    assert sheet["writes"] == [("abc_1", [[BEL], [NIFTY]])]
    assert result[BEL].status == "fresh"


def test_nifty_is_not_duplicated(sheet):
    fake_sheet(sheet, [[NIFTY, 26000.0, 0.5, "Nifty 50", 46386.5], [BEL, 400.0, 1.0, "BEL", 46386.5]])
    quotes.get([NIFTY, BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))
    assert sheet["writes"] == [("abc_1", [[NIFTY], [BEL]])]


def test_one_read_and_no_write_when_symbols_unchanged(sheet):
    fake_sheet(sheet, [[BEL, 400.0, 1.0, "BEL", 46386.5], [NIFTY, 26000.0, 0.5, "Nifty", 46386.5]])
    quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))
    quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 1))
    assert len(sheet["writes"]) == 1


def test_rewrites_when_symbols_change(sheet):
    fake_sheet(sheet, [[BEL, 400.0, 1.0, "BEL", 46386.5], [NIFTY, 26000.0, 0.5, "Nifty", 46386.5]])
    quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))
    quotes.get(["NSE:TCS"], "abc_1", now=dt(2026, 12, 30, 12, 0))
    assert len(sheet["writes"]) == 2


def test_failed_write_is_not_remembered(sheet):
    fake_sheet(sheet, [[BEL, 400.0, 1.0, "BEL", 46386.5], [NIFTY, 26000.0, 0.5, "Nifty", 46386.5]])
    sheet["fail_write"] = google_auth.GoogleError("write failed")
    with pytest.raises(google_auth.GoogleError):
        quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))
    sheet["fail_write"] = None
    quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))
    assert len(sheet["writes"]) == 1


def test_sheet_read_error_propagates(sheet):
    sheet["fail_read"] = google_auth.GoogleError("read failed")
    with pytest.raises(google_auth.GoogleError):
        quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))


def test_a_row_holding_another_symbol_is_unavailable(sheet):
    # the sheet answers in the wrong order: each row must carry its own symbol in the first cell
    fake_sheet(sheet, [[NIFTY, 26000.0, 0.5, "Nifty 50", 46386.5], [BEL, 400.0, 1.0, "BEL", 46386.5]])
    result = quotes.get([BEL], "abc_1", now=dt(2026, 12, 30, 12, 0))
    assert result[BEL].price is None and result[BEL].status == "unavailable"
    assert result[NIFTY].price is None


def test_two_threads_do_not_interleave_write_and_read(monkeypatch):
    # one shared sheet: a write sets its symbols, a read answers with the symbols now on it, each priced by symbol
    book = {"NSE:BEL": 400.0, "NSE:TCS": 3500.0, NIFTY: 26000.0}
    cells = []

    def write(sheet_id, rows):
        cells[:] = [row[0] for row in rows]
        time.sleep(0.005)   # give the other thread a chance to write in between

    def read(sheet_id, count):
        time.sleep(0.005)
        rows = [[symbol, book[symbol], 0.0, symbol, 46386.5] for symbol in cells]
        return rows

    monkeypatch.setattr(google_auth, "sheet_write", write)
    monkeypatch.setattr(google_auth, "sheet_read", read)
    failures = []

    def worker(symbol, price):
        for _ in range(30):
            result = quotes.get([symbol], "abc_1", now=dt(2026, 12, 30, 12, 0))
            if result[symbol].price != price:
                failures.append((symbol, result[symbol].price))

    threads = [threading.Thread(target=worker, args=("NSE:BEL", 400.0)),
               threading.Thread(target=worker, args=("NSE:TCS", 3500.0))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert failures == []
