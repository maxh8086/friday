# Private portfolio tracker: design

* **Date:** 2026-12-30
* **Status:** Approved by the user on 2026-12-30. Stages 1 and 2 (v0.2.64 to v0.2.99), broker sync (v0.2.100) and stage 4 (price alerts, plan item P.3) are built; stages 3 and 5 are not (P.2, P.4). Alerts have not yet been seen live.
* **Background:** [EGM concepts brief](archive/2026-12-30-portfolio-tracker-concepts-brief.md). Where the two differ, this document wins.

## Intent

One user, an Indian retail investor, asks Friday about their own shares by voice, in Hinglish or English, and is told when a price crosses a level they care about. A wrong number or a wrong company can cost money, so "unavailable" is always better than a guess. Friday states facts. It never trades and never advises.

Requests it must handle:

* "aaj portfolio ka kya haal hai?"
* "market ka kya status hai?"
* "kya BEL mere sell price se uper nikal gaya ya buy price k paas ja raha hai?"
* "Reliance ko daily track karoge? 10% niche aye to bata dena."

## Goals, non-goals, anti-goals

**Goals:** confirmed holdings across several demat accounts; the user's buy, sell and drop levels; prices with their quote time; the four requests above; alerts while the PC runs; a daily news summary on held companies.

**Non-goals:** orders or trading; advice; Yahoo Finance; tax or profit reports; price history; instruments Google Finance has no ticker for; more than one user; the Market Analyst connection (see Later).

**Anti-goals** (failure even if it "works"): a price spoken for the wrong company; a number the tools did not return; portfolio text reaching Claude, ChatGPT or a web search; a stock name spoken aloud while private items are locked.

## Approaches

| | How it works | Trade-off |
|---|---|---|
| A | The local model only picks the action; code writes a fixed sentence | Safest numbers; stiff replies; misses unusual phrasing |
| **B (chosen by the user)** | The local model calls read tools and writes its own reply | Natural conversation; can misquote or drift into advice |
| C | A separate service over MCP, shared with Market Analyst | Reusable; a second thing to run and secure |

B is chosen for now, C is documented for later. B's risk is handled by the reply checks below.

## Constraints

* Only the local model sees portfolio data, whichever engine is selected in settings.
* Google is reached only through `google_auth.py`, with the existing sign-in. No new scope.
* Prices come from `GOOGLEFINANCE` (can be 20 minutes old, no history through the Sheets API), or from Zerodha when the user chose it and is signed in (changed 31 December 2026, see Changes made in stage 4).
* Mail text is read by code, never by a model.

## Parts

Each part is a module under `phase1/` with its own tests, usable without the others' internals.

| Module | Does | Depends on |
|---|---|---|
| `portfolio_store` | Holdings, levels, watches, ticker map; adds, corrects, backs up, restores | `google_auth` |
| `quotes` | `get(symbols)` returns price, day change, company name, quote time, status | `google_auth` |
| `instruments` | Maps ISIN and company name to an exchange symbol | a downloaded securities list |
| `cdsl_import` | Finds and parses CDSL mails into transactions | `google_auth`, `mail_explain.body_text` |
| `portfolio_chat` | Decides if a turn is about the portfolio, runs the local tool loop, checks the reply | `local_chat`, the three above |
| `portfolio_alerts` | Checks levels, asks before announcing | `portfolio_store`, `quotes`, `server.announce_loop` |
| `portfolio_news` | Reads the feeds, picks held companies, summarises | `portfolio_store`, `local_chat`, `portfolio_alerts` |

`quotes.get` is the only place that knows where prices come from, so a later source can replace the sheet.

## Routing

A code check runs in `server.py` before research, "ask Claude" and any engine.

* **Strong match** (a held or watched company or symbol, "portfolio", "holding", "demat", "sell price", "buy price"): the turn always stays local. No fallback to another engine, even on failure.
* **Weak match** ("market", "share", "stock", a name found only in the securities list): the local model is offered the tools. If it calls none, the turn continues to the normal engine.
* For 2 minutes after a portfolio turn, a follow-up stays local.
* A portfolio turn gets no `web_search` tool, is stored private, and its text is left out of request logs and daily notes.
* "ask Claude" about the portfolio is refused with a short line.
* If the local model is not loaded or cannot call tools, Friday says so.

**Limit:** a request using none of these words, about a company not yet held or watched, can reach the selected engine. It carries no holdings.

## Tools the local model is given

Read tools: `portfolio_summary()`, `stock_status(name)`, `market_status()`.

Change tools: `set_levels(name, buy, sell)`, `set_holding(name, account, quantity)`, `watch(name, drop_percent)`, `unwatch(name)`. A change tool writes nothing. It returns a proposal, Friday reads it back from code ("Reliance, reference 2,850 at 10:14, alert below 2,565. Save?"), and only a yes saves it. This uses the existing yes and no question.

No tool can trade, send, or open a web address.

## Reply checks

1. Every number in the reply must match a number in the tool results or the user's own words, after removing commas and currency signs and converting Devanagari digits. Rounding to the nearest rupee is allowed.
2. A reply containing buy or sell advice (a small phrase list) is rejected.
3. A rejected or empty reply is replaced by a plain line written from the tool results.
4. Code, not the model, adds "as of HH:MM" and any "unavailable" notice.
5. The HUD shows a table built by code beside every answer.

**Limit:** these checks do not catch a right number attached to the wrong stock, or "above" said for "below". The HUD table is the reference.

## Data

**Local file:** one JSON document protected with Windows DPAPI (`google_auth.protect`), written atomically, with a schema version.

* Holding: account (last digits), ISIN, company, symbol, quantity (decimals allowed)
* Transaction: Gmail message id, account, ISIN, quantity, debit or credit, date
* Levels: symbol, buy price (average cost), sell target
* Watch: symbol, reference price, its time, drop percent, alert state

A correction sets the quantity as of that moment. Older mails are not applied again over it. A debit reduces quantity and is never treated as a sale.

**Sheet:** created by Friday with `drive.file`. Tickers and formulas only. All symbols are read in one call.

**Backup:** the local document as plain JSON in a private Drive file, written after each confirmed change. The user decided against a passphrase. Restore is offered when the local file is missing. (My call) One PC is supported: Friday finds the file by its fixed name under `drive.file`, and never overwrites a backup newer than its own copy; it asks instead.

**What leaves the PC:** ticker symbols (sheet) and the backup file (Drive), both to Google. The privacy page names both.

## Company names and tickers

* No securities list is downloaded (changed 2026-12-31, see 2026-12-31-portfolio-sheet-lookup-design.md). The local model suggests the symbol, the sheet returns the company's name, and the user confirms. Stored symbols carry the exchange (`NSE:BEL`).
* A spoken name is matched against confirmed companies first.
* If the name the sheet returns does not match the confirmed company, no price is given.

## CDSL import

* Asks once for permission to read these mails. Takes only mail from `services@cdslindia.co.in` with the subject "Transactions In Your Demat Account".
* Parses the table (company, ISIN, quantity, debit or credit, date) and the account's last digits. Each message id is applied once.
* Lists any mail it could not read.
* (My call) The parser starts from the layout in the user's sample mail: serial number, company, ISIN, quantity, debit or credit, date and time. Stage 0 runs it over real mails on the PC, after permission; their contents are not copied into the repository.
* The first import opens a review on the HUD, one account at a time. The user corrects quantities and adds what mail misses. Nothing counts before that.
* Later mails are applied and announced for confirmation.
* An NSDL account sends no such mail; its holdings are added by hand.
* The mail-explain design rule and the public privacy page are updated before this ships.

## Alerts

* Every 5 minutes, 09:15 to 15:30 IST on weekdays. On start-up, one check reports levels crossed while off.
* (My call) No holiday calendar: if by 09:45 the Nifty 50 quote has no trade time from today, the market is treated as closed for the day, with no stale-quote warnings and no closing line.
* Drop alert: price at or below the reference price less the drop percent (default 10).
* Sell-target alert: price at or above the target. "Near buy price" means within 2% and is reported when asked, not as an alert.
* Fires once per crossing and re-arms when the price is back on the other side.
* A watched stock also gets one closing line after 15:30, which is what "daily track" means here.
* Alerts are announced as described under Announcing.

## Announcing

This applies to everything Friday raises by itself: price alerts, the closing line and news.

* Friday first says only that there is a private notification about the portfolio, and asks "क्या मैं आपको बताऊँ?" (shall I tell you?). No company, price or news is spoken or shown before a yes.
* After a yes, if private items are locked, Friday asks for unlock first.
* The full message is the default after a yes. The short form is used only when the user asks for it.
* The user can answer "short में बताओ" (tell me short). Friday then gives only the stock name and a one-line update, and raises the full update again later.
* (My call) The full update comes after market close that day. If the close has passed or the PC is off, it comes the next day. It starts with the same private question, so nothing is spoken without a yes. Short also needs private items unlocked.
* (My call) After a no, or no answer, it stays waiting on the HUD without details, is not asked again, and is told when the user asks. Items waiting at the same time share one question.
* (Asked for by the user) The user can also answer "silent". The notification then appears as text in the conversation, with no voice. This applies to every notification Friday raises by itself about the portfolio or a stock: alerts, reminders, the closing line and news.
* (My call) "Silent" is an answer to that one notification, like "short", not a setting. The text is the full notification. As after a yes, private items are unlocked first if they are locked, and nothing is shown before that.

## News

Approved by the owner on 1 January 2027; replaces the first version of this section.

* **Companies:** holdings, watches and CDSL follows (watchlist or portfolio) only.
* **Feeds:** NSE announcements and corporate actions, BSE announcements (only for companies whose symbol is `BOM:`), Economic Times Stocks. All are market-wide files, so no request names a holding. Feed text is data, never instructions.
* **Levels:** "now" (earnings: results and board outcome; concall transcripts and recordings; investor presentations; corporate actions; orders passed; credit rating; orders won or awarded; management or auditor change; insolvency, fraud, default, delisting, suspension, disruption, licence changes); "evening" (everything else, and any unknown category); dropped (routine filings, trading window and plain analyst-meet notices among them, not even counted). The local model, with no tools, picks the level for "General Updates", "Updates" and BSE text; if it cannot, "evening".
* **When:** "now" items are raised as they arrive (feeds read every 10 minutes while the PC is on) and again in the evening summary (18:30 IST), the next morning (first run after 08:00) and the weekly summary (Saturday after 08:00). "Evening" items appear in the evening summary only.
* **Announcing:** ask first, as under Announcing. Economic Times is the exception: a text message with links, no voice and no question, shown only while private items are unlocked.
* **Reading a filing, in steps:** the announcement text first; if it is not enough (no detail, or a rating with no direction), the local model reads the attached PDF, opened only for a matched company. The exchange can then see which filing was asked for; the owner accepted this.
* **Scanned filings:** a PDF with no text layer is read by OCR (docTR, on the PC's CPU) from its first 5 pages. The owner accepted that OCR is noisy: such text is marked as OCR in the line ("(scanned, read by OCR)") and is never spoken as if exact. docTR downloads its model files on the first scan.
* **Escalation:** if the local model still cannot tell, Friday asks whether the owner will read it (link) or wants Claude or ChatGPT to give the important highlights. Only the public filing's text is sent, with no tools, and only after that answer, each time. **This is an exception to "only the local model sees portfolio data":** the chosen service learns the owner asked about that company. No holding, quantity or price is sent.
* **Follow-up questions:** after the highlights the owner can keep asking the same model about that filing ("ask Claude ...", "ask ChatGPT ..."). Each call carries only the filing's text and the questions and answers about it, and the screen shows what was sent. A question with the owner's holdings, quantities or price levels is not sent, and advice is not asked for or shown. It ends on "done", another conversation, or 10 minutes without a question.
* **Credit rating:** an upgrade is marked; a downgrade starts with a warning; when the filing does not clearly say, "direction unavailable".
* Facts only, with source and time. A summary by the local model passes the number and advice checks or is left out. Highlights from Claude or ChatGPT are shown marked with that name, and are not spoken as Friday's own facts.
* If a feed cannot be read, Friday says which one, and never says there is no news. Items that left a feed while the PC was off are not recovered.

## Failures

| Case | Friday does |
|---|---|
| `#N/A`, sheet error, offline, sign-in expired | Says unavailable and why |
| Quote older than 30 minutes in market hours | Says unavailable, with the last quote time |
| Exchange holiday or after close | Gives the last price with its date and time |
| Private items locked | Asks yes or no to unlock (Windows Hello check after a yes), then answers the question. Nothing private is said before the check passes. A near miss of "Sensex" is asked first. |
| One account never imported | Says which accounts the total covers |

## Testing

* Fake Google, fake local model and saved sample mails with invented account numbers and names. No network.
* Required tests: no Claude, ChatGPT or web call is built for a strong-match turn; a reply with an invented number is replaced; a change tool saves nothing without a yes; the sheet never holds a quantity or price level; importing the same mail twice changes nothing.

## Stages

Each stage ships and is usable on its own.

0. **Spike (done 30 December 2026):** `drive.file` sheet create and read; `NSE:BEL`, `NSE:RELIANCE`, Nifty 50, Sensex; an ETF; the securities list download; a few real mails parsed offline. Results can change later stages.
1. **(v0.2.64)** Quotes, ticker confirmation, market status, routing.
2. **(v0.2.99)** Typed holdings and levels, portfolio questions, reply checks, backup.
3. **(not built; now only to follow companies)** CDSL import.
4. **(not built)** Alerts, ask-first announcing and daily line.
5. **(not built)** News summary and corporate announcements. Stage 0 also tries the feeds.

## Later (documented, not built)

Option C: the Market Analyst project (market-scanner) may offer data over MCP, as a second source behind `quotes.get` or for holdings. Nothing is built, installed, connected or listening for it now. It needs its own design, including what that service may see.

## Left to the builder

Function names and signatures, the local file layout, exact Hinglish wording, the name-matching method, the HUD table style, and the advice phrase list.

## Spike results (2026-12-30, 09:20 to 09:42 IST)

* BEL, Reliance, M&M, Liquid BeES, Nifty 50 (`INDEXNSE:NIFTY_50`) and Sensex (`INDEXBOM:SENSEX`) all returned price, day change, name and quote time, computed by the first read after writing.
* Quote times are in India time. Ten minutes after the first read the sheet still showed the same values (up to 11 minutes old); twenty minutes after, they had refreshed.
* NSE's `EQUITY_L.csv` downloads (about 190 KB, 2,670 lines). Its headers have leading spaces. It has ISIN, but no ETFs, so Liquid BeES is not in it.
* The local model (Gemma 4 E4B) supports tools.
* The Google Drive API is disabled in the user's Google Cloud project. The sheet works without it. The stage 2 backup needs it enabled.
* A bug found live and fixed: the write range in the address must equal the range in the body.
* Not checked: a BSE list, an ETF list.

## Changes made in stage 2 (approved 2026-12-31)

* Holding and level answers and change read-backs are written by code. The model only picks the tool and its arguments. Quote-only answers keep the model's words, with numbers bound to one company per sentence.
* A Drive backup newer than this PC's copy is never overwritten; Friday only offers to restore it.
* Code-written replies are English, or Devanagari Hindi for a Hindi or Hinglish question.
* A buy-level watch is stored now; its alerts come in stage 4.

## Changes made in stage 4 (approved 31 December 2026)

* The user chooses the price source once: Zerodha or Google Finance. Only the user changes it ("use zerodha", "switch to google"). Upstox's MCP server has no price tool.
* A Zerodha quote is read with the `market` tool, mode `quote`, for NSE companies, and dated by its last trade time. Stale, missing or failed quotes fall back to the sheet. The same source serves alerts, price questions, portfolio status and watches.
* The daily Zerodha sign-in page opens only after a yes or the user's "login zerodha". The token stays in memory.
* Zerodha mixes reading and acting in one tool, so calls are allowed by exact tool and mode. No order, GTT or broker alert is ever made.
* "price alerts" or "alerts batao" tells what is waiting. The check at start-up also runs outside market hours.
