# Portfolio tracker: stage 0 and 1 implementation plan

**Status:** built in v0.2.64. The exchange list download (Task 4) was later replaced by the sheet lookup (v0.2.99). Checked against the code on 31 December 2026. Ticked boxes mean the deliverable is in the merged code; on 31 December 2026 the new test file was run against the code from just before its feature, and failed there (whether it was seen to fail at the time is not recorded). The box left open is a live check with no recorded result.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ask Friday "market ka kya status hai?" or "BEL ka kya haal hai?" and hear a price with its quote time, read from a Google Sheet, answered by the local model only.

**Architecture:** `google_auth` gains the only Sheets calls. `quotes` reads prices from one sheet, `instruments` maps names to symbols, `portfolio_store` keeps confirmed companies, and `portfolio_chat` routes a turn to the local model with read tools and checks its reply. `server.py` calls `portfolio_chat` before any engine.

**Tech Stack:** Python 3.12, standard library, Google Sheets API v4, llama-server tool calling, pytest.

**Spec:** `docs/design/2026-12-30-portfolio-tracker-design.md`

**Scope:** stages 0 and 1 only. Holdings, CDSL import, alerts and news (stages 2 to 5) get their own plans, written after the spike results. All documents stay in `docs/design/`.

## Global Constraints

- Only the local model sees portfolio data, whichever engine is selected. No `web_search` on a portfolio turn, no fallback to another engine after a strong match.
- Google is reached only through `google_auth.py`, with the existing sign-in. No new scope.
- Prices come only from `GOOGLEFINANCE`. The sheet holds tickers and formulas only.
- Code adds "as of HH:MM" and every "unavailable" notice. A quote older than 30 minutes in market hours (Mon to Fri, 09:15 to 15:30 IST) is unavailable, with the last quote time.
- Facts only. No trading, no advice.
- Portfolio turns are stored private and left out of the request log and daily note.
- No new Python packages.
- Branch `feat/v0.2.61-portfolio-quotes`, version `0.2.64` or higher (0.2.63 is taken by the mail follow-ups branch). Tests first.
- Test command, from `phase1`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`

## Review Focus

1. A spoken name matching several companies ("Reliance" is also Reliance Power and Reliance Infra): Friday asks which, never picks. Task 4.
2. A company symbol that looks like a formula or has `&` (`M&M`, `=IMPORTXML`): valid symbols work, anything else never reaches the sheet. Task 1.
3. `#N/A`, empty or text cells from the sheet: "unavailable", never 0. Task 2.
4. The model writes a price with Indian commas, a rupee sign or Devanagari digits: a correct number is accepted, a changed one replaced. Task 6.
5. A second request arrives while "which company?" is open: the question is dropped and nothing is saved. Task 7.

## Not covered by this stage

- Companies listed only on BSE are answered "unavailable" unless the spike finds a BSE list that can be downloaded. The spec asks for the BSE fallback, so this must be settled before stage 2.

## File structure

| File | Change |
|---|---|
| `phase1/google_auth.py` | Sheets calls |
| `phase1/quotes.py` | New: prices and their status |
| `phase1/instruments.py` | New: securities list and name matching |
| `phase1/portfolio_store.py` | New: confirmed companies and sheet id |
| `phase1/portfolio_chat.py` | New: routing, tool loop, reply checks |
| `phase1/server.py` | Routing branch and the confirm question |
| `phase1/spikes/portfolio_spike.py` | New: live check, run by hand |

---

### Task 1: Sheets calls in google_auth

**Files:**
- Modify: `phase1/google_auth.py`
- Test: `phase1/tests/test_google_sheets.py`

**Interfaces:**
- Produces: `can_use_sheets() -> bool`; `sheet_create(title: str) -> str`; `sheet_write(sheet_id: str, rows: list[list[str]]) -> None`; `sheet_read(sheet_id: str, count: int) -> list[list]`; constant `SYMBOL = re.compile(r"(NSE|BOM|INDEXNSE|INDEXBOM):[A-Z0-9&_-]{1,20}")`.

- [x] **Step 1: Write the failing tests**

```python
import pytest, google_auth, google_fakes

def test_create_uses_india_time(monkeypatch):
    fake = google_fakes.install(monkeypatch); google_fakes.connect()
    fake.route(google_auth.SHEETS_URL, lambda m, u, h, b: google_fakes.json_reply({"spreadsheetId": "abc_1"}))
    assert google_auth.sheet_create("Friday quotes") == "abc_1"
    assert b"Asia/Kolkata" in fake.calls[-1][3]

@pytest.mark.parametrize("symbol", ["=IMPORTXML(1)", "BEL", "NSE:BEL\"", ""])
def test_write_refuses_anything_but_a_symbol(monkeypatch, symbol):
    fake = google_fakes.install(monkeypatch); google_fakes.connect()
    with pytest.raises(google_auth.GoogleError):
        google_auth.sheet_write("abc_1", [[symbol]])
    assert not [c for c in fake.calls if c[1].startswith(google_auth.SHEETS_URL)]

def test_write_accepts_ampersand(monkeypatch):
    fake = google_fakes.install(monkeypatch); google_fakes.connect()
    fake.route(google_auth.SHEETS_URL, lambda m, u, h, b: google_fakes.json_reply({}))
    google_auth.sheet_write("abc_1", [["NSE:M&M"]])
    assert b"GOOGLEFINANCE" in fake.calls[-1][3]

def test_read_refuses_bad_sheet_id(monkeypatch):
    google_fakes.install(monkeypatch); google_fakes.connect()
    with pytest.raises(google_auth.GoogleError):
        google_auth.sheet_read("../x", 2)

def test_sign_in_without_scopes_cannot_use_sheets(monkeypatch):
    google_fakes.connect(scopes=False)
    assert not google_auth.can_use_sheets()
```

- [x] **Step 2: Run** `pytest tests/test_google_sheets.py -q`. Expected: FAIL, `SHEETS_URL` not defined.

- [x] **Step 3: Implement.** Add `sheets.googleapis.com` to `API_HOSTS`, `DRIVE_FILE_SCOPE`, `SHEETS_URL = "https://sheets.googleapis.com/v4/spreadsheets"`. Sheet ids must fullmatch `[A-Za-z0-9_-]+`. `sheet_write` takes rows of one symbol each, builds the row formulas itself, clears `A2:E500`, then PUTs from `A2` with `valueInputOption=USER_ENTERED`. Columns: A symbol, B `price`, C `changepct`, D `name`, E `tradetime`, each `=IFERROR(GOOGLEFINANCE(An,"..."),"")`. `sheet_read` GETs `A2:E{count+1}` with `valueRenderOption=UNFORMATTED_VALUE` and `dateTimeRenderOption=SERIAL_NUMBER`. POST and PUT share one private helper that retries a 401 once, as `post()` does.

- [x] **Step 4: Run** the same tests. Expected: PASS. Then the full suite, to catch a changed host list assertion.

- [x] **Step 5: Commit** `feat: Sheets calls for Friday's own quote sheet`

### Task 2: quotes

**Files:**
- Create: `phase1/quotes.py`
- Test: `phase1/tests/test_quotes.py`

**Interfaces:**
- Consumes: Task 1 functions.
- Produces:
  - `Quote(symbol: str, price: float | None, change_pct: float | None, name: str, time: datetime | None, status: str)`, frozen; status is `fresh`, `closed`, `stale` or `unavailable`.
  - `NIFTY = "INDEXNSE:NIFTY_50"`, `SENSEX = "INDEXBOM:SENSEX"`
  - `get(symbols: list[str], sheet_id: str, now: datetime | None = None) -> dict[str, Quote]` (one write when the symbol list changed, one read)
  - `status_for(time: datetime | None, now: datetime, market_open: bool) -> str`
  - `market_open(now: datetime, nifty_time: datetime | None) -> bool`

- [x] **Step 1: Write the failing tests** (times are IST, 2026-12-30 is a Wednesday)

```python
def test_status():
    now = dt(2026, 12, 30, 11, 0)
    assert quotes.status_for(dt(2026, 12, 30, 10, 45), now, True) == "fresh"
    assert quotes.status_for(dt(2026, 12, 30, 10, 29), now, True) == "stale"
    assert quotes.status_for(dt(2026, 12, 29, 15, 30), now, False) == "closed"
    assert quotes.status_for(None, now, True) == "unavailable"

def test_holiday_is_closed_after_0945():
    now = dt(2026, 12, 30, 9, 45)
    assert not quotes.market_open(now, dt(2026, 12, 29, 15, 30))
    assert quotes.market_open(dt(2026, 12, 30, 9, 30), dt(2026, 12, 29, 15, 30))
    assert not quotes.market_open(dt(2027, 1, 2, 11, 0), None)      # Saturday

@pytest.mark.parametrize("cell", ["", "#N/A", "n/a", None])
def test_bad_price_is_unavailable(monkeypatch, cell):
    fake_sheet(monkeypatch, [["NSE:BEL", cell, 1.0, "Bharat Electronics Ltd", 46386.5]])
    q = quotes.get(["NSE:BEL"], "abc_1", now=dt(2026, 12, 30, 12, 0))["NSE:BEL"]
    assert q.price is None and q.status == "unavailable"

def test_short_row_is_unavailable(monkeypatch):
    fake_sheet(monkeypatch, [["NSE:BEL"]])
    assert quotes.get(["NSE:BEL"], "abc_1")["NSE:BEL"].status == "unavailable"

def test_serial_date():
    # sheet serial: days since 1899-12-30, in the sheet's time zone (Asia/Kolkata)
    assert quotes.from_serial(46386.5) == dt(2026, 12, 30, 12, 0)
```

`fake_sheet(monkeypatch, rows)` is a test helper that replaces `google_auth.sheet_read` and `sheet_write`.

- [x] **Step 2: Run** `pytest tests/test_quotes.py -q`. Expected: FAIL, no module `quotes`.
- [x] **Step 3: Implement** the signatures above plus `from_serial(value: float) -> datetime`. Weekends and before 09:15 or after 15:30 are closed. Use a fixed UTC+05:30 offset.
- [x] **Step 4: Run** the tests. Expected: PASS.
- [x] **Step 5: Commit** `feat: quotes from the sheet with their status`

### Task 3: Live spike (stage 0)

Needs the user: a connected Google account and approval to download the securities list. Stop and report before Task 4 if any check fails.

**Files:**
- Create: `phase1/spikes/portfolio_spike.py`
- Modify: the spec, a short "Spike results" section

- [x] **Step 1: Write the script.** It creates a sheet titled `Friday quotes spike`, writes `NSE:BEL`, `NSE:RELIANCE`, `NSE:LIQUIDBEES`, `NSE:M&M`, `INDEXNSE:NIFTY_50`, `INDEXBOM:SENSEX`, reads them, and prints symbol, price, change, name and quote time. No holdings.
- [x] **Step 2: Run** it three times, ten minutes apart, in market hours. Expected: no scope or 403 error, a price and a time for each. Record delays and empty cells.
- [x] **Step 3: Ask before downloading** `https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv`. Confirm it downloads, and that it has symbol, company name and ISIN columns. Record the real header names and size. Look for the BSE equivalent and the ETF list.
- [x] **Step 4: Check** `llama-server` lists the selected local model with tools (`local_chat.supports_tools`).
- [x] **Step 5: Record** the results in the spec and commit `docs: portfolio spike results`.

The CDSL mail check belongs to the stage 3 plan and the news feed check to stage 5.

### Task 4: instruments

**Files:**
- Create: `phase1/instruments.py`
- Test: `phase1/tests/test_instruments.py`

**Interfaces:**
- Produces: `Instrument(isin: str, symbol: str, name: str)` (symbol like `NSE:BEL`); `parse(csv_text: str) -> list[Instrument]`; `match(spoken: str, items: list[Instrument]) -> list[Instrument]` (at most 3, exact symbol or name first); `listed(now: datetime | None = None) -> list[Instrument]` (cached in `data\instruments.csv`, refreshed after 30 days, the old copy kept when a download fails); `LIST_URL`.

- [x] **Step 1: Write the failing tests**, with invented ISINs and header names as the spike recorded them

```python
CSV = ("SYMBOL,NAME OF COMPANY, ISIN NUMBER\n"
       "BEL,Bharat Electronics Limited,INE000000001\n"
       "RELIANCE,Reliance Industries Limited,INE000000002\n"
       "RPOWER,Reliance Power Limited,INE000000003\n")

def test_parse_strips_headers():
    assert instruments.parse(CSV)[0] == instruments.Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")

def test_symbol_wins():
    assert [i.symbol for i in instruments.match("bel", instruments.parse(CSV))] == ["NSE:BEL"]

def test_shared_word_gives_every_candidate():
    assert len(instruments.match("reliance power or industries", instruments.parse(CSV))) >= 2
    assert [i.symbol for i in instruments.match("reliance", instruments.parse(CSV))] == ["NSE:RELIANCE", "NSE:RPOWER"]

def test_unknown_name():
    assert instruments.match("zzz", instruments.parse(CSV)) == []
```

"RELIANCE" as an exact symbol must not hide the other Reliance companies: a word that also starts another company's name returns all of them.

- [x] **Step 2: Run** `pytest tests/test_instruments.py -q`. Expected: FAIL.
- [x] **Step 3: Implement** with `csv`, `difflib` and `urllib.request` (10 s timeout). No new packages.
- [x] **Step 4: Run** the tests. Expected: PASS.
- [x] **Step 5: Commit** `feat: securities list and company name matching`

### Task 5: portfolio_store

**Files:**
- Create: `phase1/portfolio_store.py`
- Modify: `phase1/tests/conftest.py` (point `portfolio_store.FILE` and `instruments.CACHE` at `tmp_path`)
- Test: `phase1/tests/test_portfolio_store.py`

**Interfaces:**
- Produces: `FILE`; `load() -> dict` (`{"version": 1, "sheet_id": "", "instruments": {}}` when missing); `save(data: dict) -> None`; `known() -> list[Instrument]`; `confirm(item: Instrument) -> None`; `sheet_id() -> str` (creates the sheet once); `class StoreError(Exception)`.

- [x] **Step 1: Write the failing tests**

```python
def test_confirm_is_kept_and_encrypted():
    portfolio_store.confirm(Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited"))
    assert [i.symbol for i in portfolio_store.known()] == ["NSE:BEL"]
    assert b"BEL" not in portfolio_store.FILE.read_bytes()

def test_damaged_file_is_an_error_and_is_not_overwritten():
    portfolio_store.FILE.parent.mkdir(parents=True, exist_ok=True)
    portfolio_store.FILE.write_bytes(b"junk")
    with pytest.raises(portfolio_store.StoreError):
        portfolio_store.load()
    assert portfolio_store.FILE.read_bytes() == b"junk"

def test_sheet_is_created_once(monkeypatch):
    calls = []
    monkeypatch.setattr(google_auth, "sheet_create", lambda title: calls.append(title) or "abc_1")
    assert portfolio_store.sheet_id() == portfolio_store.sheet_id() == "abc_1"
    assert calls == ["Friday quotes"]
```

- [x] **Step 2: Run** `pytest tests/test_portfolio_store.py -q`. Expected: FAIL.
- [x] **Step 3: Implement** with `google_auth.protect`/`unprotect`, writing to a `.tmp` file then `os.replace`. `FILE = google_auth.DATA / "portfolio.bin"`.
- [x] **Step 4: Run** the tests. Expected: PASS.
- [x] **Step 5: Commit** `feat: protected store for confirmed companies`

### Task 6: portfolio_chat

**Files:**
- Create: `phase1/portfolio_chat.py`
- Test: `phase1/tests/test_portfolio_chat.py`

**Interfaces:**
- Consumes: `quotes.get`, `instruments.match`/`listed`, `portfolio_store`, `local_chat.request`, `llama.reply`/`assistant_message`/`tool_message`.
- Produces:
  - `match(text: str, known: list[Instrument], listed: list[Instrument], recent: bool) -> str | None` returning `strong`, `weak` or `None`
  - `Result(reply: str, table: str, confirm: Instrument | None, choices: list[Instrument])`
  - `run(text: str, level: str, model: str, hinglish: bool, unlocked: bool) -> Result | None` (`None` only for a weak match with no tool call)
  - `check_reply(reply: str, facts: str, asked: str) -> bool`
  - Tools: `stock_status(name: str)`, `market_status()`

Strong words: `portfolio`, `holding`, `holdings`, `demat`, `sell price`, `buy price`, `पोर्टफोलियो`, plus any known company's name or symbol. Weak: `market`, `share`, `shares`, `stock`, `nifty`, `sensex`, `शेयर`, `बाज़ार`, or a listed company's name. `recent=True` (a portfolio turn under 2 minutes ago) makes any match at least `strong`.

- [x] **Step 1: Write the failing tests**

```python
def test_levels():
    bel = [Instrument("INE000000001", "NSE:BEL", "Bharat Electronics Limited")]
    assert portfolio_chat.match("BEL ka kya haal hai", bel, bel, False) == "strong"
    assert portfolio_chat.match("aaj portfolio kaisa hai", [], [], False) == "strong"
    assert portfolio_chat.match("market ka kya status hai", [], [], False) == "weak"
    assert portfolio_chat.match("what a lovely day", bel, bel, False) is None

@pytest.mark.parametrize("reply,ok", [
    ("BEL ₹2,850 par hai", True), ("BEL २८५० par hai", True), ("BEL 2850.40 par hai", True),
    ("BEL 2870 par hai", False), ("BEL 2850 par hai, 5% upar", False)])
def test_numbers(reply, ok):
    assert portfolio_chat.check_reply(reply, "NSE:BEL price 2850.40 change 1.2", "BEL ka haal") is ok

def test_advice_is_rejected():
    assert not portfolio_chat.check_reply("Abhi khareed lo", "NSE:BEL price 2850", "BEL?")

def test_weak_without_tool_call_is_handed_back(model_says):
    model_says(content="hello", calls=[])
    assert portfolio_chat.run("share this joke", "weak", "m", True, True) is None

def test_strong_without_tool_call_stays_local(model_says):
    model_says(content="", calls=[])
    assert portfolio_chat.run("mera portfolio", "strong", "m", True, True).reply

def test_invented_number_is_replaced(model_says, quotes_say):
    quotes_say("NSE:BEL", 2850.0, at="11:00")
    model_says(calls=[("stock_status", {"name": "BEL"})], then="BEL 2999 par hai")
    result = portfolio_chat.run("BEL ka haal", "strong", "m", True, True)
    assert "2999" not in result.reply and "2,850" in result.reply and "11:00" in result.reply

def test_new_company_asks_first(model_says, quotes_say):
    model_says(calls=[("stock_status", {"name": "BEL"})], then="")
    result = portfolio_chat.run("BEL share ka bhav", "weak", "m", True, True)
    assert result.confirm.symbol == "NSE:BEL" and not portfolio_store.known()

def test_locked_shows_no_stock(model_says):
    result = portfolio_chat.run("BEL ka haal", "strong", "m", True, False)
    assert "BEL" not in result.reply

def test_no_web_tool_is_offered(model_says):
    sent = model_says(content="", calls=[])
    portfolio_chat.run("mera portfolio", "strong", "m", True, True)
    assert {t["function"]["name"] for t in sent[0]["tools"]} == {"stock_status", "market_status"}
```

`model_says` and `quotes_say` are fixtures in the test file that replace `local_chat.request` and `quotes.get`.

- [x] **Step 2: Run** `pytest tests/test_portfolio_chat.py -q`. Expected: FAIL.
- [x] **Step 3: Implement.** At most 3 model rounds. A name not yet confirmed returns a `Result` with `confirm` (one candidate) or `choices` (several), before any price is read. `table` is built from the `Quote` objects, not from the model. Append "as of HH:MM" in code; a company whose sheet name does not share the confirmed company's first word is unavailable. When the model does not support tools or is not loaded, a strong match returns a plain "local model is not ready" reply. In stage 1, `portfolio` questions answer that holdings are not set up yet.
- [x] **Step 4: Run** the tests. Expected: PASS.
- [x] **Step 5: Commit** `feat: portfolio questions on the local model with checked replies`

### Task 7: server routing and the confirm question

**Files:**
- Modify: `phase1/server.py` (before the `elif rcmd` branch in `handle`; `_answer_ask`)
- Test: `phase1/tests/test_portfolio_server.py`

**Interfaces:**
- Consumes: `portfolio_chat.match`/`run`, `portfolio_store.confirm`, `self.asks.open`.
- Produces: ask kinds `portfolio_confirm` (yes saves `asked["instrument"]` and answers the stored text) and `self.last_portfolio_at`.

- [x] **Step 1: Write the failing tests**, on the same server harness `test_mail_groups_server.py` uses:
  - `test_strong_match_never_reaches_claude`: engine `claude`, "BEL ka haal" with BEL confirmed; `_ask_claude`, `_ask_local` and `chatgpt.ask` are never called.
  - `test_local_failure_does_not_fall_back`: `run` raises `local_chat.LocalError`; reply is the error text; no other engine called.
  - `test_turn_is_private_and_not_logged`: both saved turns have `private`; `self.log` not called.
  - `test_ask_claude_about_portfolio_is_refused`: "ask Claude about my portfolio" opens no send question.
  - `test_yes_saves_no_drops`: after a confirm question, "yes" saves the company; "no" does not; an unrelated request drops it and saves nothing.
  - `test_weak_without_tool_goes_to_engine`: `run` returns `None`; the selected engine answers once.
- [x] **Step 2: Run** `pytest tests/test_portfolio_server.py -q`. Expected: FAIL.
- [x] **Step 3: Implement** one branch: `match` first, then `run` in a thread. Set `private = True` and append both turns with `private: True` through `conversations.append`. Spoken text is `reply`; `shown` is reply plus table.
- [x] **Step 4: Run** the full suite. Expected: PASS.
- [x] **Step 5: Commit** `feat: route portfolio questions to the local model`

### Task 8: version, documents, live check

**Files:**
- Modify: `phase1/turnlog.py:31`, the three version asserts (`test_one_breath.py`, `test_profile.py`, `test_turnlog.py`), `CHANGELOG.md`, `README.md`, `docs/PLAN.md`, the privacy page on the `gh-pages` branch

- [x] **Step 1:** Set `0.2.64` (one above the highest) and add `## v0.2.64 (branch `feat/v0.2.61-portfolio-quotes`)` to the top of `CHANGELOG.md`.
- [x] **Step 2:** Privacy page: tickers go to a Google Sheet that Friday creates; a securities list is downloaded from NSE. Publishing it needs the user's yes.
- [x] **Step 3:** Run the full suite. Expected: PASS.
- [ ] **Step 4:** Live, with the user: with engine set to Claude, say "market ka kya status hai?" and "BEL ka kya haal hai?". Expected: confirm question for BEL, then a price with its time, and the local model label on the reply.
- [x] **Step 5: Commit** `docs: v0.2.64 portfolio quotes`
