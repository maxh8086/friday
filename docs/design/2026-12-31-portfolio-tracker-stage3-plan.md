# Portfolio stage 3: CDSL mail import. Implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development, with test-driven-development per task. A Haiku subagent implements; the orchestrator reviews; no reviewer agents.

**Goal:** Friday reads CDSL's transaction mails, and after the owner's review counts them into holdings.

**Architecture:** A new `cdsl_import.py` searches and parses the mails with code only. Parsed rows wait in the store as pending; a per-account review in the chat moves them into holdings on a yes.

**Spec:** 2026-12-30-portfolio-tracker-design.md, "CDSL import" and "Data and storage".

## Owner's change, 31 December 2026 (overrides what is below where they differ)

CDSL mail is used only to learn which companies to follow, for news, updates and price alerts. It counts no quantities and gives no portfolio status: a transaction mail has no opening balance and no price. So task 1 keeps only applied mail ids and followed companies (ISIN, name, symbol), task 3 asks, for each new company, "watchlist or portfolio?" instead of reviewing holdings. Watchlist: followed for news and price alerts, no quantity. Portfolio: the owner then says the quantity, account and buy price (the stage 2 change flow), saved on yes; the mail's quantity is never counted by itself. Neither: not followed, and not asked again. A debit does not stop following. This plan is to be rewritten on that scope before stage 3 is built.

Status: **not built.** The task text below was written before the owner's change above and is to be rewritten; [the master plan](../PLAN.md) records the narrowed goal as approved (item P.2). Branch `feat/portfolio-cdsl-import` from v0.2.99.

## Global constraints

* Ask permission once before the first read. Only `from:services@cdslindia.co.in subject:"Transactions In Your Demat Account"`, and code re-checks the sender address and subject of every hit.
* Code parses; no model reads a mail. Portfolio data goes to the local model only (the symbol suggestion); never Claude, ChatGPT or web search.
* Each message id is counted once. Unreadable mails are listed. A debit reduces quantity and is never called a sale.
* Nothing counts before review. Private turns and lines are stored private; details are said only after the Hello check.
* NSDL accounts are added by hand. No trading, no advice; "unavailable" instead of guessing.
* Mail-explain design rule and the public privacy page are updated before ship; the page is published only after yes.
* Never restart Friday; no version or CHANGELOG edit; `changelog.d/feat-portfolio-cdsl-import.md`.
* Tests from `phase1`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`. Invented accounts, names and ISINs only.

## Found in the code, and what the plan does about it

| Finding | Effect | Plan |
|---|---|---|
| `mail_explain.body_text` cuts at 8000 characters | A long table loses rows silently | An uncut read for import (task 2) |
| Its HTML path joins everything into one line | Table rows are lost for HTML-only mails | The parser gets the HTML part and reads rows itself, if task 0 shows such mails (task 2) |
| Stage 2 holdings added by voice have no ISIN; `set_holding` keys on ISIN, else symbol | The same share would be counted twice after import | Confirming an ISIN's symbol moves that symbol's holdings onto the ISIN (task 1) |
| The backup exports holdings but no applied mail ids | After a restore every mail is counted again | Applied ids and pending rows are exported; old backups still restore (task 1) |
| `as_of` is a date | "Older mails do not override a correction" fails on the same day | Store date and time, compare with the mail's arrival time (task 1) |
| `announcements` are saved as ordinary chat lines | A cloud engine could read them later | The new-mail notice names nothing and is stored private (task 4) |
| The HUD has no review screen | A new screen is much more work | The review is a table in the chat; corrections use the stage 2 voice and typing flow. **This differs from "review on the HUD" only in having no new screen.** |

## Review focus

1. A mail forwarded or spoofed with the same subject: ignored unless the sender address matches.
2. The same transaction sent twice in two mails: both ids are new, so it counts twice; the review shows each row with its date.
3. A debit larger than the known quantity: quantity stays 0 and the row is flagged, never negative.
4. A mail with an account not seen before: its own review, never merged by guess.
5. The layout changes: the whole mail is "unreadable", never partly counted.

## Task 0: the mail's shape (needs the owner)

The layout is not known to me and was not covered by the stage 0 spike. `phase1/spikes/cdsl_shape.py` reads up to 3 matching mails and writes their structure to a local file with every letter replaced by `x` and every digit by `9`, keeping only a fixed list of header words (Sr, Company, ISIN, Quantity, Debit, Credit, Date, Time, Account).

* [ ] The owner runs it, reads the file, and pastes it here. Nothing unmasked is shown to Claude.
* [ ] Fixtures in `tests/test_cdsl_import.py` follow that shape. Tasks 2 to 4 do not start before this.

## Task 1: store (`portfolio_store.py`, `portfolio_backup.py`)

Produces: `cdsl_allowed() -> bool`, `allow_cdsl()`, `add_pending(mail_id, received, account, rows)`, `pending() -> dict[str, list[Txn]]` by account, `applied_ids() -> set[str]`, `apply_account(account) -> list[str]` (flags), `set_isin(symbol, isin)`. `Txn(mail_id, received, account, isin, company, quantity: Decimal, side: "credit"|"debit", date)`.

Tests: `test_old_store_and_old_backup_load`, `test_mail_applied_once`, `test_mail_older_than_correction_not_applied`, `test_debit_never_below_zero_and_flagged`, `test_voice_holding_merges_when_isin_set`, `test_restore_keeps_applied_ids`.

## Task 2: parser and search (`cdsl_import.py`, `mail_explain.py`)

Consumes `google_auth.api`, `mail.fetch`. Produces: `parse(text) -> Statement(account: str, rows: list[Txn])`, raises `Unreadable`; `scan() -> (parsed, unreadable)` skipping applied and pending ids, following result pages.

Tests: `test_parses_sample`, `test_long_table_not_cut`, `test_wrong_sender_ignored`, `test_unknown_layout_is_unreadable_whole`, `test_second_scan_finds_nothing`, `test_decimal_quantity`.

## Task 3: permission, command and review (`server.py`, `portfolio_change.py`)

Whole sentences "import demat mails" (with Hinglish and Devanagari forms) start it. Needs the Hello unlock. First time: "Friday will read only mails from CDSL with the subject 'Transactions In Your Demat Account'. Allow?" Then, one account at a time: a table of the resulting holdings, then "Count these for account 1234?" A new ISIN first goes through the stage 2 symbol lookup ("Do you mean ...?"). Yes counts; no leaves them pending.

Tests: `test_no_read_before_yes`, `test_locked_reads_nothing`, `test_nothing_counted_before_yes`, `test_one_account_per_question`, `test_correction_during_review_wins`, `test_review_lines_are_private`, `test_unreadable_mails_listed`.

## Task 4: later mails (`server.py`)

Once a day in `mail_loop`, only if allowed: scan; new rows stay pending; one private notice, "There are new demat transactions to review." with no names or numbers; waits while muted or paused.

Tests: `test_daily_scan_only_when_allowed`, `test_notice_names_nothing_and_is_private`, `test_scan_error_is_logged_by_type_only`.

## Task 5: words and documents

Change the mail-explain design rule (CDSL mails are read by code, after permission); propose privacy page wording (CDSL mails read; applied mail ids and pending rows kept on the PC and in the backup); add the changelog note. Show the owner the wording; publish only after yes.

## Added by the owner, proposed: broker connections, besides CDSL mail

*Kept for history. Upstox and Zerodha are built (v0.2.100); Groww and Angel One are not feasible for now.*

The owner wants at most three brokers, the largest by active clients, in addition to CDSL: Groww, Angel One, Zerodha (third-party trackers citing NSE, November 2026), and then asked for Upstox too. Not approved; no code.

| Broker | Official MCP | Public sign-in settings, read without logging in (2026-12-31) |
|---|---|---|
| Groww | `mcp.groww.in` | Has a client registration address; asks for a client secret; no refresh token, so a new sign-in when it expires |
| Zerodha | `mcp.kite.trade/mcp` | Has a client registration address; no client secret, PKCE; no refresh token |
| Upstox | `mcp.upstox.com/mcp`, read-only | Has a client registration address; no client secret, PKCE; lists refresh tokens (sources say sign-in still renews daily) |
| Angel One | none found | Covered by CDSL mail. Its own SmartAPI (not MCP) would be a separate study |

Not tested: whether Groww or Zerodha let an app like Friday register and read holdings. That needs a registration and the owner's sign-in; ask first.

Rules: Friday's code is the client, so holdings never reach Claude or ChatGPT; only named read tools are ever called (both can place orders); tokens are kept encrypted; no sign-in today means "unavailable", not yesterday's number as current.

Order proposed: (a) a connection test with Upstox first (read-only), then Zerodha, then Groww; (b) if it works, a separate design for broker holdings, including which source wins when broker and CDSL disagree; (c) CDSL tasks 1 to 5 stay, task 0 first.
