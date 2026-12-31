"""Where a price comes from, for price alerts and price questions. The one place that decides the source.

The quote sheet (quotes.get) gives every price and the index NIFTY. When Zerodha is the chosen price source and a token is
in memory, a Zerodha quote for an NSE company replaces the sheet's row while it is fresh, or closed (the market is shut).
A stale, missing or failed Zerodha quote falls back to the sheet. Each company's sheet row is checked against the
company's name (checked_quote), so a row that names another company gives no price. The index is unchecked: its trade
time decides whether the market is open. Sheet errors (google_auth.GoogleError) propagate unless a Zerodha quote was given.
"""

import logging
import re
from datetime import datetime

import brokers
import google_auth
import quotes
import settings
from quotes import Quote

log = logging.getLogger(__name__)

TOKEN = re.compile(r"[a-z0-9&]+")
ZERODHA = "zerodha"


def tokens(text):
    return TOKEN.findall(text.lower())


def same_company(item, quote):
    """The sheet's name for the quote shares the company's first word. ETFs are not checked this way."""
    if item.etf:
        return True
    words = tokens(item.name)
    return bool(words) and words[0] in tokens(quote.name)


def checked_quote(item, quote):
    """The quote, or an unavailable quote when the sheet names another company. Returns (quote, reason)."""
    if quote is not None and not same_company(item, quote):
        return Quote(quote.symbol, None, None, quote.name, quote.time, "unavailable"), \
            "the sheet's name doesn't match this company"
    return quote, ""


def _zerodha_quotes(items):
    """Zerodha's quotes for the NSE companies, or {} when Zerodha is not the choice or has no token in memory."""
    if settings.price_broker() != ZERODHA or not brokers.has_token(ZERODHA):
        return {}
    symbols = [item.symbol for item in items if item.symbol.startswith("NSE:")]
    if not symbols:
        return {}
    try:
        return brokers.fetch_quotes(ZERODHA, symbols)
    except Exception as err:   # only the exception type is logged: never a server text or a value
        log.warning("Zerodha quotes skipped: %s", type(err).__name__)
        return {}


def _live(item, live, moment, is_open):
    """The Zerodha quote as a Quote when it is fresh or closed; None otherwise (the sheet is used then)."""
    if live is None:
        return None
    price, change, traded = live
    status = quotes.status_for(traded, moment, is_open)
    return Quote(item.symbol, price, change, item.name, traded, status) if status in ("fresh", "closed") else None


def get_checked(items, sheet_id, now=None):
    """{symbol: (quote, reason)} for each company in items, plus the NIFTY index quote (reason ""). reason says why a
    sheet row gave no price (another company's name). A sheet error propagates only when nothing else gave a quote."""
    items = list(items)
    by_symbol = {item.symbol: item for item in items}
    moment = now if now is not None else datetime.now(quotes.IST)
    table, sheet_error = {}, None
    try:
        table = quotes.get(list(by_symbol), sheet_id, now=now)
    except google_auth.GoogleError as err:
        sheet_error = err
    nifty = table.get(quotes.NIFTY)
    is_open = quotes.market_open(moment, nifty.time if nifty is not None else None)
    live = _zerodha_quotes(items)
    result = {}
    for symbol, item in by_symbol.items():
        quote = _live(item, live.get(symbol), moment, is_open)
        if quote is not None:
            result[symbol] = (quote, "")
        elif symbol in table:
            result[symbol] = checked_quote(item, table[symbol])
    for symbol, quote in table.items():
        if symbol not in by_symbol:
            result[symbol] = (quote, "")
    if sheet_error is not None and not result:
        raise sheet_error
    return result


def get(items, sheet_id, now=None):
    """The quote for each company in items (Instrument objects), keyed by symbol, plus the NIFTY index quote."""
    return {symbol: pair[0] for symbol, pair in get_checked(items, sheet_id, now=now).items()}
