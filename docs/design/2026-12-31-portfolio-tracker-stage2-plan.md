# Portfolio tracker: stage 2 implementation plan (holdings, levels, backup)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development with superpowers:test-driven-development. A Haiku subagent implements each task; the orchestrator reviews each one. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Add and correct holdings, average buy price, sell target and watch levels by voice or typing, ask how the portfolio and each level stand, and keep a restorable backup in Drive.

**Architecture:** `portfolio_store` holds the data. The local model only picks tools and arguments; new modules `portfolio_change` (proposals and read-backs) and `portfolio_report` (arithmetic and sentences) write every word about holdings and levels. `portfolio_backup` uses new Drive calls in `google_auth`. `server.py` adds one confirm question, one pending "which account?" slot and two whole-sentence commands.

**Tech stack:** Python 3.12, standard library, Google Sheets and Drive v3, llama-server tool calling, pytest.

**Spec:** `docs/design/2026-12-30-portfolio-tracker-design.md`

**Status:** Approved by the user on 2026-12-31, with the seven decisions below. Starts after `feat/voice-mute` is merged; Task 1 fixes the pause leak if it is still there.

**Built in v0.2.99.** Checked against the code on 31 December 2026. Ticked boxes mean the deliverable is in the merged code; on 31 December 2026 the new test file was run against the code from just before its feature, and failed there (whether it was seen to fail at the time is not recorded). Task 9 (BSE list) was dropped for the sheet lookup. The other open boxes have no record: enabling the Drive API and a live backup and restore (plan item 0.8).

## Checked against the code (2026-12-31)

Read on `feat/voice-mute` at `1df9e58`, not merged yet.

| Finding | Effect on this plan |
|---|---|
| `_keep_interrupted` (server.py:4230) saves a paused turn's question and spoken text **without** `private`. `conversations.append` sends anything not private to cloud engines. A paused portfolio or mail reply leaks. | Task 1, unless voice-mute fixes it before merging |
| `phase1\data` has no securities list on this PC, so `instruments.cached()` is empty. "mere paas 50 BEL hai", "BEL ka sell target 450 rakho" and the "daily track" sentence then match nothing and go to the general engine. | Task 6: change words are a strong match without any list |
| `kb_commands.match` takes "remember that I have 50 BEL shares", and the memory branch runs before portfolio. | Task 8: a change request wins over memory |
| "BEL 450 pe aaye to yaad dilana" is a timer reminder to `reminders.is_request`. | Tasks 6 and 8 |
| A bare "1234" matches no parser, and the only follow-up mechanism is yes/no (`websearch.Asks`). "save karo" is not a yes to it. | Task 8: pending account slot and save words |
| `portfolio_chat.ADVICE` rejects "buy", "sell" and "target", so a model sentence about levels is always dropped. | Code writes level answers |
| Drive API: a live read-only call returned 403 `accessNotConfigured` for the owner's Cloud project. | Task 0 |
| Tests redirect `portfolio_store.FILE`, `instruments.CACHE` and `ETF_CACHE` (conftest.py:170). | New files need the same |

## Decisions for you to approve

1. **Code writes every holding and level answer.** The design chose a model-written reply, but its checks miss a right number on the wrong stock, and "above" said for "below". Quote-only answers keep the model's words, with a new per-stock number check.
2. **BSE-only companies:** use BSE's daily bhavcopy file (ISIN, scrip code, name) as a second list, quoted as `BOM:<code>`. The file name and headers are **not verified**; Task 9 asks you before downloading one.
3. **Full name giving three candidates:** not reproduced (no list here). Task 6 treats "and"/"&", "Co"/"Company" and "Corp"/"Corporation" as the same and drops words like "share" and "bhav". If you remember the name that did it, tell me.
4. **Hindi replies:** code-built replies are Devanagari Hindi for a Hindi or Hinglish question, English otherwise.
5. **Newer backup:** Friday never overwrites it and offers only restore. To discard it, you rename or delete the file in Drive yourself.
6. **One levels set per company**, not per account (as in the design). "Near" is within 2% of the level.
7. **Privacy page:** it must name the backup file before this ships. I show the wording; publish only after your yes.

## Global constraints

- Portfolio data goes to the local model only. Never Claude, ChatGPT or web search. Portfolio turns are stored private and not logged.
- Nothing is saved without a yes. No trading, no advice. "unavailable" instead of a guess.
- Google is reached only through `google_auth.py`. No new scope (`drive.file`). No new Python packages.
- Ask before any download or publishing. Do not build the Market Analyst connection.
- Branch `feat/portfolio-holdings` from `origin/main`. Never edit the version or `CHANGELOG.md`; add `changelog.d/feat-portfolio-holdings.md`.
- Do not restart Friday or switch the main folder's branch.
- Tests from `phase1`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` (in a worktree, use the main folder's `phase1\.venv`).

## Review focus

1. "maine 10 aur BEL kharide" when 50 are held: the read-back shows old and new quantity, so a model that sends 10 is visible. Test in Task 4.
2. A number the user did not say (model invents or converts it): refused, not proposed. Task 4.
3. One holding unavailable in a summary: it is named and left out of the total, never counted as 0. Task 5.
4. The yes arrives after the 30 seconds, or another request comes first: nothing is saved. Task 8.
5. Local file lost, then a new holding added before restoring: the Drive backup is not overwritten. Task 3.

## Files

| File | Change |
|---|---|
| `phase1/portfolio_store.py` | Accounts, holdings, levels, watches, revision |
| `phase1/google_auth.py` | Drive find, create, update, read |
| `phase1/portfolio_backup.py` | New |
| `phase1/portfolio_change.py` | New: proposals, checks, read-back, apply |
| `phase1/portfolio_report.py` | New: positions, totals, sentences, `indian` |
| `phase1/portfolio_chat.py` | New tools, routing, Hindi strings |
| `phase1/instruments.py` | Name normalising, BSE list |
| `phase1/server.py` | Confirm, pending account, backup and restore, order, private pause |

---

### Task 0: Before code (no subagent)

- [x] `feat/voice-mute` is merged into `origin/main`. Stop if not.
- [x] Recheck the "Checked against the code" table and every name used below against merged `main`; fix the plan and drop Task 1 if already fixed.
- [x] Create the worktree and branch with superpowers:using-git-worktrees; copy this plan into it.
- [ ] Run the full suite for a baseline. Record the pass count.
- [ ] User enables the Drive API: open https://console.developers.google.com/apis/api/drive.googleapis.com/overview with the account that owns the project, press **Enable**, wait a few minutes. No reconnect needed. Only Task 10 needs it.

### Task 1: A paused private reply stays private

**Files:** Modify `phase1/server.py`. Test `phase1/tests/test_pause_server.py`.

**Interfaces:** Produces `Friday._reply_private: bool`, false at the start of each turn, true when the turn is `private` or `keep_private`.

- [x] **Step 1: Failing test** `test_a_paused_private_reply_is_not_saved_again`: set `j.pause_hold = True`, `j._reply_private = True`, `j._reply_question = "BEL ka haal"`, `j._reply_taken = ["BEL 450"]`, `j._reply_done = 1`; call `j._keep_pause()`, then `j._keep_interrupted(j.kept)` with `conversations.append` recorded. Assert nothing was appended. A second case with `_reply_private = False` still appends both turns.
- [x] **Step 2:** Run; expect FAIL (two turns appended).
- [x] **Step 3:** `_keep_pause` passes empty `question` and `spoken` to `Kept` when `_reply_private`; keep the unspoken sentences. Set the flag in `handle`.
- [x] **Step 4:** Run `test_pause_*.py`; expect PASS. **Commit** `fix: a paused private reply is never saved as an ordinary turn`.

### Task 2: Store

**Files:** Modify `phase1/portfolio_store.py`. Test `phase1/tests/test_portfolio_store.py`.

**Interfaces:**
- `Holding(account: str, isin: str, symbol: str, company: str, quantity: Decimal, as_of: str)`, `Levels(symbol: str, buy: float | None, sell: float | None)`, `Watch(symbol: str, reference: float, time: str, drop_percent: float, state: str = "armed")`, all frozen.
- `accounts() -> dict[str, str]` (last four digits to broker name), `holdings() -> list[Holding]`, `levels() -> dict[str, Levels]`, `watches() -> dict[str, Watch]`
- `set_holding(item: Instrument, account: str, quantity: Decimal, account_name: str = "") -> None` (0 removes the holding)
- `set_levels(item: Instrument, buy: float | None, sell: float | None) -> None` (None keeps the old value)
- `set_watch(item: Instrument, reference: float, time: str, drop_percent: float) -> None`, `unwatch(symbol: str) -> bool`
- `export() -> dict`, `restore(data: dict) -> None`, `revision() -> int`, `backup_revision() -> int`, `mark_backed_up(revision: int) -> None`

`VERSION = 2`. Holdings are keyed by account and ISIN (symbol when the ISIN is empty). Quantities are stored as strings. Every change to exported content adds 1 to `revision`, including `confirm`. Each setter also records the company in `instruments`. `export` leaves out `backup_revision`. `restore` validates the shape, copies the old file to `portfolio.bin.before-restore`, keeps a local `sheet_id` when there is one, and sets `backup_revision` to the restored `revision`.

- [x] **Step 1: Failing tests** (with `BEL` an `Instrument` as in the existing file):
  - `test_a_version_1_file_loads_with_no_holdings`: save `{"version":1,"sheet_id":"s","instruments":{}}`; `holdings() == []`, `levels() == {}`, `revision() == 0`.
  - `test_same_account_and_isin_is_corrected_not_added`: set 50 then `Decimal("12.5")`; one holding, quantity `Decimal("12.5")`.
  - `test_two_accounts_hold_the_same_company`: two holdings.
  - `test_quantity_zero_removes`.
  - `test_set_levels_keeps_the_other_level`: set sell 450, then buy 300; both present.
  - `test_every_change_raises_the_revision`.
  - `test_export_restore_round_trip`, `test_restore_refuses_a_bad_shape_and_changes_nothing` (`{"holdings": "x"}` raises `StoreError`).
- [x] Steps 2 to 4: see them fail, implement, see them pass. **Commit** `feat: store holdings, levels and watches`.

### Task 3: Drive calls and backup

**Files:** Modify `phase1/google_auth.py`; create `phase1/portfolio_backup.py`. Test `phase1/tests/test_google_drive.py`, `test_portfolio_backup.py`.

**Interfaces:**
- `google_auth.drive_find(name: str) -> dict | None` (`{"id": str, "revision": int}`, the highest revision if several)
- `google_auth.drive_create(name: str, data: dict, revision: int) -> str`, `drive_update(file_id: str, data: dict, revision: int) -> None`, `drive_read(file_id: str) -> dict`
- `DRIVE_URL = "https://www.googleapis.com/drive/v3/files"`, `DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"`
- `portfolio_backup.NAME = "Friday portfolio backup.json"`, `backup() -> tuple[str, str]` (status `saved`, `newer` or `failed`, message), `remote() -> dict | None`, `restore() -> int` (holdings restored)

Upload is `uploadType=multipart` with metadata `name`, `mimeType: application/json`, `appProperties: {"revision": "<n>"}`; update is `PATCH`. The Drive helper uses `_send` directly (as `_sheet_change` does), so a 403 keeps its reason: `accessNotConfigured` becomes "The Google Drive API is off in your Cloud project. Enable it in Google Cloud Console, then try again." The rules of `_sheets_ready` apply (personal mode, `drive.file`, `SHEET_ID` pattern), with a backup wording.

- [x] **Step 1: Failing tests** with `google_fakes.install` and `google_fakes.connect`:
  - `test_create_sends_name_and_revision`, `test_find_escapes_the_name_and_skips_trash` (`trashed=false` in the URL), `test_bad_file_id_is_refused_before_any_call`, `test_drive_off_says_so`.
  - `test_first_backup_creates_the_file`, `test_next_backup_updates_it`, `test_newer_remote_is_never_written` (remote revision 7, `backup_revision` 0: status `newer`, no POST or PATCH), `test_failure_is_returned_not_raised`, `test_restore_brings_back_holdings`.
- [x] Steps 2 to 4. `backup()` returns `newer` when `remote["revision"] > portfolio_store.backup_revision()`. **Commit** `feat: back up the portfolio to a Drive file`.

### Task 4: Change proposals

**Files:** Create `phase1/portfolio_change.py`. Test `phase1/tests/test_portfolio_change.py`.

**Interfaces:**
- `Change(kind: str, item: Instrument, account: str = "", account_name: str = "", quantity: Decimal | None = None, buy: float | None = None, sell: float | None = None, drop: float | None = None, reference: float | None = None, time: str = "")`, kind `holding`, `levels`, `watch` or `unwatch`
- `Refused(reply_en: str, reply_hi: str)` (exception)
- `propose(kind: str, item: Instrument, args: dict, said: str, quote: Quote | None = None) -> Change`
- `account_from(text: str, accounts: dict[str, str]) -> str` (four digits or a stored broker name, else "")
- `command(text: str) -> str | None`: `"backup"` or `"restore"` for the whole sentences "backup portfolio", "portfolio backup karo", "restore portfolio", "portfolio restore karo" and their Devanagari forms
- `readback(changes: list[Change], hindi: bool) -> str` (ends "Save?" or "Save करूँ?"), `apply(changes: list[Change]) -> None`, `saved_line(changes, hindi: bool) -> str`

Rules: every number in `args` must appear in `said` (commas removed, Devanagari digits converted). Quantity is 0 or more with at most 4 decimals; prices are above 0; drop is above 0 and below 100, default 10. An account the user did not say is used only when exactly one account is stored; otherwise `account` stays "" for the server to ask. A watch needs a `fresh` or `closed` quote; its price is the reference.

- [x] **Step 1: Failing tests:**
  - `test_readback_shows_old_and_new_quantity`: held 50, propose 60: reply contains "50" and "60".
  - `test_a_number_the_user_did_not_say_is_refused`: args quantity 10, said "BEL add karo".
  - `test_devanagari_and_comma_numbers_are_accepted` ("२,८५०" for 2850).
  - `test_account_is_taken_from_the_only_account`, `test_account_is_left_empty_with_two`.
  - `test_watch_reads_back_reference_time_and_trigger`: reference 2850, drop 10: "2,850", the time, "2,565".
  - `test_watch_on_unavailable_quote_is_refused`.
  - `test_propose_writes_nothing`, `test_apply_writes_all`.
  - `test_command_takes_only_the_whole_sentence`.
- [x] Steps 2 to 4. **Commit** `feat: portfolio changes are proposed and read back`.

### Task 5: Positions, totals and sentences

**Files:** Create `phase1/portfolio_report.py`; move `indian` there and import it into `portfolio_chat`. Test `phase1/tests/test_portfolio_report.py`.

**Interfaces:**
- `NEAR_PERCENT = 2.0`, `indian(value: float) -> str`
- `position(price: float, level: float, kind: str) -> tuple[str, float]`: state `above`, `near` or `below`, and the signed percent from the level. For `sell`, `price >= level` is `above`; below it, within 2% is `near`. For `buy`, within 2% on either side is `near`.
- `summary(holdings, quotes: dict[str, Quote], levels) -> Summary(value: float, day_change: float, gain: float | None, priced: int, with_cost: int, total: int, unavailable: list[str], accounts: list[str], time: str)`
- `summary_text(s: Summary, hindi: bool) -> str`, `level_text(label: str, quote: Quote, levels: Levels | None, quantity: Decimal, hindi: bool) -> str`, `summary_table(holdings, quotes, levels) -> str`

Day change per holding is `quantity * price * c / (100 + c)`. Gain covers only holdings with a buy price, and the text says "N of M" when not all have one. `time` is the oldest quote time used.

- [x] **Step 1: Failing tests:** `position(449, 450, "sell")[0] == "near"`, `(450, 450, "sell")` `above`, `(440, 450, "sell")` `below`, `(305, 300, "buy")` `near`, `(330, 300, "buy")` `above`; a two-stock summary with exact value, day change and gain; `test_unavailable_stock_is_named_and_not_counted`; `test_all_unavailable_gives_no_total`; `test_no_buy_price_gives_no_gain`; Hindi text contains Devanagari and the same numbers as English.
- [x] Steps 2 to 4. **Commit** `feat: portfolio totals and level positions`.

### Task 6: Routing, names and per-stock check

**Files:** Modify `phase1/portfolio_chat.py`, `phase1/instruments.py`. Test `test_portfolio_chat.py`, `test_instruments.py`.

**Interfaces:**
- `portfolio_chat.change_request(text: str) -> bool`; `match()` returns `strong` when it is true
- `instruments.normal_words(name: str) -> list[str]`: `&` to `and`; `company` to `co`; `corporation`, `corpn` to `corp`; drops `limited ltd india indian the share shares stock bhav price ka ki ke`
- `check_reply_bound(reply: str, facts: dict[str, str]) -> bool` (label to fact line)

`change_request` covers, with no company list: "sell target", "buy price", "average price/cost", "watchlist", a number before "share(s)/unit(s)/शेयर", "mere paas <number>", "account <4 digits>", "track kar…", a percent with "niche/neeche/below/down/गिर/नीचे", and "<number> pe/par/पर aaye/aa jaye/आए".

- [x] **Step 1: Failing tests:** parametrised `match(text, [], [], False) == "strong"` for "Reliance ko daily track karoge? 10% niche aye to bata dena", "mere paas 50 BEL hai", "BEL ka sell target 450 rakho", "add 50 BEL to account 1234", "BEL 450 pe aaye to yaad dilana"; `match("what time is it", [], [], False) is None`; "Mahindra and Mahindra" picks `NSE:M&M` alone from a list that also has "Mahindra & Mahindra Financial Services Limited"; `check_reply_bound` rejects BEL's price written beside "RELIANCE", and a numbered sentence naming no stock when two are shown.
- [x] Steps 2 to 4. `check_reply_bound` splits on sentence ends and newlines; a sentence with a number must name exactly one label (or only one is shown) and pass `check_reply` against that fact. Used when two or more are shown. **Commit** `feat: change requests stay local; names and numbers bound to one company`.

### Task 7: Tools in the local loop

**Files:** Modify `phase1/portfolio_chat.py`. Test `test_portfolio_chat.py`.

**Interfaces:**
- Consumes Tasks 4 and 5.
- New tools: `portfolio_summary()`, `set_holding(name, account?, quantity, buy_price?)`, `set_levels(name, buy?, sell?)`, `watch(name, drop_percent?)`, `unwatch(name)`
- `Result` gains `changes: list[Change]` and the `ask` value `"account"`

All change calls in one turn are collected into one read-back. Change tools and `portfolio_summary` are offered only when unlocked; `private_question` is true for a change request. When the summary tool ran, or a company shown has a holding or level, the reply comes from `portfolio_report` and the model's words are dropped. Remove the `HOLDINGS` line. Give every fixed string (`NOT_READY`, `ASK_NAME`, which one, do you mean, not on the list, unavailable) an English and a Devanagari form, chosen by `hinglish`.

- [x] **Step 1: Failing tests** with the existing `model_says` fixture (extend it if a test needs two different tool calls): the summary tool gives code text with the computed total; a model sentence "BEL is above your sell price" for a price below it never appears; two change calls give one `changes` list and write nothing; a locked change request returns `ask == "unlock"` and calls no model; a missing account with two stored gives `ask == "account"`; a Hindi question gives a Devanagari unavailable line; an unconfirmed company in a change asks "Do you mean X?" first.
- [x] Steps 2 to 4. Update the existing tests that expect the `HOLDINGS` line. **Commit** `feat: portfolio summary and change tools for the local model`.

### Task 8: Server

**Files:** Modify `phase1/server.py`. Test `test_portfolio_server.py`.

**Interfaces:**
- `PORTFOLIO_ASKS` gains `portfolio_change` and `portfolio_restore`
- `Friday.portfolio_pending: tuple[list[Change], bool, float] | None` (changes, hindi, monotonic), `PENDING_ACCOUNT_SECONDS = 60`

Behaviour: a `change_request` turns `memory_here` off and skips the reminder branch. A pending account is read before other branches; anything else drops it. Yes to `portfolio_change` also accepts "save", "save karo", "सेव करो" (in `_answers_yes` and in `handle`, as `unlock_yes` is). After `apply`, run `backup()` in a worker thread; `failed` or `newer` adds one line to "Saved on this PC.". Restore needs unlock and a yes. A portfolio question with no local file and a remote backup offers restore first. All these turns are stored private.

- [x] **Step 1: Failing tests** with the existing `portfolio`, `locked`, `env` and `ask` fixtures: yes saves and backs up; no, another request, and a 61-second-old account answer save nothing; "1234" after the account question opens the read-back; "remember that I have 50 BEL shares" opens a change, not a memory; with `settings.engine` claude, each change phrase builds no Claude or ChatGPT call; "ask Claude" about "mere paas 50 BEL hai" is refused; restore runs only on yes; no conversation turn lacks `private`; nothing is logged.
- [x] Steps 2 to 4, then the full suite. **Commit** `feat: add and correct holdings by voice or typing`.

### Task 9: BSE fallback (asks before downloading)

**Files:** Modify `phase1/instruments.py`, `phase1/tests/conftest.py`. Test `test_instruments.py`.

- [ ] **Step 1:** Ask the user, stating the exact URL, file name and size. Candidate, unverified: BSE's equity bhavcopy CSV on bseindia.com. Download one copy outside the repository and record its headers in the spec under "Spike results". If there is no suitable file, stop and bring it back.
- [ ] **Step 2: Failing tests** built from the recorded headers: `parse_bse(text) -> list[Instrument]` gives `Instrument(isin, "BOM:<code>", name)`; `listed()` leaves out a BSE row whose ISIN is on NSE; a failed download keeps NSE results; the label of a `BOM:` company is its name, not the code.
- [ ] Steps 3 and 4: `BSE_CACHE` with the 30-day rule, redirected in conftest. **Commit** `feat: BSE list for companies not on NSE`.

### Task 10: Docs, live check, finish

- [x] `changelog.d/feat-portfolio-holdings.md`: one bullet each for holdings and levels, portfolio questions, Drive backup, BSE companies (only if Task 9 landed).
- [x] Update the design: code writes holding and level replies; a newer backup is restore-only.
- [x] Show the privacy wording (backup file, its contents, how to delete it). Publish to `gh-pages` only after a yes.
- [ ] With the Drive API enabled, one live backup and restore with invented holdings, using a temporary data folder, not the real `portfolio.bin`. Ask first; delete the test file from Drive afterwards only with a yes.
- [x] superpowers:verification-before-completion, then superpowers:finishing-a-development-branch: open a PR only.

## Fit with the owner's voice

Not built. Every change and restore goes through `asks.open(self._with_print(...))`, so the spoken yes is checked like the others, and the later owner gate covers these turns as private items. The pending account answer grants nothing by itself: a read-back and a yes still follow.

## Not in this stage

CDSL import (3), alerts and the drop or target announcements (4), news (5).
