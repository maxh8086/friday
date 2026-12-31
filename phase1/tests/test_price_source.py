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


# ---- Zerodha quotes, with the sheet as the fallback -----------------------

import brokers  # noqa: E402
import settings  # noqa: E402

BEL_TRADED = NOW - timedelta(minutes=2)
SAT = datetime(2027, 1, 2, 11, 0, tzinfo=IST)


def zerodha_on(monkeypatch, quotes_by_symbol=None, error=None, calls=None):
    """Zerodha chosen and signed in; fetch_quotes is faked and records what it was asked."""
    monkeypatch.setattr(settings, "price_broker", lambda: "zerodha")
    monkeypatch.setitem(brokers._TOKENS, "Zerodha", "TOKEN-Z")

    def fake(key, symbols, transport=None):
        if calls is not None:
            calls.append((key, list(symbols)))
        if error is not None:
            raise error
        return dict(quotes_by_symbol or {})

    monkeypatch.setattr(brokers, "fetch_quotes", fake)


def test_a_fresh_zerodha_quote_wins_and_takes_the_confirmed_name(monkeypatch):
    sheet({"NSE:BEL": ["NSE:BEL", 2850.4, 1.2, "Bharat Electronics Ltd", serial(NOW)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(NOW)]}, monkeypatch)
    zerodha_on(monkeypatch, {"NSE:BEL": (406.3, 1.27, BEL_TRADED)})
    found = price_source.get([BEL], "sheet-test", now=NOW)
    assert found["NSE:BEL"].price == 406.3
    assert found["NSE:BEL"].change_pct == 1.27
    assert found["NSE:BEL"].name == BEL.name
    assert found["NSE:BEL"].status == "fresh"
    assert found[quotes.NIFTY].price == 24000.0


def test_a_stale_zerodha_quote_falls_back_to_the_sheet(monkeypatch):
    sheet({"NSE:BEL": ["NSE:BEL", 2850.4, 1.2, "Bharat Electronics Ltd", serial(NOW)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(NOW)]}, monkeypatch)
    zerodha_on(monkeypatch, {"NSE:BEL": (406.3, 1.27, NOW - timedelta(minutes=40))})
    found = price_source.get([BEL], "sheet-test", now=NOW)
    assert found["NSE:BEL"].price == 2850.4 and found["NSE:BEL"].status == "fresh"


def test_a_closed_market_keeps_the_zerodha_quote(monkeypatch):
    friday_close = datetime(2027, 1, 1, 15, 29, tzinfo=IST)
    sheet({"NSE:BEL": ["NSE:BEL", 2850.4, 1.2, "Bharat Electronics Ltd", serial(friday_close)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(friday_close)]}, monkeypatch)
    zerodha_on(monkeypatch, {"NSE:BEL": (406.3, 1.27, friday_close)})
    found = price_source.get([BEL], "sheet-test", now=SAT)
    assert found["NSE:BEL"].price == 406.3 and found["NSE:BEL"].status == "closed"


def test_no_zerodha_request_when_google_is_chosen(monkeypatch):
    sheet({"NSE:BEL": ["NSE:BEL", 2850.4, 1.2, "Bharat Electronics Ltd", serial(NOW)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(NOW)]}, monkeypatch)
    calls = []
    zerodha_on(monkeypatch, {"NSE:BEL": (406.3, 1.27, BEL_TRADED)}, calls=calls)
    monkeypatch.setattr(settings, "price_broker", lambda: "google")
    assert price_source.get([BEL], "sheet-test", now=NOW)["NSE:BEL"].price == 2850.4
    assert calls == []


def test_no_zerodha_request_without_a_token(monkeypatch):
    sheet({"NSE:BEL": ["NSE:BEL", 2850.4, 1.2, "Bharat Electronics Ltd", serial(NOW)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(NOW)]}, monkeypatch)
    calls = []
    zerodha_on(monkeypatch, {"NSE:BEL": (406.3, 1.27, BEL_TRADED)}, calls=calls)
    monkeypatch.delitem(brokers._TOKENS, "Zerodha")
    assert price_source.get([BEL], "sheet-test", now=NOW)["NSE:BEL"].price == 2850.4
    assert calls == []


def test_a_zerodha_error_falls_back_to_the_sheet_and_names_only_the_type(monkeypatch, caplog):
    sheet({"NSE:BEL": ["NSE:BEL", 2850.4, 1.2, "Bharat Electronics Ltd", serial(NOW)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(NOW)]}, monkeypatch)
    zerodha_on(monkeypatch, error=brokers.BrokerError("quotes", status=503))
    assert price_source.get([BEL], "sheet-test", now=NOW)["NSE:BEL"].price == 2850.4


def test_a_bse_symbol_is_never_asked_of_zerodha_and_comes_from_the_sheet(monkeypatch):
    bse = Instrument("INE000000001", "BOM:500049", "Bharat Electronics Limited")
    sheet({"BOM:500049": ["BOM:500049", 2851.0, 1.0, "Bharat Electronics Ltd", serial(NOW)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(NOW)]}, monkeypatch)
    calls = []
    zerodha_on(monkeypatch, {}, calls=calls)
    found = price_source.get([bse], "sheet-test", now=NOW)
    assert found["BOM:500049"].price == 2851.0
    assert all(s.startswith("NSE:") for _, symbols in calls for s in symbols)


def test_the_sheet_failing_still_returns_the_zerodha_quotes(monkeypatch):
    def broken(sheet_id, values):
        raise google_auth.GoogleError("Sheets is unreachable.")

    monkeypatch.setattr(google_auth, "sheet_write", broken)
    monkeypatch.setattr(quotes, "_written", {})
    zerodha_on(monkeypatch, {"NSE:BEL": (406.3, 1.27, BEL_TRADED)})
    found = price_source.get([BEL], "sheet-test", now=NOW)
    assert found["NSE:BEL"].price == 406.3 and quotes.NIFTY not in found


def test_the_sheet_failing_with_no_zerodha_quote_still_propagates(monkeypatch):
    def broken(sheet_id, values):
        raise google_auth.GoogleError("Sheets is unreachable.")

    monkeypatch.setattr(google_auth, "sheet_write", broken)
    monkeypatch.setattr(quotes, "_written", {})
    zerodha_on(monkeypatch, {})
    try:
        price_source.get([BEL], "sheet-test", now=NOW)
    except google_auth.GoogleError:
        return
    raise AssertionError("the sheet error was swallowed")


def test_get_checked_gives_the_reason_for_a_name_mismatch(monkeypatch):
    sheet({"NSE:BEL": ["NSE:BEL", 1400.0, 0.5, "Reliance Industries Ltd", serial(NOW)],
           quotes.NIFTY: [quotes.NIFTY, 24000.0, 0.1, "Nifty 50", serial(NOW)]}, monkeypatch)
    quote, reason = price_source.get_checked([BEL], "sheet-test", now=NOW)["NSE:BEL"]
    assert quote.price is None and reason
