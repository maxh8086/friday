"""The one place prices come from for alerts and price questions (price_source.py). For now: the quote sheet, each row
checked against the company's name. No network: the sheet is faked."""

from datetime import datetime, timedelta, timezone

import google_auth
import price_source
import quotes
from instruments import Instrument

IST = timezone(timedelta(hours=5, minutes=30))
NOW = datetime(2026, 12, 31, 10, 0, tzinfo=IST)
BEL = Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")
RELIANCE = Instrument("INE002A01018", "NSE:RELIANCE", "Reliance Industries Limited")


def serial(moment):
    return (moment - quotes.SHEET_EPOCH).total_seconds() / 86400


def sheet(rows_by_symbol, monkeypatch):
    """A fake sheet: rows are returned in the order of the last write, as the real sheet does."""
    state = {"written": []}

    def write(sheet_id, values):
        state["written"] = [row[0] for row in values]

    def read(sheet_id, rows):
        return [rows_by_symbol.get(symbol, []) for symbol in state["written"]]

    monkeypatch.setattr(google_auth, "sheet_write", write)
    monkeypatch.setattr(google_auth, "sheet_read", read)
    monkeypatch.setattr(quotes, "_written", {})
    return state


def test_a_company_quote_is_returned_when_the_sheet_name_matches(monkeypatch):
    sheet({"NSE:BEL": ["NSE:BEL", 2850.4, 1.2, "Bharat Electronics Ltd", serial(NOW)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(NOW)]}, monkeypatch)
    found = price_source.get([BEL], "sheet-test", now=NOW)
    assert found["NSE:BEL"].price == 2850.4 and found["NSE:BEL"].status == "fresh"


def test_a_sheet_name_for_another_company_gives_no_price(monkeypatch):
    sheet({"NSE:BEL": ["NSE:BEL", 1400.0, 0.5, "Reliance Industries Ltd", serial(NOW)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(NOW)]}, monkeypatch)
    found = price_source.get([BEL], "sheet-test", now=NOW)
    assert found["NSE:BEL"].price is None and found["NSE:BEL"].status == "unavailable"


def test_the_index_comes_back_from_the_sheet_unchanged(monkeypatch):
    sheet({"NSE:RELIANCE": ["NSE:RELIANCE", 1400.0, 0.5, "Reliance Industries Ltd", serial(NOW)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(NOW)]}, monkeypatch)
    found = price_source.get([RELIANCE], "sheet-test", now=NOW)
    assert found[quotes.NIFTY].price == 24000.0


def test_a_sheet_error_propagates_to_the_caller(monkeypatch):
    def broken(sheet_id, values):
        raise google_auth.GoogleError("Sheets is unreachable.")

    monkeypatch.setattr(google_auth, "sheet_write", broken)
    monkeypatch.setattr(quotes, "_written", {})
    try:
        price_source.get([BEL], "sheet-test", now=NOW)
    except google_auth.GoogleError:
        return
    raise AssertionError("the sheet error was swallowed")
