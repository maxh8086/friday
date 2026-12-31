# Upstox holdings sync. Implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development with test-driven-development. A Haiku subagent implements each task, tests first; the orchestrator reviews; no reviewer agents.

**Goal:** "Sync Upstox" reads the owner's holdings and, after a yes, stores them.

**Architecture:** `upstox.py` (sign-in and one read, taken from the tested spike), `broker_sync.py` (pure: rows to proposed changes and their wording), one store write, and a background sign-in in `server.py`.

**Spec:** 2026-12-31-broker-holdings-design.md (approved by the owner 31 December 2026).

Status: **built in v0.2.100** for Upstox and Zerodha (see the last section). Not yet run live (plan item 0.7). Privacy wording approved by the owner on 31 December 2026.

## Global constraints

* Only `get-holdings` is called, by exact name; every request goes to `https://mcp.upstox.com`, no redirects. User-Agent `Friday/1.0`. Callback `127.0.0.1:8797`.
* Needs the Hello unlock, at the request and again at the yes. Token and client id in memory only.
* Nothing saved without yes. All lines are private. Logs hold step, type and HTTP status only.
* Typed holdings keep counting towards status (owner, 31 December 2026). Every status answer says where its numbers came from: "Upstox as of <time>", "typed by you", or both.
* Holdings go to the local model only. No trading, no advice; "unavailable" instead of guessing.
* No restart of Friday, no version or CHANGELOG edit; note in `changelog.d/feat-portfolio-cdsl-import.md`.
* Tests from `phase1`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`. Invented data, fake Upstox, no network.

## Found in the code, and what the plan does about it

| Finding | Plan |
|---|---|
| Read-backs cut the account to its last four characters; summaries say "accounts ending" | Account key `Upstox` is named whole (task 2) |
| `set_holding` keys on ISIN, else symbol; typed holdings have no ISIN | Match typed against synced by symbol too (task 2) |
| Sign-in can take 5 minutes; a turn must not wait that long | Reply at once, sign in in the background (task 3) |
| Announcements are saved as ordinary, cloud-readable lines | The result is said with a private line, never through announcements (task 3) |
| Restore refuses a backup that lacks any exported key | The sync time is local only, not exported (task 2) |

## Review focus

1. Upstox returns an empty list (error or wrong account): the question says every Upstox holding would be removed, with the count.
2. `quantity` and `t1_quantity`: Upstox calls the first the total and the second unsettled; whether the total includes it is not stated. Friday adds them and, when `t1_quantity` is above 0, says both numbers. Pledged (`collateral_quantity`) is said the same way and not added.
3. Sign-in abandoned or a second "sync" while one waits: one at a time; a plain line on timeout.
4. A symbol the store or sheet rejects (other characters, BSE names): listed as skipped or "unavailable", never altered.
5. Average price 0 or missing: the buy price is left as it was.

## Task 1: `upstox.py`

Produces `fetch_holdings(open_browser, timeout=300) -> list[Row]`, `Row(isin, symbol, company, exchange, quantity: Decimal, t1: Decimal, pledged: Decimal, average: Decimal | None)`; raises `UpstoxError(step, status, kind)`. Reuses a live token; a 401 signs in once more. `symbol` is `NSE:x` or `BOM:x`.

Tests: the spike's, moved, plus `test_only_get_holdings_is_called`, `test_token_reused_then_sign_in_after_401`, `test_row_mapping`, `test_bad_symbol_row_is_reported`. The spike and its tests are deleted.

## Task 2: `broker_sync.py`, store, report wording

Produces `propose(rows, holdings, levels) -> Sync(added, changed, gone, buys, same_as_typed, skipped)`, `readback(sync, hindi) -> str`, `portfolio_store.apply_sync(account, sync, drop_typed: bool, when) -> None` (one write, one revision), `synced_at(account) -> str`.

Tests: `test_added_changed_gone`, `test_unsettled_and_pledged_said`, `test_typed_duplicate_listed_not_removed`, `test_empty_list_says_all_removed`, `test_average_zero_keeps_buy`, `test_levels_and_watches_untouched`, `test_readback_names_upstox_whole`, `test_summary_says_as_of`, `test_summary_labels_typed_and_mixed`.

## Task 3: `server.py`

Sentences "sync upstox", "upstox sync", "upstox sync karo", "अपस्टॉक्स सिंक करो". Reply "Sign in on the Upstox page I opened." Then a private line with the read-back and a new ask `upstox_save` (in `PORTFOLIO_ASKS`). With typed duplicates, first ask "Is account 1234 your Upstox account?" (yes drops the typed rows). Yes saves and backs up once. Waits while muted or paused.

Tests: `test_locked_opens_no_browser`, `test_reply_does_not_wait_for_sign_in`, `test_nothing_saved_before_yes`, `test_result_lines_are_private`, `test_second_sync_while_waiting`, `test_timeout_line`, `test_duplicate_question_before_save`.

## Task 4: words and documents

Privacy page wording for the Upstox connection (what is read, that no order tool is used, where it is kept, the Drive backup); changelog note; design status. Show the wording; publish only after yes.

## Not in this plan

Zerodha, Groww, CDSL mail, syncing by itself, price alerts (stage 4). No live sync is run until the owner does it.

## Zerodha and the official documents (read 2026-12-31)

* The owner asked to wire Zerodha too and to follow the brokers' own documents. Groww and Angel One wait.
* Zerodha call: tool `portfolio`, `{"mode": "holdings", "type": "full", "limit": 500}`, follow `pagination.has_more`. The same server has order, GTT and alert tools: Friday never calls them.
* Zerodha `quantity` is "Realised Quantity(T+2)", so `t1_quantity` is added to it.
* Upstox `quantity` is "The total holding qty"; whether `t1_quantity` is inside it is not stated. The review focus above stands for Upstox only.
* Neither page says whether `collateral_quantity` is inside `quantity`: it is said, not added.
* Upstox MCP: "Re-authorize once per day." Zerodha: "Sessions expire automatically", no length given.

## Changes to the tasks for two brokers (override the text above)

Status: approved ("test zerodha but wire them all"). Zerodha tested: 37 holdings; fields `authorised_date, authorised_quantity, average_price, close_price, collateral_quantity, collateral_type, day_change, day_change_percentage, discrepancy, exchange, instrument_token, isin, last_price, mtf, opening_quantity, pnl, price, product, quantity, realised_quantity, t1_quantity, tradingsymbol, used_quantity`. No company name.

* Task 1 module is `brokers.py`: `BROKERS = {"upstox", "zerodha"}`, each with host, grant types and its one fixed holdings call. `fetch_holdings(broker, open_browser, timeout=300)`. A new broker is one more entry and a row mapping. Zerodha follows `pagination.has_more` with `from`.
* Accounts are `Upstox` and `Zerodha`. Sentences "sync upstox" and "sync zerodha" (and their forms); "sync brokers" is not built.
* A company with no name from the broker takes the quote sheet's name (one read for all symbols), else its symbol.
* Buy price for a company held in more than one broker account is the quantity-weighted average of the broker averages; each synced holding keeps its `average`.
* Zerodha `mtf.quantity` above 0 is said and not added; `discrepancy` true is said.
* "Is account 1234 your Zerodha account?" uses the broker's name.
