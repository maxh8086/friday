"""Where a price comes from, for price alerts and price questions. The one place that decides the source.

For now every price comes from the quote sheet (quotes.get), and each company's row is checked against the company's
name (portfolio_chat.checked_quote), so a row that names another company gives no price. The index NIFTY is returned
too, unchecked: its trade time decides whether the market is open. A Zerodha source is added here later.
"""

import portfolio_chat
import quotes


def get(items, sheet_id, now=None):
    """The quote for each company in items (Instrument objects), keyed by symbol, plus the NIFTY index quote.
    Sheet errors (google_auth.GoogleError) propagate to the caller."""
    by_symbol = {item.symbol: item for item in items}
    table = quotes.get(list(by_symbol), sheet_id, now=now)
    result = {}
    for symbol, quote in table.items():
        item = by_symbol.get(symbol)
        result[symbol] = quote if item is None else portfolio_chat.checked_quote(item, quote)[0]
    return result
