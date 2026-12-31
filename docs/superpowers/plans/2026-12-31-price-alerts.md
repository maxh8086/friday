# Price alerts and safer restore: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans or superpowers:subagent-driven-development, task by task, with superpowers:test-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** A restore rejects damaged data, and Friday herself watches prices and tells the user, after asking, when a stored level is crossed.

**Architecture:** `portfolio_store` validates more strictly. A new `portfolio_alerts` module holds the rules (pure code, no model). `server.py` runs it every 5 minutes and speaks through the existing yes and no question. Prices come from the broker's MCP server when a sign-in is already live in memory, else from the Google quote sheet.

**Tech Stack:** Python standard library, pytest. No new dependency, no download.

**Spec:** `docs/design/2026-12-30-portfolio-tracker-design.md` (stage 4: Alerts, Announcing, Failures) and `docs/PLAN.md` item P.3.

## Global Constraints

- Portfolio data goes to the local model only. This feature calls no model at all: every sentence is written by code.
- Alert turns are stored private and their text is never logged; errors log the exception type only.
- No order tool, no broker alert or GTT, no advice. Each broker has an exact allow-list: its holdings tool and one quote tool.
- The price watcher never opens a sign-in page. A 401 drops the token and falls back to Google Finance.
- A stale, missing or mismatched quote never fires and never re-arms an alert. Say "unavailable", never guess.
- Nothing about a company is spoken or shown before a yes; full or short text also needs private items unlocked.
- Check every 300 s, Monday to Friday 09:15 to 15:30 IST; one check at start-up; holiday rule as in `quotes.market_open`.
- Work only in this worktree. Do not restart Friday. Do not edit the version or `CHANGELOG.md`; add `changelog.d/` notes.

## Review Focus

1. A price question runs while the watcher writes the sheet: no company may get another's price (Task 2).
2. Locked or muted when a level is crossed: nothing private shown or spoken (Task 5).
3. Friday restarts: a fired alert does not repeat, an untold one is not lost (Tasks 3, 5).
4. The broker token expires mid-day: no browser opens, Google Finance takes over (Task 4).
5. A level is changed after it fired: the new level is armed (Task 3).

---

### Task 1: Restore rejects damaged data

**Files:** Modify `phase1/portfolio_store.py` (`_check`); test `phase1/tests/test_portfolio_store.py`.

**Interfaces:** `_check(data)` still raises `StoreError`; it also guards `load()`.

Rules: every `instruments` entry is a dict with a non-empty symbol key, `str` `isin` and `name`, `bool` `etf`; every `accounts` key and value is `str`; holding `quantity`, holding `average` (or absent), level `buy`/`sell` (or None), watch `reference` and `drop_percent` are finite, greater than 0, and never `bool`.

- [ ] Write `test_restore_rejects_a_damaged_company_list_or_accounts` (parametrised: instrument is a string, name is a number, etf is "yes", account name is a list) and `test_restore_rejects_numbers_that_are_not_finite_and_positive` (parametrised over each numeric field with `0`, `-1`, `"NaN"`, `"Infinity"`, `float("inf")`, `True`, `10**400`). Each asserts `StoreError` and that the store file bytes are unchanged.
- [ ] Run `python -m pytest tests/test_portfolio_store.py -q`; expect the new cases to FAIL.
- [ ] Add one helper `_positive(value)` and the two loops; catch `OverflowError` too.
- [ ] Run again; expect PASS. Commit.

### Task 2: Quote sheet safe for two readers

**Files:** Modify `phase1/quotes.py`; test `phase1/tests/test_quotes.py`.

**Interfaces:** `quotes.get(symbols, sheet_id, now=None)` unchanged.

- [ ] Write `test_a_row_holding_another_symbol_is_unavailable` (fake `sheet_read` returns rows in the wrong order: status `unavailable`, price None) and `test_two_threads_do_not_interleave_write_and_read`.
- [ ] See both fail. Add a module `threading.Lock` around write plus read, and ignore a row whose first cell is not the symbol. Fix fakes that leave the first cell empty.
- [ ] Run quote and portfolio tests; expect PASS. Commit.

### Task 3: Alert rules and state

**Files:** Create `phase1/portfolio_alerts.py`, `phase1/tests/test_portfolio_alerts.py`; modify `phase1/portfolio_store.py`.

**Interfaces (produces):**
- `portfolio_store.alert_state() -> dict` and `save_alert_state(state: dict)`: `{"fired": [str], "waiting": [dict], "closed_on": str}` in a local-only key `alerts`: not exported, no revision change, kept by `restore`, validated on load.
- `Target(key: str, symbol: str, kind: str, level: float)`; kind is `"drop"` or `"sell"`; key is `symbol|kind|level`, so a changed level is a new, armed key.
- `targets(watches, levels) -> list[Target]`; drop level is `reference * (1 - drop_percent / 100)`.
- `evaluate(targets, quotes, fired: set[str], allow_closed: bool) -> tuple[list[dict], set[str]]`; an item is `{"kind", "symbol", "name", "price", "level", "time"}`.
- `due(now, last_check: datetime | None) -> bool`; `closing_due(now, closed_on: str, market_traded_today: bool) -> bool`.
- `full_text(items, hindi) -> str`, `short_text(items, hindi) -> str`, `ASK`, `UNAVAILABLE` (English and Hindi pairs).

- [ ] Tests with exact cases: reference 2850, drop 10: 2565.00 fires, 2565.05 does not; sell 450: 450 fires; a second check on the same side fires nothing; back across and over again fires once more; stale and unavailable leave `fired` untouched; a removed watch drops its key; `due` is False at 09:14, on Saturday, and 299 s after the last check; closing line once after 15:30 and not on a holiday; state survives a reload, is absent from `export()`, leaves `revision()` alone and survives `restore`.
- [ ] See them fail, implement, see them pass. Commit.

### Task 4: Broker quotes (needs a one-time sign-in by the user)

**Files:** Create `phase1/spikes/broker_tools_spike.py`; modify `phase1/brokers.py`; test `phase1/tests/test_brokers.py`.

The quote tool's name and reply shape are not in the repo and the public sources disagree, so they are measured, not guessed.

- [ ] Spike: the user signs in; it prints only tool names and the input schema of the quote tool in their terminal. No holdings or prices are saved.
- [ ] If there is no read-only quote tool with a price **and** a trade time, stop here, tell the user, and ship Google Finance only.

**Interfaces (produces):** `Broker.quote_tool: str`; `brokers.fetch_quotes(key, wanted: list[tuple[str, str]], transport=...) -> dict[str, tuple[float, datetime]]` where `wanted` is `(symbol, isin)`. Uses the token in memory only. A symbol the broker cannot name (a `BOM:` code; no ISIN where Upstox needs one) is left out.

- [ ] Tests: no token returns `{}` with no request; a 401 raises `BrokerError`, drops the token and calls no sign-in; `McpSession.call` refuses `place_order`, `place_gtt_order`, `modify_order`; a price of 0, NaN or without a time is left out.
- [ ] Also in `portfolio_alerts`: `prices(symbols, known, sheet_id, now) -> dict[str, Quote]` takes fresh broker quotes first and fills the rest from `quotes.get` with the company-name check (`portfolio_chat._checked_quote`, renamed `checked_quote`). Test: broker fails or is stale, the sheet answers; both fail, `unavailable`.
- [ ] See fail, implement, pass. Commit.

### Task 5: Watching and asking first

**Files:** Modify `phase1/server.py`, `phase1/portfolio_change.py` (watch read-back), and `phase1/portfolio_chat.py` if the list command needs it; test `phase1/tests/test_portfolio_server.py`.

**Interfaces:** Consumes Tasks 3 and 4. Produces a background task `alert_loop` beside `announce_loop`, and an ask of kind `price_alert`.

- [ ] Tests: the first line is only "I have a private notification about the portfolio. Shall I tell you?" / "क्या मैं आपको बताऊँ?"; yes while locked asks Hello first; yes gives the full text, stored private; "short" gives name and one line and brings the full text back after 15:30 (next day if the close has passed); "silent" shows the full text with no speech; no, or no answer, keeps it waiting and does not ask again; "price alerts" (or "alerts batao") tells what waits; items waiting together share one question; muted shows without speaking; Guest mode gets nothing; no model, Claude or web call is made; the turn log holds no symbol or price.
- [ ] Test: no quote at all during market hours shows one "Price watching is unavailable" line per day.
- [ ] Change the watch read-back: it now says she will tell you while Friday and this PC are running.
- [ ] See fail, implement, pass. Commit.

### Task 5b: The user chooses the broker

**Files:** Modify `phase1/settings.py`, `phase1/broker_sync.py`, `phase1/brokers.py`, `phase1/server.py`; tests in `test_broker_sync.py`, `test_brokers.py`, `test_broker_server.py`.

**Interfaces (produces):**
- `settings.price_broker() -> str` (`""` never chosen, `"upstox"`, `"zerodha"`, `"google"`) and `save_price_broker(name)`.
- `broker_sync.price_command(text) -> tuple[str, str] | None`: `("use", "upstox"|"zerodha"|"google")` for "use upstox for prices" / "upstox prices use karo" forms, `("login", "upstox"|"zerodha")` for "login upstox", "sign in zerodha", "upstox login karo". Whole sentences only, English and Devanagari names.
- `brokers.sign_in(key, open_browser, ...)`: signs in and reads nothing.

Behaviour: the broker is chosen once and kept; only the user changes it. "switch to zerodha" (also "switch to upstox", "switch to google", "... for prices", "... karo") is a switch command with the same `("use", name)` result as "use zerodha for prices"; it takes effect at the next check, and Friday confirms it in one line. The question and the `use google` confirmation say what the choice means: a broker's prices are more current and accurate for alerts than Google Finance, which can be up to 20 minutes old; a broker needs a sign-in each day, Google does not. Wording, English: "For price alerts, a broker gives more current and accurate prices than Google Finance, which can be up to 20 minutes late, but needs a sign-in each day. Say use Upstox, use Zerodha, or use Google." (Hindi alongside.) Say nothing about a broker that the spike showed has no quote tool. Only the chosen broker is used for prices. With a drop watch or sell target and no choice made, Friday asks which to use, once ever (kept across restarts; the answer is one of the commands). With a broker chosen and no live sign-in, on a market day she asks once a day, "Shall I open the <broker> sign-in for today's prices?"; only a yes opens the browser; no or no answer means Google Finance that day. A login or use command needs no private unlock and names no company.

- [ ] Tests: each command form; a near sentence is not a command; `use google` stops the daily question; the question is asked once per day and not on a weekend; no browser without a yes; the choice survives a restart.
- [ ] See fail, implement, pass. Commit.

### Task 6: Documents, verification, pull request

**Files:** Modify `docs/design/2026-12-30-portfolio-tracker-design.md` (status, price source, stage 4), `docs/PLAN.md` (P.3 and a live check row), `docs/design/2026-12-30-portfolio-privacy-wording.md` (proposed wording: symbols go to the signed-in broker for price watching), `phase1/README.md`; create `changelog.d/` notes.

- [ ] Write the documents. The privacy page on `gh-pages` is **not** published without a separate yes.
- [ ] Run the whole suite: `python -m pytest -q --ignore=tests/e2e` (baseline: 3850 passed).
- [ ] Review the diff, fetch and merge `origin/main`, push `feat/price-alerts`, open the PR. Do not merge.

## Not in this change

A later design, after the broker tool list is seen: every read-only broker tool by voice, never anything that executes or changes the account. News and events there are limited to companies in the portfolio and the watchlist (owner, 31 December 2026).

Announcing for news (P.4), a buy-level alert (the design has only drop and sell-target alerts; "near buy price" is answered when asked), a new HUD panel, and using broker prices for spoken price questions.

## Amendments after the broker spike (these override the text above)

- Upstox's MCP server has **no price tool**; only Zerodha can price. Price choices are `zerodha` or `google`. "use upstox for prices" / "switch to upstox" answers that Upstox offers no live prices to Friday this way, and changes nothing. The first question says "use Zerodha or use Google". Only `login zerodha` exists; the daily sign-in question is only for Zerodha.
- The Zerodha price read is tool `market` with `mode` exactly `quote`. Zerodha multiplexes reading and acting in one tool (`orders`, `gtt`, `alerts`), so the allow-list is on exact (tool, mode) pairs, checked in `McpSession.call`: `("portfolio", "holdings")` and `("market", "quote")`.
- One price function for alerts **and** price questions, portfolio status and watches: new module `phase1/price_source.py`, `get(items: list[Instrument], sheet_id: str, now=None) -> dict[str, Quote]` (keyed by symbol). Fresh Zerodha quotes first when chosen and signed in, the checked sheet quote otherwise. It replaces `portfolio_alerts.prices` from Task 4. Indices stay on the sheet.
- News, IPOs and other read commands are a later change.
