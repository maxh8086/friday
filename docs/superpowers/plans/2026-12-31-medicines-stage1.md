# Medicines (wellbeing stage 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Friday keeps medicines per person, asks whether each dose was taken, and keeps records, by voice and typing.

**Architecture:** A new `medicines.py` does parsing, encrypted storage and the follow-up schedule with fixed rules; the
time is always an argument. `server.py` asks it before `reminders.handle`, and `announce_loop` asks it what to say.
No model is called for anything about medicines.

**Tech Stack:** Python standard library, Windows DPAPI (`google_auth.protect`), `GetLastInputInfo` through `ctypes`.

**Spec:** `docs/design/2026-12-30-wellbeing-design.md`, stage 1 only. Approved by the owner 31 December 2026.

## Global Constraints

- Friday reminds and records. She never advises on a dose, a missed dose or a medicine.
- Medicine data stays on this PC: `phase1/data/medicines.bin`, DPAPI for this Windows user. It never goes to Claude,
  ChatGPT, web search, Google Calendar, Drive backup, the request log, the daily note, the conversation store or the
  turn log. Turns are shown on screen only.
- Asks at T, T+1h, T+2h; missed at T+3h. Asked only while someone is at the computer.
- The spoken and shown question is `"<name>, dawai le li?"` (owner: `"Dawai le li?"`). It never names the medicine,
  so a guest never hears it.
- An elder sees their own records when they ask by name, never anyone else's.
- Do not edit `CHANGELOG.md` or the version. Do not restart Friday or switch the main folder's branch.

## Choices the design left open (the owner may change them)

1. **Everyone's records** ("medicine records" for all people) need Windows Hello, the same gate as private items.
   One person's records, by name, need no Hello. "My records" means the owner's. Friday cannot tell voices apart.
2. **A plain reminder that names a medicine** ("remind me to take BP medicine at 9") stays an ordinary one-off
   reminder but is no longer copied to Google Calendar.
3. **Someone is here** means keyboard or mouse input, or a request to Friday, in the last 5 minutes.
4. **Friday was off** for the whole 3 hours: the dose is recorded as missed with "I couldn't ask".
5. **Records are kept 90 days**, like the request log.

## What you can say (fixed forms, English, Hinglish, Hindi)

| Request | Forms |
| --- | --- |
| Add (read back, stored on yes) | "add medicine BP ki goli for Papa at 9 am", "Papa ki dawai, BP ki goli, subah 9 baje", "पापा की दवाई, बीपी की गोली, सुबह 9 बजे", "my medicine vitamin D at 9 pm and 9 am", "meri dawai, ..." |
| Stop (on yes) | "stop medicine BP ki goli for Papa", "Papa ki BP ki goli band karo" |
| List | "list medicines", "what medicines does Papa take", "Papa ki dawaiyan" |
| Taken | "le li", "haan le li", "le liya", "taken", "I took it", "ले ली"; "haan"/"yes"/"हाँ" within 2 minutes of the question; each with an optional name ("Papa ne dawai le li") |
| Later | "baad mein", "later", "abhi nahi", "nahi", "बाद में" |
| Skip | "skip", "skip it", "aaj skip", "स्किप" |
| Records | "Papa ki dawai ka record", "did Papa take the medicine", "meri dawai ka record", "did I take my medicine", "medicine records" |

A sentence about medicines that matches no form, and any question about dose, a missed dose or whether to take a
medicine, gets one fixed line and reaches no model:
`I only remind and record medicines. For anything about the medicine or dose, ask your doctor or pharmacist.`
followed by the forms. A general question that names no household medicine or person and asks about no dose
("what is paracetamol made of") stays ordinary chat.

## Review Focus

1. Friday hears her own "dawai le li?" and records it as taken: a voice answer that arrives while she is speaking
   records nothing (Task 4).
2. "haan" meant for another open question (web search, reminder): the open question wins (Task 4).
3. "Ask Claude" or a failed-model offer after a medicine sentence: `_stays_here` is True (Task 4).
4. PC asleep from 8 am to 2 pm: one missed record per dose, one message to the owner, no burst of questions (Task 2).
5. A damaged or unreadable `medicines.bin` is never overwritten; Friday says she couldn't read it (Task 1).

---

### Task 1: Store and commands

**Files:** Create `phase1/medicines.py`, `phase1/tests/test_medicines.py`.

**Interfaces (produces):**
- `PATH = HERE / "data" / "medicines.bin"`; `class StoreError(Exception)`; `load() -> dict`; `save(data) -> None`
- `is_request(text: str) -> bool`
- `handle(text: str, now: float, spoken_over: bool = False) -> Reply | None`
- `@dataclass(frozen=True) class Reply: text: str; confirm: Change | None = None; needs_unlock: bool = False`
- `@dataclass(frozen=True) class Change: kind: str; person: str; medicine: str; times: tuple[str, ...]  # kind "add" | "stop"`
- `confirm(change: Change, now: float) -> str`; `records(person: str | None, now: float) -> str`
- `OWNER = ""` as the owner's person key; a name is matched without case.

- [ ] Write tests, one per row of the forms table in all three languages, plus: nothing stored before `confirm`; the
  add reply says `I can only remind while this computer is on. If it matters, set a phone alarm too.`; the first
  medicine for an elder also says `<name>, your medicine records are kept here, and you can ask for your own.`
  (once per person); `records("Papa", now)` holds no other person's medicine; `handle("medicine records", now)` has
  `needs_unlock` True; advice questions ("can Papa take two BP tablets", "dawai bhool gaye to kya karein") return the
  fixed line; "what is paracetamol made of" and "remind me to call Papa at 9" return None; the file on disk does not
  contain "Papa" or the medicine name; a damaged file raises `StoreError` and is unchanged; records older than 90
  days are dropped on save.
- [ ] Run `python -m pytest tests/test_medicines.py -q`: fails, no module.
- [ ] Write `medicines.py`. Times reuse the number words in `reminders.py`; "subah"/"सुबह" is am, "dopahar",
  "shaam", "raat" are pm; a time with no am, pm or day part is refused with the forms.
- [ ] Tests pass. Commit `feat: medicines store and commands`.

### Task 2: Follow-up schedule and presence

**Files:** Modify `phase1/medicines.py`, `phase1/tests/test_medicines.py`; create `phase1/presence.py`,
`phase1/tests/test_presence.py`.

**Interfaces (produces):**
- `medicines.tick(now: float) -> None` — creates today's doses, marks those past T+3h missed
- `medicines.next_ask(now: float) -> Ask | None`; `Ask(person: str, text: str, dose_ids: tuple[str, ...])`
- `medicines.asked(dose_ids, now) -> None`
- `medicines.owner_news(now) -> list[str]` and `medicines.news_told(dose_ids) -> None`
- `presence.idle_seconds() -> float`; `presence.PRESENT_SECONDS = 300`

- [ ] Tests with fixed times: asks at 9:00, 10:00, 11:00 and not between; missed at 12:00; "le li" stops further
  asks and records the time; "baad mein" waits for the next slot; skip records skipped; an ask nobody was there for
  is still offered on return before 12:00; two doses of one person at one time make one question and one answer marks
  both; two people due together are asked one at a time, 2 minutes apart; no dose is made for a time before the
  medicine was added; the gap case in Review Focus 4; missed news is `Papa did not confirm the 9:00 am medicine.`,
  with "I couldn't ask." added when it was never asked, and no medicine name.
- [ ] Fail, implement, pass. Commit `feat: medicine follow-up and missed doses`.

### Task 3: Plain reminders that name a medicine stay off the calendar

**Files:** Modify `phase1/calendar_sync.py` (the list of reminders it copies), `phase1/medicines.py`
(`names_medicine(text: str) -> bool`); test in `phase1/tests/test_calendar_sync.py`.

- [ ] Test: a reminder "take BP medicine" (also "dawai", "दवा", "goli", "tablet", a stored medicine name) makes no
  calendar event; "call the bank" still does. Fail, implement, pass. Commit.

### Task 4: Server and terminal

**Files:** Modify `phase1/server.py` (`handle`, `_answer_ask`, `_stays_here`, `announce_loop`, new
`_ask_medicine`), `phase1/talk.py`; create `phase1/tests/test_medicines_server.py`.

**Interfaces:** consumes Tasks 1 and 2. `handle` calls `medicines.handle` after an open yes/no question is taken and
before `reminders.handle`; `spoken_over=True` for a voice turn that arrived while Friday was speaking. A turn it
takes is `private=True` and stored nowhere, like a Google request. A `Change` opens an ask of kind `"medicine"`
with the Yes and No buttons.

- [ ] Tests (using `test_listening.env` and `test_google_server.ask`): add then yes stores, no does not; the turn
  appears in no log, daily note, conversation or turn log; `intent.pick`, `_ask_local` and every cloud engine are
  never called for any form; `_stays_here` is True for them; everyone's records call `private_items.GATE.unlock`;
  the announce loop asks only when idle, present and not paused, then opens the follow-up window so "haan" needs no
  wake name; muted shows the line without speaking; a `StoreError` says `I couldn't read the medicines file.` once
  and the loop carries on; `talk.py` answers `Medicines work in the HUD.`
- [ ] Fail, implement, pass. Commit `feat: medicines in the HUD`.

### Task 5: Documents and full run

**Files:** Modify `README.md`, `docs/design/2026-12-30-wellbeing-design.md`, `docs/PLAN.md` (item 6.4); create
`changelog.d/feat-medicines.md`.

- [ ] README: the forms and what is stored. Design: status (stage 1 approved and built, stages 2 to 4 not approved),
  the open question answered, the five choices above as settled.
- [ ] Run `python -m pytest tests -q -p no:cacheprovider` in `phase1`: all pass (3850 before this work).
- [ ] Commit, push `feat/medicines`, open a PR. Do not merge.

## Not in stage 1

Weekly summary, screen time, habits, a HUD panel, days of the week or "every other day", guest or voice
recognition, any message to anyone but the owner.
