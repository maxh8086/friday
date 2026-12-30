"""Live spike for the portfolio quotes (stage 0). Run by hand, in market hours, from phase1:

    .venv\\Scripts\\python.exe spikes\\portfolio_spike.py            creates "Friday quotes spike" and writes the symbols
    .venv\\Scripts\\python.exe spikes\\portfolio_spike.py --sheet ID  reuses that sheet and does not rewrite it

Reads the sheet right away and again after 5 seconds, to show whether GOOGLEFINANCE formulas are computed at once.
Prints the raw cells, so empty or error cells show as they are. No holdings.
"""

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

PHASE1 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PHASE1))

import google_auth   # noqa: E402
import quotes        # noqa: E402

TITLE = "Friday quotes spike"
SYMBOLS = ["NSE:BEL", "NSE:RELIANCE", "NSE:LIQUIDBEES", "NSE:M&M", "INDEXNSE:NIFTY_50", "INDEXBOM:SENSEX"]
IST = quotes.IST


def _show(label, sheet_id):
    rows = google_auth.sheet_read(sheet_id, len(SYMBOLS))
    rows = list(rows) + [[]] * (len(SYMBOLS) - len(rows))
    print(f"-- {label}")
    for symbol, row in zip(SYMBOLS, rows):
        cells = list(row) + [None] * (5 - len(row))
        when = cells[4]
        if isinstance(when, (int, float)) and not isinstance(when, bool):
            when = quotes.from_serial(when).strftime("%d-%m %H:%M:%S")
        print(f"{symbol} | price={cells[1]!r} | change={cells[2]!r} | name={cells[3]!r} | quote_time={when!r}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--sheet", help="existing spike sheet id to reuse (not rewritten)")
    args = parser.parse_args()
    try:
        if args.sheet:
            sheet_id = args.sheet
            print(f"Reusing sheet {sheet_id}")
        else:
            sheet_id = google_auth.sheet_create(TITLE)
            google_auth.sheet_write(sheet_id, [[symbol] for symbol in SYMBOLS])
            print(f"Created sheet '{TITLE}': {sheet_id}")
        print(f"Run time (IST): {datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S')}")
        _show("read now", sheet_id)
        time.sleep(5)
        _show("read after 5 seconds", sheet_id)
    except google_auth.GoogleError as error:
        print(f"Google error: {str(error).splitlines()[0] if str(error) else 'unknown'}")
        sys.exit(1)


if __name__ == "__main__":
    main()
