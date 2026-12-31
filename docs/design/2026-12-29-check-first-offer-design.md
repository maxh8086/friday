# Check first: offer to look instead of guessing

**Status:** built (plan item 1.3). Approved by the owner on 31 December 2026; not reviewed by a design review. Where the code
differs from this text, the [build plan](2026-12-31-check-first-offer-plan.md) is right: the offer comes before the model
picker, Hindi and Hinglish questions get Hindi lines, and a work computer gets no offer. All examples are made up.

## Why

Friday's mail and calendar commands are exact phrases. A question worded another way goes to an AI model, which cannot
see your mail and at best says it does not know. Friday should say what it has not checked and offer to check.

## What you see

> **You:** anything from the bank?
> **Friday:** I last checked your mail 40 minutes ago. Shall I check now?  **[Yes] [No]**
> **You:** yes
> **Friday:** I found 2 mails in your inbox for "bank". They're on the screen.

| Situation | What Friday says |
|---|---|
| Not checked since it was last set up | "I haven't checked your mail yet. Shall I check now?" |
| Checked before | "I last checked your mail {just now / N minutes ago / N hours ago / on {day}}. Shall I check now?" |
| Google not connected, or sign-in expired | today's "isn't connected" / "has expired" line, and no offer |
| Another day ("am I busy on Friday?") | "I can only read today's calendar for now.", and no offer |
| You answer no, or nothing for 30 seconds | "Okay." / the question closes |
| You say something else | the question closes and the new request is handled |

A clear command ("check my mail", "what's on my calendar") still checks at once. This is only for the unclear ones.

## Which questions get the offer

The app decides with fixed patterns, after all existing commands and before any model. A model never decides and never
states a time.

| Kind | Examples that get the offer |
|---|---|
| Mail | a question naming mail, email, inbox or मेल ("any reply in my mail?", "bank se koi mail aaya?"); "anything from {who}"; "did {who} reply / write / send anything"; "heard from {who}" |
| Calendar | a question naming meeting, calendar, schedule or appointment about **your** day; "am I busy"; "do I have time at {hour}" |

**Never offered**, so it goes to the model as today: writing or explaining ("write an email to…", "draft a reply", "how
do I…", "what is a calendar invite"), and requests to do something ("send…", "schedule…", "remind me…"). When unsure,
do not offer: a missed offer costs a rephrase, a wrong one interrupts.

## What "yes" does

| Question | Yes does |
|---|---|
| names a sender or a word ("from the bank") | searches your inbox for it and shows the table |
| any other mail question | the same as "check my mail" |
| calendar | the same as "what's on my calendar" |

Read only. No mail is changed.

## How it works

- Reuses the yes/no question Friday already has for web search (buttons, voice "yes"/"no", 30 seconds).
- The time of the last read **for you** is kept per service (`checked_mail`, `checked_calendar` in `memory.db`): set by
  the mail and calendar commands, the mail table and the daily summary. Background habit counting does not count, since
  you were told nothing.
- Your question, the offer and the answer are private like today's mail commands: not stored in a conversation, not
  logged with their words, never sent to a model. The word searched for is not stored.
- The same for all three engines, since it happens before them.

## Approaches considered

| Approach | Trade-off | Choice |
|---|---|---|
| The app matches patterns and asks | predictable; the time and the offer are always true; misses unusual wording | **chosen** |
| The model asks, using a tool | wider wording; the small local model uses tools unreliably and can invent a time | no |
| Check at once without asking | one turn less; you asked to be asked, and an unwanted match would open your mail on screen | no |

## Changes needed

| Part | Change |
|---|---|
| new `google_offer.py` | the patterns, the sender or word, the "last checked" line |
| `server.py` | open the question, handle yes and no, record the read times |
| `hud/index.html` | nothing expected: the yes/no card exists (check its wording is not search-specific) |
| README, CHANGELOG | a short note |

## Limits

- Friday's lines are in English, like its other mail replies.
- Only today's calendar and your inbox can be checked.

## Test before release

Each example and each "never offered" sentence, in English, Hindi and Hinglish; not connected and expired; yes, no,
timeout and a new request; no model call and nothing stored for the offer turns; a clear command still checks at once.
