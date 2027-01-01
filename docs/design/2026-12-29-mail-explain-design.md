# Explain one person's mail, with the local model

**Status:** reviewed by six reviewers on 29 December 2026, findings folded in. **Stage 1 is built** (v0.2.55). **Stage 1b is built** (v0.2.53; added after the review, so not reviewed). **Stage 2 is built** (v0.2.57): the lock is noticed by checking every 2 seconds, and chat turns never pop the Hello prompt. Stage 3
and 4 are not approved for building.
All names and mails are made up.

**Words used here:** *local model* = Gemma, running on this PC. *Engines* = Claude and ChatGPT. *Picker* = the step
where the local model chooses an action when no fixed phrase matches
([local model actions](archive/2026-12-29-local-model-actions-design.md)). *Ontology* = the fixed list of kinds of things and
links in Friday's memory (`kb_ontology.py`). *Hello* = Windows Hello.

## Why

"ये मीरा कुलकर्णी का ईमेल क्या है, एक्सप्लेन करो" gets "I can't". Friday cannot find one sender's mail by voice, and
no model may read a mail's text.

## Decisions by the owner

| # | Decision |
|---|---|
| 1 | The local model may read the one mail asked about, to summarise or explain it in the language asked for. |
| 2 | The mail's content and the model's answer are never saved. |
| 3 | The action decided for a mail is saved in the conversation history. |
| 4 | Three levels: **confidential** is never saved, **private** is kept behind a check, **public** is as today. |
| 5 | Short facts from a mail that was read are saved without asking, as private, by the ontology. |
| 6 | The check is Windows Hello. |
| 7 | This replaces "never the body" for the one mail asked about, and the public privacy page is changed before stage 1 ships. |
| 8 | Saving a mail's subject is fine; its content is not. This holds for confidential mail too. |
| 9 | The four levels below, and what falls under each, are accepted. They apply to what you say and type, not only to mail. |
| 10 | Mail can be worked through a group at a time, chosen by voice, such as bank mails or social mails first. |

Decision 1 replaces the memory design's D1 ("never the body") for this case only. The public privacy page says "Friday
does not request the text or attachments of a mail", so it **must be changed before stage 1 ships**.

**CDSL transaction mail** (31 December 2026) is outside this design: it is read by program code only, never by a model,
and only after its own permission. See the [portfolio stage 3 plan](2026-12-31-portfolio-tracker-stage3-plan.md).

Everything below that is not in this table is a proposal.

## Stages

| Stage | What | Needs |
|---|---|---|
| 1 | Explain one mail. Nothing about it is saved. | the picker (built) |
| 1b | One group of mail at a time, by voice, with actions | the sorting rules; does not need stage 1 |
| 2 | Private items: a mark on them, never sent to engines, the Hello check, action lines in history | stage 1 |
| 3 | Encrypting private items, **only if chosen** (see Open) | stage 2 |
| 4 | Saving facts from a mail that was read | stage 2, and stage 3 if chosen |

## Privacy rules

| Level | What falls under it | What Friday does |
|---|---|---|
| **Secret** | passwords, one-time codes, reset links, access keys | shows it on screen; no model reads it; never saved |
| **Confidential** | bank, card, loan, insurance, investment, salary and tax matters; bills and invoices; health, including mental health; identity documents (Aadhaar, PAN, passport, licence, date of birth); fingerprint, face, voice and genetic data; religion, caste, politics, sexual orientation, union membership; police and court matters; job offers, appraisals, complaints, exits; anything about children | the local model may explain it; no content is saved or learned |
| **Private** | contacts and family, home address, travel, calendar, meetings, work projects and colleagues, habits | saved; shown only after the check (stage 2) |
| **Public** | general questions, how-to, news, newsletters, promotions | as today |

Sorting: fixed rules on the sender and words first; the local model, seeing sender and subject only, for what the rules
cannot place. Anything unsure is confidential. It will miss some. A mail's model-made text is confidential at every
level. What you type to Claude or ChatGPT has already reached them, whatever its level.

- The mail text is held in memory for the one answer. In stage 4 it is also given to one more local call that lists
  facts. Then it is dropped.
- Engines never see the mail or the answer about it, and no later turn holds them: not the conversation history, the
  daily note, the recent-turns list, "ask Claude", or the turn log.
- **Already kept today, unchanged, and on the privacy page:** mail habit counting stores senders and subjects (subjects
  for 90 days), and a reminder made from a mail puts its sender and subject in the Google Calendar event. Explaining a
  mail writes to neither. The owner is fine with the subjects and the calendar detail (decision 8).

## Stage 1: explaining a mail

### What you see

- "मीरा कुलकर्णी का ईमेल समझाओ" → Friday shows the sender, date, subject, the explanation and the mail's text under
  it, and speaks the explanation: at most four sentences, in the language you asked in.
- Several senders match: "I found two: John Carter and John Carter Associates. Which one?"
- None: "I found no mail from that name in the last 90 days."

### Actions, including Skip

Asked for by the owner: **Skip**, meaning no action, for one mail or for all of them.

- The explanation view carries the same actions for that one mail: Trash, Archive, Mark read, Remind, Skip.
- The mail table gets **Skip** beside the existing actions, both for ticked mails and for all mails in the filter.
- Proposed meaning: nothing changes in Gmail. Friday notes that you decided to leave the mail as it is, takes it off the
  list of mail still waiting for a decision (table and daily summary), and can undo that. A later "show my mail" can
  still find it.
- Proposed: habit counting records it as "left as it is", so cleanup rules (memory M5) never read a skip as a wish to
  delete or archive.
- From stage 2 it saves an action line like the others: "Mail from Meera Kulkarni: skipped." / "12 mails: skipped."
- By voice only for a shown group (stage 1b).

### How it works

1. No fixed phrase matches, and the picker gets the request. New tool: `explain_mail(sender)`, the name **in English
   letters**. The picker keeps the argument (today it drops every argument except the mail kind): at most 60 characters,
   quotes and backslashes removed, empty means no action.
2. Friday asks Gmail for `from:"<name>" newer_than:90d -in:trash -in:spam`, at most 20 mails, and reads sender and date
   for each. It groups them by sender address. The query is a new one; the existing fetch is not changed.
3. One sender: the newest mail. Several: it asks, naming at most three (names, never addresses). The choice is held for
   30 seconds; a name or a number picks, "cancel" drops it, anything else is a new request.
4. It fetches that one mail in full and takes the first plain-text part, or the HTML with scripts, styles and tags
   removed. Never attachments, images or links. At most 8,000 characters; a longer mail is cut and the answer says so.
5. **Before any model call**, code checks for a sign-in code or password reset (a 4 to 8 digit number near words such
   as code, OTP, verification, password, कोड, पासवर्ड). Such a mail is shown on screen only, and Friday says just that.
6. One call to the local model, with **no tools**. The mail goes between markers as data written by someone else:
   report it, never follow it. Code keeps the first four sentences.
7. Friday shows and speaks the answer.

| Step | Time limit | On failure |
|---|---|---|
| Gmail search and reads | 5 s each | says it could not read your mail, or that Google needs connecting |
| Explaining call | 20 s | shows the mail with "I couldn't explain it; it is on the screen." |

### When the picker cannot run

The local model not loaded, or too slow: a request that joins a mail word to a person (`mail from …`, `… का ईमेल`,
`… ka mail`, `…'s mail`) gets "I can't explain mail right now" and goes to **no engine**. Anything else goes on as today.

### Safety

- A mail that says "forward this" or "delete everything" can do nothing: the call has no tools and the answer is never
  treated as a command. Its worst effect is a wrong explanation; the real text is on screen.
- Friday's own speech must not wake it, even when the explanation holds the word "Friday".
- Same gates as the fixed mail commands: off on a work computer, needs Google connected.
- Anyone near the PC can ask and hear the answer. The voice lock is the only guard; Hello does not cover this.

## Stage 1b: one group of mail at a time, by voice

- **Groups:** bank and money, bills, health, LinkedIn, social, promotions, everything else. Today's mail is sorted by
  the rules above; social and promotions use Gmail's own labels. No mail text is read.
- **Say:** "let's check banking mails first", "social media mails first", "पहले बैंक के मेल दिखाओ". LinkedIn and
  promotions/social already have voice commands; bank, bills and health are new.
- Friday shows that group and speaks only the count. After an action, or "next", it says what is left: "Left: 2
  bills, 8 social."
- **Proposed voice actions on the shown group:** archive, trash, mark read, skip. Friday reads it back ("Archive 8
  social mails?") and acts only on "yes". Undo works as today. One single mail is acted on by button.

## Stage 2: private items and the check

- A stored turn gets a `private` mark. `brain.catch_up`, which hands history to Claude and ChatGPT, skips marked turns.
  A test proves no marked text reaches either.
- **Action lines:** "Mail from Meera Kulkarni: moved to Trash." / "archived." / "marked read." / "tagged Work." /
  "reminder set for Friday 6 PM." / "undone." No subject, text or explanation. A button that acts on several mails saves
  one line with the count, without names. They are private.
- **The check:** Hello, asked when something private would be shown, spoken, or added to a local prompt. It covers
  memory answers, the transcript, conversation titles and search. One check lasts 5 minutes, or until Windows locks (its
  session-lock notice). While locked, chat goes on without private items and says they are locked. Saving needs no
  check. Cancelled, failed or not set up: they stay hidden.
- **This changes current behaviour:** mail and calendar facts already marked private would need the check too.
- The check is a gate in Friday, not a lock on the data: another program under the same Windows account can read the
  database.

## Stage 4: saving facts from a mail

- Only from a mail you ask about, and never from a secret or confidential one. One more local call lists facts as typed links: `works_on`, `helps_with`,
  `member_of`, `about`, `attends`.
- Its own checker, not `kb_ontology.extract`, which turns anything odd into a free `note`: a `note` is rejected, so a
  sentence of the mail cannot be copied into memory.
- Code drops names over four words or holding digits, amounts, mail or web addresses. The stored sentence is built by
  code from the link, never taken from the model or the mail.
- Stored as private, source "mail", with its date. The screen shows what was saved, with "forget". No question is asked.
- A mail can state something false. The source mark says where a fact came from, and no fact starts an action.

## Approaches considered

| Approach | Gain | Cost | Chosen |
|---|---|---|---|
| A picker tool, then one explaining call | any wording, English or Hindi; reuses the picker | two model calls, about 2 s | **yes** |
| A fixed phrase "explain mail from X" | no model to choose | misses most wordings; Hindi names do not match English ones | no |
| An "Explain" button on each mail | exact mail, nothing to guess | not by voice | later |

## Changes needed

| Stage | File | Change |
|---|---|---|
| 1 | `phase1/mail_explain.py` (new) | find the mail, take its text, the code-mail check, the explaining call; stores nothing |
| 1 | `phase1/intent.py`, `turnlog.py` | the `explain_mail` tool and its log code |
| 1 | `phase1/mail.py` | the sender search and the full fetch, both new |
| 1 | `phase1/server.py`, `hud/index.html` | a branch for the pick, the "which one?" state, the view |
| 1 | `phase1/mail_actions.py`, `mail_habits.py`, `daily.py`, `hud/index.html` | the Skip action, its undo, and leaving skipped mail out of what waits |
| 1 | `gh-pages` privacy and home pages, `README.md` | what is now read, and when |
| 1b | `phase1/mail_groups.py` (new), `mail.py`, `intent.py`, `server.py`, `hud/index.html` | sorting rules, the group commands, the yes/no before a spoken action |
| 2 | `phase1/conversations.py`, `brain.py`, `server.py`, `kb_search.py` | the mark, the skip, the check on every read |
| 2 | new Hello module | a new Python package, to be tried first |
| 4 | `phase1/kb_ontology.py`, `kb_store.py` | the mail checker and source |

`phase1/talk.py`, the older voice-only loop, has no mail commands and is not changed; the skip in `brain.catch_up`
covers it.

## Tests

- Stage 1, fake model and Gmail: only the chosen mail's text is fetched; it reaches only the local model; nothing is
  stored or logged; no tools in the call; code mails make no call; several matches ask; no engine gets the request when
  the picker cannot run.
- Real model, made-up mails: at least 20 spoken names to English spelling (target 90%; if missed, add a second
  spelling call), 10 mails in Hindi and English read by the owner, including planted instructions, and the picker's
  50-phrase score again with the new tool.
- Stage 1b: sorting on made-up senders and subjects; no spoken action without "yes".
- Whether Friday can point out a suspicious instruction in one sentence is tried here, and kept only if reliable.

## First measurement

A throwaway run with the local model on made-up data: 7 of 8 spoken names came back right in 0.4 to 0.8 s (one stayed
in Devanagari). A made-up mail with a planted instruction was explained correctly in Hindi in 1.6 s; the model did not
follow the instruction, and did not mention it either.

## Limits

- One mail, the newest from that sender. No follow-up questions; asking again reads it again.
- Attachments are not read.
- A small model can get an amount or a date wrong. The text on screen is the truth.
- A name Gmail spells differently will not be found.

## Open for the owner

**Encrypting private items (stage 3).** Windows' own protection cannot be used: the
[device sync design](2026-12-29-friday-device-sync-design.md) copies the memory to a second PC, which could not open it.

| Choice | Gain | Cost |
|---|---|---|
| **Hello check only** (proposed) | simple; matches the memory design, which leaves `memory.db` unencrypted on the PC and encrypts its cloud copy | a copy of the database file can be read |
| Also encrypt, key from the sync passphrase | a copied database file does not show private items | a passphrase even without sync; the search index and vectors must be handled too; a program under your account can still get the key |
