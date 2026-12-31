# Check First Offer Implementation Plan

> **For agentic workers:** use superpowers:executing-plans or superpowers:subagent-driven-development to run this plan task by task. Steps use checkbox (`- [ ]`) syntax.

**Status:** waiting for the owner's approval. No code written.

**Goal:** An unclear mail or calendar question gets "I last checked your mail 40 minutes ago. Shall I check now?" with Yes and No, instead of going to a model that cannot see the mail.

**Architecture:** A new module `phase1/google_offer.py` decides by fixed patterns whether to offer, and words the lines; it reads and calls nothing. `server.py` asks it after every fixed command and before the intent picker, opens the existing 30-second yes/no question, and keeps the last read time per service in the `meta` table of `memory.db`.

**Tech stack:** Python, pytest, existing `websearch.Asks`, `kb_store`, `google_fakes`.

**Spec:** [check first design](2026-12-29-check-first-offer-design.md), with the corrections below.

## Where the design is stale or unclear

| # | Design says | Code today | This plan |
|---|---|---|---|
| 1 | unclear wordings go to a model that cannot see your mail | Gemma's picker (`intent.py`) now opens mail, a mail group, the calendar or one person's mail for many of them | the offer comes **before** the picker, so the matched questions ask first. **Owner to confirm** |
| 2 | "after all existing commands" | mail groups, mail follow-ups ("read the second one"), reminders, portfolio, memory all come first | unchanged: the offer is last before the picker |
| 3 | "did {who} send anything" is offered | the picker's `explain_mail` explains one person's mail | wordings that ask what a mail **says** (explain, tell me, read, "what does … say") are never offered |
| 4 | Friday's lines are in English | mail and calendar replies are now Hindi for a Hindi or Hinglish request (`hindi_replies.wants`) | offer, answers and "Okay." follow the same rule. **Owner to confirm** |
| 5 | `checked_*` set by commands, mail table, daily summary | mail is also read by mail groups, the first look and "explain the mail from X" | those count too |
| 6 | nothing about a work computer | Google is off there (`settings.is_personal()`) | no offer; handled as today |
| 7 | "names a sender or a word" | a Gmail search for Devanagari names finds little | Devanagari questions get the plain "check my mail"; no search word |
| 8 | "Another day" row | only the calendar example is given | calendar: "I can only read today's calendar for now."; a mail question naming another day gets no offer |
| 9 | `hud/index.html` only | the Yes/No card is generic in `index.html` and `next.html` | no HUD change |
| 10 | CHANGELOG note | CI owns `CHANGELOG.md` | note in `changelog.d/` |

## Global constraints

- Read only. No mail or event is changed.
- A model never decides to offer and never states a time.
- The offer turn and the answer turn are private: not stored in a conversation, not logged with their words, never sent to a model, never the "ask Claude" text. The search word is not stored.
- The question closes after 30 seconds (`websearch.ANSWER_SECONDS`); any other request closes it and is handled.
- A spoken yes is checked against the voice print like other questions (`Friday._with_print`).
- A clear command ("check my mail", "what's on my calendar") still checks at once.
- Public repo: every example is made up. Do not edit the version or `CHANGELOG.md`.

## Review focus

1. An ordinary question with a trigger word ("how do I set up email on my phone", "schedule a meeting with Sam", "is meditation on your calendar of habits"): no offer.
2. "did you reply", "did he send anything", "anything from the Ramayana?" style pronouns and non-people: pronouns give no offer; "anything from …" is offered by design.
3. `memory.db` cannot be read or written: the mail reply still works, and the offer says "I haven't checked your mail yet."
4. A read that fails (network, expired sign-in) must not update the last-checked time.
5. Another Google account is connected: old times are cleared.

---

## Task 1: the patterns and lines

**Files:** create `phase1/google_offer.py`, `phase1/tests/test_google_offer.py`.

**Produces:**
- `Offer(NamedTuple)`: `service: str` ("mail" or "calendar"), `word: str` ("" for no search), `other_day: bool`
- `match(text: str) -> Offer | None`
- `ago(checked: float | None, now: float, hindi: bool = False) -> str | None` (None when never checked)
- `question(service: str, checked: float | None, now: float, hindi: bool) -> str`
- `found_line(word: str, count: int, more: bool, hindi: bool) -> str`
- `declined(hindi: bool) -> str` ("Okay." / "ठीक है।")

- [ ] Write the tests:
  - `match` → mail with no word: "any reply in my mail?", "is there something new in my inbox today", "bank se koi mail aaya?" (word "bank"), "क्या कोई ज़रूरी मेल आया" (word "").
  - `match` → mail with a word: "anything from the bank?" → "bank"; "did Sam reply?" → "Sam"; "did Sam write"; "did Sam send anything"; "heard from Sam".
  - `match` → calendar: "am I busy", "do I have time at 4", "is there a meeting for me today", "when is my appointment".
  - `match` → `other_day=True`: "am I busy on Friday?", "do I have time tomorrow at 3".
  - `match` → None: "write an email to Sam", "draft a reply to that mail", "how do I archive mail", "what is a calendar invite", "send a mail to Sam", "schedule a meeting", "remind me about the meeting", "explain the mail from Sam", "what does Sam's mail say", "did you reply", "did he send anything", "anything from yesterday's match", "did Sam send anything yesterday", "what's the weather", and any text over 120 characters.
  - `ago`: 30 s → "just now"; 60 s → "1 minute ago"; 2400 s → "40 minutes ago"; 7200 s → "2 hours ago"; 3 days → "on Monday" style weekday; 10 days → "on 5 January" style date.
  - `question("mail", None, …)` == "I haven't checked your mail yet. Shall I check now?"; with 2400 s == "I last checked your mail 40 minutes ago. Shall I check now?"; calendar says "calendar"; `hindi=True` gives Devanagari.
  - `found_line("bank", 2, False, False)` == 'I found 2 mails in your inbox for "bank". They\'re on the screen.'; 1 → "1 mail"; 0 → 'I found no mail in your inbox for "bank".'; `more=True` → "more than 2 mails".
- [ ] Run `.venv\Scripts\python.exe -m pytest tests\test_google_offer.py -q -p no:cacheprovider`; see them fail.
- [ ] Write `google_offer.py`: `google_auth.tidy_request` first, a "never offer" pattern list, then full-match patterns. When unsure, return None.
- [ ] Run again; all pass. Commit `feat: check-first patterns and lines`.

## Task 2: remember when you were last told

**Files:** modify `phase1/server.py`; test `phase1/tests/test_google_offer_server.py`.

**Produces:**
- `mark_checked(service: str) -> None`: `kb_store.meta_set("checked_" + service, str(time.time()))`; swallows store errors and logs the type only.
- `last_checked(service: str) -> float | None`
- `forget_checked() -> None`

**Where it is called** (only after a successful read): `_mail_open`; the calendar and daily branches of `_google_reply`; `_daily_after_greeting`; the `google_summary` job; `_explain_start` after `mail_explain.find`; `_first_look_run`. Group reads go through `_google_reply`, marked in its group branch. `calendar_sync_loop` and `mail_loop` never mark. `forget_checked` runs in `google_connect`'s `done` when `ok`.

- [ ] Write the tests: "check my mail" marks mail only; "what's on my calendar" marks calendar only; "daily summary" marks both; a mail command with Google failing marks nothing; `mail_habits.sync` marks nothing; a `meta_set` that raises still gives the mail reply; a successful connect clears both.
- [ ] See them fail, implement, see them pass. Commit `feat: keep when mail and calendar were last checked`.

## Task 3: ask, and act on the answer

**Files:** modify `phase1/server.py`; test `phase1/tests/test_google_offer_server.py`.

**Consumes:** Task 1 and Task 2.

**Produces:** ask kind `check_google` with payload `{"kind": "check_google", "service", "word", "hindi", "text": "", "query": "", "context": "", "pending": None}`.

**Placement:** in `handle`, where `reply is None and not yes_only`, before `intent.pick`. Only when `settings.is_personal()`. The turn sets `private`, `store_engine = "instant"`, `tier = 1`, restores `last_question`, and drops a paused reply as other requests do.

**Cases:** `other_day` → the "only read today's calendar" line, no question. `google_auth.status()` not "connected" → the existing expired or not-connected line, no question. Otherwise `question(...)` and `asks.open`.

**Yes** (in `_answer_ask`): mail with a word → `_mail_open("search", word)`, send the view, `found_line`; mail without → `_google_turn(("mail", "today"))`; calendar → `_google_turn(("calendar", "today"))`. A failure gives `_google_failure`. **No** → `declined`. The answer turn is private (add `check_google` beside `mail_group` in `handle`), and keeps the mail focus for mail.

- [ ] Write the tests, with `no_model` and `intent.pick` refused: the offer for "anything from the bank?" opens one question and says the never-checked line; yes searches for `in:inbox "bank"` and shows the table; "no" says "Okay."; a new request closes it and runs; expiry closes it; not connected and expired give their line and no question; "am I busy on Friday?" gives the other-day line; work profile gives no offer; a Hinglish question gets Hindi lines and "haan" answers it; the conversation store, request log and turn log hold neither the question nor the word; "check my mail" still checks at once; a memory, reminder and group request are unchanged.
- [ ] See them fail, implement, see them pass. Commit `feat: offer to check mail or calendar`.

## Task 4: notes, full suite, pull request

**Files:** `docs/design/2026-12-29-check-first-offer-design.md` (status line and the corrections above), `docs/PLAN.md` (row 1.3 and the design index), `README.md`, `changelog.d/feat-check-first-offer.md`.

- [ ] Update the documents. The synaptree hook may refuse the `changelog.d/` note: ask the owner first, do not work around it.
- [ ] From `phase1\`, with the main folder's `.venv`: `python -m pytest tests -q -p no:cacheprovider`. All pass. An existing test that expected a matched question to reach a model is changed only after checking it is meant to be offered now.
- [ ] Merge the latest `origin/main`, run the suite again, push, open the pull request. Do not merge. Do not restart Friday.
