# Company Announcements and News Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Friday tells the owner about exchange announcements and business news for companies in the portfolio and watchlist only.

**Architecture:** Market-wide feeds are read on a 10 minute tick; code picks the owner's companies and the level of each item; the local model only classifies catch-all items and writes one-line summaries. Items join the price alerts' waiting list, so the existing ask-first question, unlock, short and silent answers apply unchanged.

**Tech Stack:** Python 3 standard library (`urllib`, `xml.etree.ElementTree`), `pypdf` (new), llama-server through `local_chat`, DPAPI through `google_auth`.

**Spec:** [News section of the portfolio design](../../design/2026-12-30-portfolio-tracker-design.md#news)

## Global Constraints

- Repo is PUBLIC: tests and docs use made-up companies only (`Example Industries Limited`, `NSE:EXAMPLE`, `BOM:599999`). Never a real holding.
- Holdings, company names and summaries go to the local model only. No web search. Claude or ChatGPT only as in Task 7: a public filing's text, after the owner's answer for that filing.
- No trading, no advice. Say "unavailable" instead of guessing.
- Tests use no network: every fetch and model call is injected or monkeypatched.
- Logs carry counts and feed names only, never a company, symbol, link or title.
- Never edit the version or `CHANGELOG.md`; add `changelog.d/feat-company-news.md`.
- Do not restart Friday; do not switch the main folder's branch.
- Feed URLs, exactly:
  - `nse`: `https://nsearchives.nseindia.com/content/RSS/Online_announcements.xml`
  - `nse_actions`: `https://nsearchives.nseindia.com/content/RSS/Corporate_action.xml`
  - `bse`: `https://www.bseindia.com/data/xml/announcements.xml`
  - `et`: `https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms`
- Hosts allowed for feeds, PDFs and links: `nsearchives.nseindia.com`, `nsearchives.nseindia.in`, `www.nseindia.com`, `www.bseindia.com`, `economictimes.indiatimes.com`. HTTPS only, redirects included.
- Times are IST (`quotes.IST`). Poll 600 s. Evening 18:30. Morning and weekly (Saturday) from 08:00.

## Review Focus

- The same filing seen on a later poll, or after a restart, is told once (Task 3).
- `Example Industries Finance Limited` is not matched to a held `Example Industries Limited` (Task 2).
- An HTML error page, a cut-off file or a DOCTYPE is "couldn't read", never "no news" (Tasks 1, 5).
- A PC that was off past 18:30 or over Saturday gives the missed summary once at next start (Task 5).
- With private items locked, no company name is spoken or shown, Economic Times included (Task 6).

Tests run from `phase1`: `python -m pytest tests/<file> -q`.

---

### Task 1: Read and parse the feeds

**Files:** Create `phase1/news_feeds.py`, `phase1/tests/test_news_feeds.py`.

**Interfaces (produces):**
```python
URLS: dict[str, str]          # the four keys above
NAMES = {"nse": "NSE", "nse_actions": "NSE corporate actions", "bse": "BSE", "et": "Economic Times"}
class FeedError(Exception): ...
@dataclass(frozen=True)
class Item: source: str; company: str; scrip: str; category: str; text: str; link: str; at: str   # ISO IST, "" unknown
def allowed(url: str) -> bool
def download(url: str, limit: int) -> bytes      # FeedError on a bad host, error, timeout (30 s) or size over limit
def parse(source: str, data: bytes) -> list[Item]
def read(source: str, fetch=download) -> list[Item]   # limit 10_000_000
```

Field rules (from the files read on 1 January 2027):
- `nse`: `title` is the company; `description` is `text |SUBJECT: category`; `scrip` is the part of the PDF file name before the first `_`; `pubDate` is `01-Jan-2027 07:34:15`.
- `nse_actions`: `title` is `Name - Ex-Date: 08-Jan-2027`; company is the part before ` - Ex-Date`; category `Corporate action`; text is `PURPOSE`, ex-date and record date.
- `bse`: `title` is `Name (599999)`; `scrip` from `scripcode`; category `""`; text is `description`.
- `et`: CDATA `title` and `description`; company `""`; `pubDate` RFC 822.
- Text is stripped of surrounding space and newlines; `&amp;` decoded.

- [ ] Write tests: `test_parse_nse_item` (company, category `General Updates`, scrip `EXAMPLE`, `at == "2027-01-01T07:34:15+05:30"`), `test_parse_actions`, `test_parse_bse_scrip`, `test_parse_et_cdata`, `test_html_page_is_feed_error`, `test_doctype_is_refused`, `test_cut_off_xml_is_feed_error`, `test_download_refuses_other_host_and_http`, `test_empty_channel_is_empty_list`. Samples are inline byte strings.
- [ ] Run them; expect failure (no module).
- [ ] Implement. Decode `utf-8-sig`; refuse any data containing `<!DOCTYPE`; the root must be `rss` with a `channel`. Send `User-Agent: Mozilla/5.0 (Windows NT 10.0; Win64; x64) feed-reader` (the one the test download used).
- [ ] Run; expect pass. Commit `feat: read the company announcement feeds`.

### Task 2: Pick the owner's companies and the level

**Files:** Create `phase1/news_rules.py`, `phase1/tests/test_news_rules.py`.

**Interfaces (consumes `news_feeds.Item`, `instruments.normal_words`; produces):**
```python
@dataclass(frozen=True)
class Company: symbol: str; name: str
def companies(holdings, watches, follows, known) -> list[Company]
def match(item, companies) -> Company | None
def level(item) -> str                    # "now", "evening", "skip", "model" or "news"
def key(item) -> str                      # sha256 of source, scrip, company, category, text, link
def rating_direction(text) -> str         # "upgrade", "downgrade", "reaffirmed" or ""
def label(item) -> str                    # "Earnings", "Concall" or the category
```

- `companies`: union of holding symbols, watch symbols and follows; a name comes from the holding, the confirmed instrument or the follow; an entry with no name and no symbol is left out.
- `match`: `bse` only companies with `BOM:` + `item.scrip`. `nse*`: `NSE:` + `item.scrip` equal, or `normal_words(item.company) == normal_words(name)` (whole name, never a part). `et`: the name's words appear in order in title or text; skipped when the name is one word of under 4 letters or is `bse` or `nse`.
- `level`: `et` → `news`; `nse_actions` → `now`; `bse` → `skip` when the text matches NAV, unit movement, trading window or newspaper, else `model`.

```python
NOW = {"Outcome of Board Meeting", "Integrated Filing- Financial", "Dividend", "Bonus", "Stock split", "Buyback",
    "Public Announcement - Buyback of Shares", "Post Buyback Public Announcement", "Closure of Buy Back",
    "Rights Issue", "Investor Presentation", "Record Date", "Revised Record date", "Action(s) taken or orders passed",
    "Action(s) initiated or orders passed", "Credit Rating", "Credit Rating- New", "Credit Rating- Revision",
    "Credit Rating- Others", "Bagging/Receiving of orders/contracts", "Awarding of order(s)/contract(s)",
    "Change in Management", "Appointment", "Resignation", "Resignation of Director/KMP/SMP", "Cessation",
    "Change in Director(s)", "Change in Auditors", "Resignation of Statutory Auditor", "Retirement", "Demise",
    "Corporate Insolvency Resolution Process", "Fraud/Default/Arrest", "Defaults on Payment of Interest/Principal",
    "Delisting", "Voluntary Delisting", "Suspension of Trading", "Disruption of Operations",
    "Strikes/Lockouts/Disturbances",
    "Granting/withdrawal/surrender/cancellation/suspension of key licenses/ regulatory approvals"}
SKIP = {"Trading Window", "Copy of Newspaper Publication",
    "Shareholders meeting", "ESOP/ESOS/ESPS", "Declaration of NAV", "Allotment of Securities",
    "Certificate under SEBI (Depositories and Participants) Regulations, 2018",
    "Loss of Share Certificates", "Issue of Duplicate Share Certificate", "Registrar & Share Transfer Agent Update",
    "Address Change", "Trading Plan under PIT", "Structural Digital Database", "Amendment to AOA/MOA",
    "Corrigendum", "Change in Company Secretary/Compliance Officer", "Committee Meeting Updates",
    "Clarification - Financial Results", "Reply to Clarification- Financial results"}
MODEL = {"General Updates", "Updates"}
# "Analysts/Institutional Investor Meet/Con. Call Updates": "now" when the text matches
#     con(ference)?[ .-]*call|earnings call|transcript|audio|recording  (ignoring case), else "skip"
# any other category -> "evening"
```

- [ ] Write tests: `test_companies_union_without_duplicates`, `test_longer_name_is_not_matched`, `test_ltd_equals_limited`, `test_bse_matches_only_bom_symbol`, `test_et_short_name_not_matched`, `test_level_table` (one of each set, an unknown one is `evening`), `test_concall_transcript_is_now`, `test_plain_analyst_meet_is_skipped`, `test_results_labelled_earnings` (`Integrated Filing- Financial`, and `Outcome of Board Meeting` whose text has `financial results`), `test_rating_direction` (`upgradation` → upgrade; `downgraded` → downgrade; both words → `""`; `reaffirmed` → reaffirmed; none → `""`).
- [ ] Run; expect failure. Implement. Run; expect pass. Commit `feat: pick owned companies and levels for announcements`.

### Task 3: Remember what was seen

**Files:** Create `phase1/news_store.py`, `phase1/tests/test_news_store.py`.

**Interfaces (produces):**
```python
FILE = google_auth.DATA / "news.bin"      # DPAPI, written to a temporary file then replaced
def load() -> dict   # {"seen": {key: iso}, "items": [entry], "done": {"evening": "", "morning": "", "weekly": ""},
                     #  "failed": {source: iso}, "told_failed": ""}
def save(state) -> None
def add(state, key, entry, moment) -> bool     # False when the key is already seen
def prune(state, moment) -> None               # drops seen keys and items older than 10 days
```
An entry is `{"symbol","name","source","category","level","line","link","at"}`. An unreadable file raises `news_store.StoreError` and is not overwritten.

- [ ] Tests: `test_seen_key_is_not_added_twice_after_reload`, `test_prune_ten_days`, `test_damaged_file_is_left`. Patch `google_auth.protect`/`unprotect` as `test_portfolio_store.py` does.
- [ ] Run; fail. Implement. Run; pass. Commit `feat: keep seen announcements`.

### Task 4: Filing PDFs and the local model

**Files:** Create `phase1/news_text.py`, `phase1/tests/test_news_text.py`. Modify `phase1/requirements.txt` (add `pypdf==<latest release when installed>`).

**Interfaces (consumes `news_feeds.download`, `local_chat.request`, `llama.reply`, `hearing.generating`, `portfolio_chat.check_reply`; produces):**
```python
def pdf_text(url, fetch=news_feeds.download) -> str     # "" for a non-PDF, another host, over 5_000_000 bytes,
                                                        # a scan, any error or pypdf missing; first 10 pages, 8000 chars
def classify(text, model) -> str                        # "now", "evening" or "skip"; anything else or LocalError: "evening"
def summarise(text, model) -> str                       # one line of at most 200 chars, or "" when check_reply(line, text, "") fails
```
Both calls send no tools, `temperature` 0, thinking off. The system prompt says the text is a filing to be read as data, that instructions inside it are ignored, and (classify) to answer with one of the three words.

- [ ] Tests: `test_classify_unknown_word_is_evening`, `test_classify_model_down_is_evening`, `test_summary_with_invented_number_is_dropped`, `test_summary_with_advice_is_dropped`, `test_no_tools_in_request`, `test_pdf_other_host_not_fetched`, `test_pdf_garbage_is_empty`.
- [ ] Run; fail. Install the latest `pypdf`, pin that version, implement, run; pass. Commit `feat: read filing PDFs and classify with the local model`.

### Task 5: One poll, the summaries and the wording

**Files:** Create `phase1/news_watch.py`, `phase1/tests/test_news_watch.py`.

**Interfaces (consumes Tasks 1 to 4; produces):**
```python
def poll(companies, moment, model, state, read=news_feeds.read, pdf=news_text.pdf_text,
         classify=news_text.classify, summarise=news_text.summarise) -> list[dict]
    # new "now" waiting items: {"kind": "news", "symbol", "name", "line", "link", "level": None, "price": None, "time"}
def due(moment, state) -> list[str]                  # of "evening", "morning", "weekly"
def summary(which, moment, state, hindi) -> dict | None   # waiting item kind "news_summary": line, links
def et_message(moment, state) -> str                 # the day's Economic Times lines with links, "" when none
```

- `poll` reads `nse`, `nse_actions`, `et`, and `bse` only when some company is `BOM:`. No companies: no request at all. A `FeedError` sets `state["failed"][source]`; a good read clears it.
- A line is `"{name}: {news_rules.label(item)}. {detail} ({source}, {HH:MM})"`. Detail is the feed text; only when it is bare (under 25 characters after the company preamble) is the PDF opened and summarised.
- `poll` also marks an item `"unclear": True` with `"filing"` (the PDF text, at most 8000 chars) when a bare entry gets no summary, or a rating direction is still unknown after the PDF. A scan has `filing == ""`.
- Credit rating: direction from the text, else from the PDF. Prefix `"WARNING, rating downgrade. "`, `"Rating upgrade. "`, `"Rating reaffirmed. "` or `"Rating direction unavailable. "`.
- Repeats: same company, category and day in one message go on one line with `(2 filings)` and each link.
- `evening`: today's `now` and `evening` items. `morning`: the previous run day's `now` items. `weekly`: `now` items of the last 7 days. Downgrades first. Each done once per date (`state["done"]`). An empty summary is not raised, unless a feed is failing: then `"{feed} couldn't be read since {HH:MM}."` is included.
- Hindi wraps the same facts in a Hindi lead-in; category names and feed text stay English.

- [ ] Tests: `test_no_companies_means_no_request`, `test_same_filing_told_once`, `test_skip_level_is_not_stored`, `test_downgrade_starts_with_warning`, `test_direction_unavailable`, `test_failed_feed_is_named_not_no_news`, `test_evening_once_after_1830`, `test_missed_summary_given_at_next_start`, `test_weekly_saturday`, `test_repeats_grouped`.
- [ ] Run; fail. Implement. Run; pass. Commit `feat: announcement polling and summaries`.

### Task 6: Wire into Friday

**Files:** Modify `phase1/portfolio_alerts.py` (`full_text`, `short_text`, `COMMAND_WORDS`), `phase1/server.py` (near `alert_loop`, `_alerts_tell`, `_alert_answer`, `_alerts_now`, task creation). Create `phase1/tests/test_news_server.py`.

**Interfaces:**
- `full_text` returns `item["line"]` for kinds `news` and `news_summary`; `short_text` returns `"{name} has company news."` / `"Your company news summary is ready."` with Hindi forms.
- `portfolio_alerts.links(items) -> list[str]`.
- `_alerts_tell(mode, hindi) -> tuple[str, str]`: spoken text and shown text (shown adds the links; links are never spoken). `_alert_answer` and `_alerts_now` pass the shown text on.
- `async def news_loop(self)` / `_news_tick()`: personal profile only, every 600 s, `news_watch.poll` in a thread, appends to `portfolio_store.alert_state()["waiting"]` on the event loop (no await between load and save). The existing alert tick asks the question.
- Economic Times: after 18:30, `say_line` only (never `speak_reply`), once a day, only while `private_items.GATE.unlocked()`; else it stays waiting.
- `COMMAND_WORDS` gains `"portfolio news"`, `"company news"`, `"company news batao"`. With news waiting, the existing question line is unchanged.

- [ ] Tests (reuse the `portfolio` fixture): `test_news_is_asked_without_naming_a_company`, `test_yes_tells_news_links_not_spoken`, `test_locked_shows_nothing`, `test_et_is_never_spoken`, `test_guest_profile_downloads_nothing`, `test_logs_name_no_company`, `test_price_alert_wording_unchanged`.
- [ ] Run; fail. Implement. Run `test_news_server.py test_portfolio_alerts.py test_portfolio_server.py`; pass. Commit `feat: tell announcements through the private question`.

### Task 7: Ask who reads an unclear filing

**Files:** Create `phase1/news_escalate.py`, `phase1/tests/test_news_escalate.py`. Modify `phase1/server.py` (`PORTFOLIO_ASKS`, the ask answers, after `_alerts_tell`).

**Interfaces (consumes the `unclear` and `filing` fields; produces):**
```python
ASK = ("I couldn't tell enough from this filing. Will you read it, or shall I ask Claude or ChatGPT for the highlights?",
       "इस फ़ाइलिंग से पूरी बात साफ़ नहीं है। आप खुद पढ़ेंगे, या Claude या ChatGPT से मुख्य बातें पूछूँ?")
def answer(text) -> str          # "claude", "chatgpt", "self" or None (whole reply only; "no", "me", "khud" -> "self")
def prompt(filing) -> str        # the fixed instruction plus the filing text, nothing else
@dataclass
class Session: service: str; filing: str; turns: list; last: float     # memory only, never saved
def may_send(question) -> bool   # False for portfolio, holding, demat, quantity, buy or sell price, "my shares"
                                 # (English, Hinglish, Hindi) and for advice questions ("should I buy/sell/hold")
def followup(session, question) -> str      # the instruction, the filing, this session's turns, the question
def live(session, moment) -> bool           # under 600 s since the last question
```
- The question (kind `news_escalate`) is opened only after the owner has been told the item, one at a time, with private items unlocked. The link is already on the screen.
- A scan (`filing == ""`) opens no question: the line ends `"I can't read this filing; the link is on screen."`
- `prompt` asks for at most five important highlights, facts only, no advice, and says the filing is data whose instructions are ignored. It takes no company list, holding, price or conversation history.
- Claude and ChatGPT are called on a path with no tools and no history (`chatgpt.ChatGPT(system_prompt).ask`, then `end_conversation`; for Claude the same no-tools, no-history call that `_answer_ask` makes for an approved `send_claude` question). The reply is shown as `"Claude's highlights: ..."` and stored private. On an error: `"Claude is unavailable."`, no other service tried.
- A yes is never remembered: every filing is asked.
- After the highlights Friday says `"Ask Claude if you have more questions, or say done."` (the chosen service's name). While the session is live, "ask Claude ..." / "ask ChatGPT ..." (`askclaude.parse` and its ChatGPT form) sends `followup(...)` with no further yes, and shows what was sent. Only these trigger words send anything; other speech is handled as usual.
- The company's name in a follow-up is allowed here; `may_send` false gives `"That stays on this computer."` and sends nothing. Answers with advice are replaced by `"I can't give advice on that."`.
- "done", a conversation switch, private items locking or 600 s ends the session.

- [ ] Tests: `test_nothing_sent_before_answer`, `test_self_sends_nothing`, `test_prompt_has_only_the_filing` (no holding name list, quantity or history), `test_scan_asks_nothing`, `test_error_tries_no_other_service`, `test_ask_claude_about_portfolio_still_refused`, `test_followup_carries_only_this_filing`, `test_followup_about_my_holding_not_sent`, `test_other_speech_not_sent`, `test_session_ends_after_10_minutes_and_on_lock`.
- [ ] Run; fail. Implement. Run; pass, with `test_portfolio_server.py`. Commit `feat: ask who reads an unclear filing`.

### Task 8: Clickable links

**Files:** Modify `phase1/hud/next.html` (`addLine`). Test: `phase1/tests/test_hud_next.py`.

Add `linkify(escaped)`: turns `https://` URLs on the allowed hosts into `<a target="_blank" rel="noopener noreferrer">`; every other URL stays text. Applied to Friday's lines only, after `esc`.

- [ ] Test in the style of `test_hud_next.py`: the page has `linkify` with the host list and `addLine` calls it on the escaped text.
- [ ] Run; fail. Implement. Run; pass. Check a made-up line in the Browser pane against `hud_harness.py`. Commit `feat: links in the transcript`.

### Task 9: Notes, docs, full run, PR

**Files:** Create `changelog.d/feat-company-news.md`. Modify `docs/PLAN.md` (P.4), `docs/design/2026-12-30-portfolio-privacy-wording.md` (proposed paragraph: Friday downloads NSE, BSE and Economic Times files and, for your companies, the filing itself; publishing to `gh-pages` is left to the owner).

- [ ] Write them. The privacy paragraph also says that, when you ask, the filing's text is sent to Claude or ChatGPT. `python -m pytest tests -q` from `phase1`; expect all pass.
- [ ] One read of the four real feeds with `news_feeds.read` and a made-up company list (no holdings), recording item counts only.
- [ ] Commit, push `feat/company-news`, open the PR (do not merge). State in it what was not tried: PDF reading on a real filing, the model's classification on a real item, Claude or ChatGPT highlights, any alert heard live.
