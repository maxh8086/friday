# Portfolio: symbols from the Sheet, not from exchange lists

Date: 31 December 2026. Status: approved by the owner on 31 December 2026 and **built in v0.2.99**. Changes "Company names and tickers" in 2026-12-30-portfolio-tracker-design.md. Ships in PR 82.

## Intent

Friday stops downloading securities lists (the owner's choice). The local model suggests the symbol, Friday's quote sheet returns the company's name, and the owner confirms.

## Approaches

1. **Sheet lookup (chosen).** No download, no search engine. Weak for small companies.
2. Web search for the symbol. Finds more, but sends company names, including held ones, to search engines, against the privacy rule.
3. Keep the NSE and BSE lists. Built and tested, but not wanted.

## Behaviour

* A confirmed company works as before, with no lookup.
* For a new name, the local model gives the symbol in the same tool call as the name (optional `symbol` argument on the stock and change tools).
* Code accepts only `NSE:<A-Z 0-9 & _ ->` or `BOM:<same>`; a bare symbol means NSE. Anything else is "not found".
* The sheet is asked for that symbol's name and price. If it returns a name: "Do you mean <Google's name> (<symbol>)?" Only yes saves it, with Google's name. A change request is asked again after the yes, as today.
* No name back: "I couldn't find <spoken>. Say its exchange symbol." A spoken symbol or BSE code goes through the same check.
* Friday never offers a choice of several new companies. A no saves nothing.
* New companies are saved with an empty ISIN; holdings are then keyed by symbol.

## Consequences

* Friday recognises only confirmed companies by name. A sentence about a new company stays on this PC only when it has portfolio or price words or is a change request.
* Stage 3 (CDSL mail) has ISINs but no symbols: each new ISIN is confirmed once through this lookup and the ISIN is stored. Stage 3's plan covers it.
* Whether Google Finance resolves BSE-only companies this way is not tested.
* The downloaded `data\instruments*.csv` files are left on disk, unused.

## Tasks (tests first, each committed)

1. `portfolio_chat.py`: `symbol` argument and lookup as above; remove list use from `_resolve`, `match` callers and `private_question` callers. Tests in `test_portfolio_chat.py`, `test_portfolio_server.py`.
2. `server.py`, `instruments.py`, `tests/conftest.py`: remove the refresh loop, downloads, parsers and caches; keep `Instrument`, `match` and the word normalising for confirmed companies. Delete `test_securities_refresh.py` and the list tests.
3. Docs: design doc, privacy wording (drop the download paragraph; say the symbol is sent to the sheet before the owner confirms; the published page's NSE sentence must be removed), changelog note.

Must not change: the store format, backup, the sheet's formulas and its symbol check, the Hello gate, private turns. Acceptance: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` from `phase1`, 0 failed.
