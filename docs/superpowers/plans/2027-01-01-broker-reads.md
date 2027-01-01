# Broker Reads by Voice Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The owner asks about their Upstox and Zerodha accounts in their own words and Friday reads the answer, without anything that executes.

**Architecture:** `brokers.py` gets a fixed table of read calls behind the allow-list. A separate local picker (`broker_ask.py`) turns a sentence into a topic and broker; pure code (`broker_answers.py`, `broker_style.py`) writes the answer and decides whether it is spoken; `server.py` runs it in the background and watches Zerodha triggers.

**Tech Stack:** Python, standard library for brokers, pytest, llama-server (Gemma) for the picker, the existing HUD pages.

**Spec:** `docs/superpowers/specs/2027-01-01-broker-reads-design.md` (the call table, what each answer says, reply types). Read it with this plan.

## Global Constraints

* Nothing places, changes or cancels an order, GTT or alert; no money moves; no `logout` or `permissions` mode.
* Every broker call is one exact entry of the spec's table. Only `from`, `page_number`, the IPO `status` and `ipoId` vary, each type and range checked.
* Broker data goes to no model, is never logged or stored, and none is in the repository. Errors carry step, status and type only.
* The picker gets the sentence only and uses `settings.DEFAULT_LOCAL_MODEL` on llama-server.
* Personal computer only; Windows Hello unlock before any account read or detail.
* Tests fake the brokers, the picker and the voice print. No test or agent signs in or calls a broker.
* Run from `phase1\`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` (the main folder's `.venv` by full path).
* No version or `CHANGELOG.md` edit; note in `changelog.d/feat-broker-reads.md`; PR opened, not merged; Friday is not restarted.

## Review Focus

* "Buy 10 BEL on Zerodha" or "cancel that order": the fixed refusal or ordinary handling, and no broker call (Tasks 3, 6).
* A sentence that only sounds like an account word ("cancel my medicine order", "price alerts"): goes where it goes today (Tasks 3, 6).
* Office hours that cross midnight, and start equal to end: 22:00 to 06:00 is silent at 23:00 and 05:00; equal times are never silent (Task 5).
* A GTT already told, then read again every 5 minutes or after a new sign-in the same run: told once (Task 7).
* A broker reply with a missing or non-numeric amount: "couldn't read", never a zero or a wrong total (Task 4).

---

### Task 1: Shape script (the owner runs it)

**Files:** Create `phase1/spikes/broker_shape_spike.py`, `phase1/tests/test_broker_shape_spike.py`

**Interfaces:** Produces `shape(value) -> object`: dicts keep keys matching `[a-z][a-z0-9_]{0,40}` (others become `"<key>"`), lists keep the shape of their first item as `[shape]`, every leaf becomes its type name.

- [ ] Test: `shape({"pnl": 12.5, "NSE:BEL": 1, "rows": [{"a": "secret"}]}) == {"pnl": "float", "<key>": "int", "rows": [{"a": "str"}]}`, and no value string appears in `json.dumps` of the result. See it fail.
- [ ] Write the script: sign in as `broker_tools_spike.py` does; make each call of the spec's table once, its fixed arguments spelled out in the script (use the session's `_rpc`, as the existing spike does); `ipoId` from the first listed IPO; print the topic, the tool, and `shape()` of the parsed JSON; on error print step and type only.
- [ ] Test passes; commit.
- [ ] **Owner step:** run it for `both`, output to the notes folder. Tasks 2 and 4 use its field names. A list empty that day takes names from the broker's published API documents.

### Task 2: Read table and `fetch_read`

**Files:** Modify `phase1/brokers.py`; Test `phase1/tests/test_brokers.py`

**Interfaces:** Produces `brokers.READS: dict[tuple[str, str], tuple[str, dict]]` keyed `(broker_key, topic)`; topics `funds, positions, mtf, orders, trades, mf_holdings, mf_orders, sips, ipos, ipo, ipo_applications, gtt, alerts, profile`. `fetch_read(broker_key, topic, open_browser, *, status="open", name="", timeout=..., transport=..., make_callback=None) -> Read`, with `Read(data: object, complete: bool)`; for lists `data` is all rows of all pages. `ipo` lists then reads the one whose name contains `name` (case-blind); none or several raises `BrokerError("ipo name")`.

- [ ] Tests: `test_every_read_sends_its_exact_call` (parametrized over `READS`); `test_refused_calls` for `orders` modes `place/modify/cancel/permissions`, `gtt` `place/delete`, `alerts` `create/delete`, `session`, an extra argument, `status="x"`, `ipoId="../a"`, boolean `from` (each raises `tool allow-list`, no request sent); `test_pages_are_followed_and_stop_at_max` (`complete is False` after `MAX_PAGES`); `test_401_signs_in_once_more`. See them fail.
- [ ] Implement; `_allowed` checks against `READS`, the holdings entry and the quote call.
- [ ] All broker tests pass; commit.

### Task 3: Account words and picker

**Files:** Create `phase1/broker_ask.py`, `phase1/tests/test_broker_ask.py`

**Interfaces:** Produces `has_account_word(text) -> bool`; `pick(text) -> Ask | None | str` where `Ask(topic: str, broker: str, name: str)`, `broker` in `upstox, zerodha, any`, `topic` a Task 2 topic or `change`; `None` is "no tool called", `"skipped"` is model unavailable. Never raises. `brokers_for(ask, signed_in: list[str]) -> list[str] | str` returns keys, `"say which"` or `"lacks"`. `names_broker(text) -> bool`.

- [ ] Tests: account words in English, Hinglish and Devanagari; "what's the weather" is False; a fake `llama.call` reply gives the `Ask`; unknown topic or broker gives `None`; over 300 characters or not loaded gives `"skipped"`; the request body holds the sentence and no other text from the user; `brokers_for` for the three spec cases; `alerts` without `names_broker` gives `None`. See them fail.
- [ ] Implement on the pattern of `intent.py` (one tool `read_broker(topic, broker, name)`, temperature 0, timeout 3 s, `intent.model_ready()`).
- [ ] Pass; commit.

### Task 4: Answers

**Files:** Create `phase1/broker_answers.py`, `phase1/tests/test_broker_answers.py`

**Interfaces:** Consumes `Read`. Produces `answer(broker_name, topic, read, hindi) -> Answer(total: str, rows: list[str], shown: list[str])` (`rows` at most three, spoken in `full`); raises `Unreadable`.

- [ ] For every topic, made-up data in Task 1's shapes: a test of the totals and order the spec's table states (orders: rejected and waiting first; positions: three largest by value), of the empty list ("no open positions on Zerodha"), of `complete=False` ("at least"), and of a missing or text amount raising `Unreadable`. Profile test: no email or client id in any string. See them fail.
- [ ] Implement, pure, `Decimal` for money.
- [ ] Pass; commit.

### Task 5: Reply type

**Files:** Create `phase1/broker_style.py`, `phase1/tests/test_broker_style.py`; Modify `phase1/settings.py`

**Interfaces:** Produces `settings.broker_reply()/save_broker_reply(value)` (`full|short|silent`, default `full`), `office_hours()/save_office_hours(on, start, end)` (default `False, "09:00", "18:00"`, Monday to Friday), `silent_with_others()/save_...` (False), `trigger_news()/save_...` (True). `broker_style.command(text) -> tuple | None`: `("style", x)`, `("office", True|False)`, `("others", True|False)`. `strip_one_off(text) -> (text, style | None)`. `Style` object: `note_other_voice(now)`, `choose(style, now)`, `current(now: datetime, mono: float, one_off=None, muted=False) -> str`.

- [ ] Tests: each phrase in English, Hindi, Hinglish; order of precedence muted > one-off > spoken change during office hours or others (holds until they end) > office hours or others-heard (10 minutes) > saved; midnight crossing and equal times (Review Focus); weekend is not office hours; bad saved values fall back. See them fail.
- [ ] Implement. Pass; commit.

### Task 6: Server branch

**Files:** Modify `phase1/server.py`; Test `phase1/tests/test_broker_reads_server.py` (fixtures as `test_broker_server.py`)

**Interfaces:** Consumes Tasks 2 to 5. Produces `Friday._broker_read(asks...)` on `_broker_task`, and `speakers`-based `Friday._note_voice(utterance)`.

- [ ] Tests: a picked read shows all rows and speaks per style (full, short, silent); nothing in `conversations` or the log; locked → Hello at request, and locked again during sign-in says nothing from the data; `change` with a broker named says "I can only read your broker account." and makes no call, without one falls through; `price alerts`, `sync upstox`, a reminder and a portfolio change keep today's behaviour with the picker never asked; setting `understand_wordings` off gives the fixed line; `skipped` with and without a broker named; a second request while one runs; `Unreadable` says "<broker> sent something I couldn't read."; work computer never asks the picker. Voice: a wake-loop clip scoring under `voicelock.WAKE_THRESHOLD` against `speakers.load()` notes another voice; short clips, Friday's own speech and no saved print do not. See them fail.
- [ ] Implement: the style commands beside `price_cmd`; the read branch just before `_portfolio_turn`, only when every earlier command value is empty; `_note_voice` after the wake transcription, idle and not overlapped.
- [ ] Full suite passes; commit.

### Task 7: Trigger news

**Files:** Create `phase1/broker_watch.py`, `phase1/tests/test_broker_watch.py`; Modify `phase1/server.py`

**Interfaces:** Produces `due(now: datetime, last: float, mono: float) -> bool` (weekdays 09:15 to 15:30, every 300 s); `news(gtts, alerts, told: set, today, hindi) -> list[str]`, adding to `told` the keys of triggered GTTs, their order outcomes and triggered alerts dated today.

- [ ] Tests: told once; order completed or rejected told as a second item; yesterday's not told; no token means no call and no sign-in page (`brokers.has_token`); locked says only "Zerodha has an update on your triggers" and the details follow the unlock; switch off means no call; style applies; once-a-day sign-in question is also asked when trigger news is on. See them fail.
- [ ] Implement; the step runs in `announce_loop` beside `_medicine_step`, reading through `fetch_read` with an `open_browser` that raises.
- [ ] Full suite passes; commit.

### Task 8: Settings screen

**Files:** Modify `phase1/hud/index.html`, `phase1/hud/next.html`, `phase1/server.py` (settings message and `voice_save`); Test `phase1/tests/test_broker_reads_server.py`

- [ ] Test: the settings message carries `broker_reply, office_hours, silent_with_others, trigger_news`, and `voice_save` saves each and ignores bad values. See it fail.
- [ ] Add the four controls to both pages, personal computer only, in the style of `set-understand-wordings`.
- [ ] Pass; check both pages in a sandbox copy in the browser; commit.

### Task 9: Scoring, documents, pull request

**Files:** Create `phase1/tests/e2e/score_broker.py`, `changelog.d/feat-broker-reads.md`; Modify `docs/PLAN.md`, the spec's status line

- [ ] Phrase list in English, Hindi, Hinglish with order requests and ordinary sentences; pass mark: 90% right, no order request read, no ordinary sentence taken. Run it against llama-server if Gemma is loaded; report the figure, else record it as not run. Add the phrases to the benchmark suite's list in the main folder's `phase1/data/benchmark_suite/` if present (git-ignored).
- [ ] PLAN.md: P.6 built, not yet tried live; new owner row for the live try. Privacy wording drafted and shown to the owner, published only after a yes.
- [ ] Full suite; `git fetch` and merge `origin/main`; suite again; open the PR; do not merge.
