# Portfolio stage 3: companies to follow from CDSL mail. Implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans with superpowers:test-driven-development.

**Goal:** Friday reads the last year of CDSL transaction mail, finds the companies in it, and asks "watchlist or portfolio?" for each new one.

**Architecture:** A new `cdsl_import.py` searches and parses the mails with code only, keeping company name and ISIN and nothing else. New companies wait in the portfolio store until the owner chooses. "Portfolio" hands over to the existing stage 2 change flow.

**Tech stack:** Python standard library, Gmail through `google_auth.api`, pytest.

**Spec:** [portfolio tracker design](2026-12-30-portfolio-tracker-design.md), "CDSL import", as narrowed by the owner on 31 December 2026 (item P.2 in [the plan](../PLAN.md)). This file replaces the earlier version that counted holdings from mail. The broker study that was added to it is built or dropped; see [broker holdings design](2026-12-31-broker-holdings-design.md).

Status: **built (tasks 0 to 5), not yet tried on real mail.** Branch `feat/portfolio-cdsl-import`.

## Global constraints

* Ask permission once before the first read. Search only `from:services@cdslindia.co.in subject:"Transactions In Your Demat Account" newer_than:1y`; code re-checks the sender address and subject of every hit.
* Code parses; no model reads a mail. No quantity, debit, credit, date or account number is kept.
* Portfolio data goes to the local model only, never Claude, ChatGPT or web search. Private turns and lines are stored private and never logged. Company names are said only while private items are unlocked.
* No trading, no advice; "unavailable" instead of guessing. No new download.
* The repository is public: invented names, ISINs and accounts only.
* Never restart Friday; no version or `CHANGELOG.md` edit; note in `changelog.d/feat-portfolio-cdsl-import.md`.
* Tests from `phase1`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`.

## What the owner sees

1. "Import demat mails" (also Hinglish and Devanagari). Windows Hello unlock, then, the first time only: "Friday will read only mails from CDSL with the subject 'Transactions In Your Demat Account' from the last year. Allow?"
2. A private line: how many mails were read, how many new companies, and the date of each mail it could not read.
3. One company at a time: "Bharat Electronics (NSE:BEL): watchlist or portfolio?" Answers: **watchlist**, **portfolio**, **neither**, **stop**.
   * Watchlist: followed for news, with the usual 10% drop alert from today's price. No quantity. No price or no symbol: followed, and the alert is said to be unavailable.
   * Portfolio: "How many shares, in which account, at what average price?" The answer goes through the stage 2 change flow (local model, read back, saved on yes). Nothing from the mail is counted.
   * Neither: not followed, never asked again.
   * Stop, silence or anything else: the company keeps waiting; "import demat mails" resumes.
4. Once a day, only if allowed: new mail is scanned. One private notice, "There are new companies from your demat mail.", with no names.

A company already confirmed, held or watched is not asked about. A debit does not stop following.

## Review focus

1. A forwarded or spoofed mail with the same subject: ignored unless the sender address is exactly CDSL's.
2. The same company under a slightly different name or in several mails: asked once, matched by ISIN.
3. A changed or unexpected layout: the whole mail is "unreadable", never partly read.
4. A long table: no row is lost to the 8000-character cut that explaining a mail uses.
5. A wrong symbol from the local model: rejected when the quote sheet names another company; then there is no symbol, not a guess.

## Task 0: the mail's shape (needs the owner, before task 2)

The layout is unknown, including whether the table is in the mail body or in an attached PDF. **If it is only in a password-protected PDF, stop and ask; this plan does not open attachments.**

`phase1/spikes/cdsl_shape.py` reads up to 3 matching mails and writes their MIME parts and HTML or text structure to `%TEMP%\cdsl_shape.txt`, with every letter replaced by `x` and every digit by `9`, keeping only a fixed list of header words (Sr, No, Company, Name, ISIN, Quantity, Qty, Debit, Credit, Date, Time, Account, BO, ID). It prints the file's path only.

* [ ] The owner runs it, reads the file, and gives one masked sample. Claude reads no real mail.
* [ ] Fixtures in `tests/test_cdsl_import.py` follow that shape.

## Task 1: store

**Files:** modify `phase1/portfolio_store.py`; test `phase1/tests/test_portfolio_store.py`. `portfolio_backup.py` needs no change: it carries `export()`.

**Produces:**
* `cdsl_allowed() -> bool`, `allow_cdsl() -> None` (this PC only, never exported)
* `cdsl_mails() -> set[str]`
* `add_cdsl(mail_ids: list[str], companies: list[tuple[str, str]]) -> int` (pairs of ISIN and name; returns how many are new; an ISIN or name already confirmed, held or watched is recorded as `"known"`)
* `waiting_companies() -> list[tuple[str, str]]`
* `choose(isin: str, choice: str, symbol: str = "") -> None` (`choice` is `"watchlist"`, `"portfolio"` or `"neither"`)
* `followed() -> list[Follow]`, `Follow(isin, name, symbol)`: the watchlist and portfolio choices, for the news work

Stored as `follows = {"mails": [...], "companies": {isin: {"name", "symbol", "choice"}}}`, exported.

**Tests:** `test_old_store_and_old_backup_load`, `test_same_isin_is_added_once`, `test_known_company_is_not_asked`, `test_neither_is_not_asked_again`, `test_restore_keeps_mails_and_choices`, `test_restore_does_not_carry_permission`, `test_no_quantity_is_stored`.

## Task 2: search and parser

**Files:** create `phase1/cdsl_import.py`, `phase1/tests/test_cdsl_import.py`; modify `phase1/mail_explain.py` only to expose the decoded, uncut parts.

**Produces:** `parse(plain: str, markup: str) -> list[tuple[str, str]]` (ISIN, name), raises `Unreadable`; `scan() -> Scan(mail_ids, companies, unreadable_dates)`, skipping `cdsl_mails()` and following result pages. An unreadable mail is not recorded, so a fixed parser reads it later.

**Tests:** `test_parses_sample`, `test_long_table_not_cut`, `test_wrong_sender_ignored`, `test_wrong_subject_ignored`, `test_unknown_layout_is_unreadable_whole`, `test_bad_isin_makes_the_mail_unreadable`, `test_second_scan_finds_nothing`, `test_all_result_pages_read`.

## Task 3: command and questions

**Files:** modify `phase1/server.py`; add the sentences and symbol lookup to `cdsl_import.py`; test `phase1/tests/test_cdsl_server.py`.

**Produces:** `cdsl_import.command(text) -> bool` (whole sentences); `answer_word(text) -> "watchlist"|"portfolio"|"neither"|"stop"|None`; `symbol_for(name) -> Instrument | None`: the local model suggests an NSE symbol, kept only if the quote sheet's name passes `price_source.same_company`. New ask kinds `cdsl_allow` and `cdsl_company`; `cdsl_company` shows no Yes and No buttons.

"Portfolio" confirms the company (`portfolio_store.confirm`) and opens a 60-second slot; the next sentence is run by `portfolio_chat.run` with the company's name put before it. With no symbol it says so and the company keeps waiting. The next company is asked after the save question is answered or the slot ends.

**Tests:** `test_no_read_before_yes`, `test_locked_reads_nothing`, `test_one_company_per_question`, `test_watchlist_sets_drop_watch`, `test_watchlist_without_price_still_follows`, `test_portfolio_uses_change_flow_and_saves_only_on_yes`, `test_mail_quantity_never_saved`, `test_neither_not_asked_again`, `test_other_words_leave_company_waiting`, `test_lines_are_private`, `test_wrong_symbol_is_not_used`, `test_nothing_goes_to_cloud_engine`.

## Task 4: later mails

**Files:** modify `phase1/server.py` (`mail_loop`).

**Tests:** `test_daily_scan_only_when_allowed`, `test_notice_names_nothing_and_is_private`, `test_notice_waits_while_muted`, `test_scan_error_is_logged_by_type_only`.

## Task 5: words and documents

* Mail-explain design: CDSL mails are read by code, after permission.
* `docs/design/2026-12-30-portfolio-privacy-wording.md`: proposed privacy page text (CDSL mails read on the PC; company names, ISINs, choices and read mail ids kept, and in the Drive backup). The public page is changed only after the owner's yes.
* `docs/PLAN.md` P.2 status, README mention, `changelog.d/feat-portfolio-cdsl-import.md`.
