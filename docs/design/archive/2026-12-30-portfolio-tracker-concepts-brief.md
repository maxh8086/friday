# Private portfolio tracker with alerts

* **Author:** maxh8086
* **Date:** 2026-12-30
* **Status:** Brainstorm brief, kept for history. Replaced by [the design](../2026-12-30-portfolio-tracker-design.md), which says what is built.

## Overview

Friday keeps a private record of the shares you hold, reads prices through a Google Sheet, answers in Hinglish or English, and tells you when a price crosses a level you set. It reports facts. It does not trade or advise.

Requests it should handle:

* "aaj portfolio ka kya haal hai?"
* "market ka kya status hai?"
* "kya BEL mere sell price se uper nikal gaya ya buy price k paas ja raha hai?"
* "Reliance ko daily track karoge? 10% niche aye to bata dena."

**Working hypothesis, as reviewed**

* Holdings (quantity) are built locally from CDSL "Transactions in your Demat Account" mails, with your permission, and confirmed by you once. The mail has company, ISIN, quantity, Debit or Credit, and date. It has no price.
* You give buy, sell and alert prices. They are kept on the PC, with a backup in your Google Drive.
* A sheet that Friday creates with your existing Google sign-in holds tickers only and uses `GOOGLEFINANCE`. Yahoo is not used.
* For a new stock name, Friday confirms the company with you before using a ticker.
* Only the local model sees portfolio data.
* "10% below" means below the price when you asked. Alerts work only while the PC and Friday are running.
* Friday says the quote time, and says "unavailable" instead of guessing.

## Analysis

Six read-only reviewers (design, codebase details, zoom out, comprehension, implementation readiness, structural) read the hypothesis. Their findings are merged below, most serious first.

### 1. Holdings from mail alone will drift

CDSL mails show changes, not balances. Shares bought before your oldest mail, deleted mails, and events such as splits, bonus issues or transfers can leave the count wrong with no sign of it.

* Your first check must let you correct each quantity and add holdings that have no mail.
* A mail Friday cannot read is listed to you, not skipped.
* A debit is not treated as a sale, so no profit or loss is worked out from it.
* **Alternative to weigh:** a holdings statement or a broker export (Upstox or Kite) as the starting point, with mail used for later changes.

### 2. The existing code cannot do this yet

| Need | What exists | Gap |
|---|---|---|
| Read CDSL mail body | `mail_explain.py` has `body_text()` for one mail | The mail summary path reads headers only; a CDSL search and parser are new. The written rule and the public privacy page must change |
| Call the Sheets API | `google_auth.py` asks for `drive.file` | `sheets.googleapis.com` is not in `API_HOSTS`; there is no call that creates or writes a sheet |
| Keep data private | Private items behind Windows Hello; `brain.py` drops private turns | A portfolio question must be marked private and routed before the engine choice |
| Spoken alerts | `announce_loop` in `server.py`, `reminders.py` | An alert could speak a stock name while locked |

One reviewer said `drive.file` cannot read sheet cells. Google's [reference page](https://developers.google.com/workspace/sheets/api/reference/rest/v4/spreadsheets.values/get) lists it as accepted, so no new scope is expected. A live test must confirm it. A sign-in saved without `drive.file` would need reconnecting.

### 3. What leaves the PC

"Stays on the PC" is too broad as written.

| Data | Where it goes |
|---|---|
| Quantities, buy, sell and alert prices | Local file, and a backup file in your Google Drive |
| Tickers you hold or watch | Google (the sheet) |
| Company name for a new stock | Google, if looked up on the web |
| CDSL mails | Already in Gmail; read by Friday |
| Questions and answers | Local model only, marked private |

Two leaks to close: the local model is offered a `web_search` tool, which must be off for portfolio turns, and a failed local answer must never fall back to Claude.

### 4. A wrong company is the worst failure

* Key every holding by ISIN, which the mail already gives.
* Google Finance takes no ISIN. An exchange's listed-securities file can map ISIN to symbol.
* Store the ticker with its exchange (`NSE:BEL`), and check the name the sheet returns against the confirmed company.
* The speech model has no company names in its prompt, so confirm any new name aloud.

### 5. Terms that need one meaning (proposed)

| Term | Proposed meaning |
|---|---|
| Buy price | Your average cost per share, as you give it |
| Sell price | Your target, not a past sale |
| "Paas" (near) | Within 2% of the buy price; you can change it |
| 10% niche | 10% below a price fixed once, when you set the watch, and read back to you |
| Alert | Fires once per crossing; re-arms after the price recovers |
| Market status | Market open or closed, plus Nifty 50 and Sensex with quote time |
| Advice questions | Friday says it reports prices and your levels only |

### 6. Alerts are best effort

Quotes can be up to 20 minutes old, and nothing runs while the PC is off. Friday should check on a fixed cadence in market hours, read all tickers in one call, report on start-up any level crossed while it was off, and say the quote time each time. While locked, it says only that a price alert is due.

### 7. Scope is too large for one build

Mail reading, a ledger, a price feed, alerts and voice questions are five pieces. The zoom-out reviewer would build the ledger with typed quantities and prices first and defer the rest. Without prices that stage cannot answer any of your four example requests, so the staging below brings prices in second.

## Goals vs. Non-Goals

* **In-Scope Goals:** holdings you have confirmed; your buy, sell and alert levels; prices with quote time; the four example requests; alerts while the PC runs; portfolio data kept from Claude.
* **Out-of-Scope Non-Goals:** orders or trading, buy or sell advice, Yahoo Finance, tax or profit reports, price history, mutual funds that have no Google Finance ticker, more than one user.

## Key Decisions & Staging for Next Steps

**Decided by you**

* Google Sheet with `GOOGLEFINANCE`, using the existing Google sign-in.
* CDSL mail builds the portfolio.
* Portfolio and watchlist are for the local model, not Claude.
* Stock names are confirmed with you.

**Proposed staging**

1. **Spike:** create a sheet with `drive.file`, read `NSE:BEL`, `NSE:RELIANCE`, Nifty 50 and Sensex, and record delays and `#N/A` results. Parse a few saved CDSL mails offline.
2. **Prices:** ticker confirmation, typed quantities and levels, on-request answers.
3. **Mail import:** build holdings from CDSL, with your review screen.
4. **Alerts.**

**Answered after the review**

* You will check the first list against your broker app or a statement, and ask Friday to add what mail misses. So Friday needs commands to add and correct holdings at any time.
* Friday may use an exchange's securities list to map ISIN to symbol, in place of a web search for each new name.
* You probably hold shares in more than one demat account. The ledger records each holding by account and ISIN, shows the total per share, and you check each account separately. An account held with NSDL, not CDSL, would send no CDSL mail; its holdings are added by hand until its mails are supported.

**Backup (decided)**

* Friday saves a backup of quantities and buy, sell and alert prices to your Google Drive, with no passphrase. Your Google account is the protection. It is a private file that Friday creates with `drive.file`, and Friday restores from it on a new PC.

**Success measures:** no quote for the wrong company on a test set of spoken names; every answer carries a quote time; no portfolio text in any Claude request, checked by a test.
