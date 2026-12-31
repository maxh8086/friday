# Design: reminders and timers (v0.2.25)

Status: reviewed by six Haiku readers, revised, approved 2026-12-28. Written 2026-12-28. Branch `feat/v0.2.25-reminders`. **Built in v0.2.25.** Since then: reminders are copied to Google Calendar (v0.2.41), and every new reminder is read back and kept only after a yes (v0.2.76). Checked against the code on 31 December 2026.

## Goal

You can ask Friday to remind you of something, or to run a timer, by voice or typing. It works with either engine, with no model call, no account and no internet.

## What you can say

A leading name, "please", "can you" or "could you" is ignored.

| Request | Forms |
| --- | --- |
| After a while | "remind me to call the bank in 20 minutes", "in 2 hours remind me to stretch", "in an hour and a half", "in half an hour" |
| At a time | "remind me to join the call at 5 pm", "at 17:30", "at noon", "at midnight", "tomorrow at 9 am" |
| Timer | "set a timer for 10 minutes", "set a 10 minute timer" |
| Hindi and Hinglish, "after a while" only | "10 मिनट बाद chai याद दिलाना", "आधे घंटे बाद", "10 minute baad chai yaad dilana" (digits, एक to दस, पंद्रह, बीस, तीस) |
| List | "what are my reminders", "list my reminders" |
| Cancel | "cancel the reminder to call the bank", "cancel the timer", "cancel all reminders" |

## Rules

1. **Friday says back what it set**, with the resolved time: "I'll remind you to call the bank at 5:00 pm today."
2. **A time with no am or pm** is the next time the clock shows it: "at 5" said at 3 pm is 5 pm today; said at 6 pm it is 5 am tomorrow.
3. **A reminder request never reaches a model, even when it cannot be understood.** Friday says it could not set it and gives the forms. A model would answer "sure" and set nothing. A reminder request is one that:
   - starts with "remind me", "set a reminder", "set a timer" or "set a ... timer",
   - is a list or cancel request naming reminders or a timer, or
   - contains a Hindi or Hinglish command form: "याद दिलाना", "याद दिला देना", "याद दिलाओ", "yaad dilana", "yaad dila dena", "yaad dilao".

   Sentences that only mention reminding ("that reminds me of a film") are ordinary chat.
4. **Refused the same way:** a time in the past ("today at 9" said at noon), "tomorrow" with no time, and any other time wording ("next Tuesday", "after lunch", "half past five").
5. **Cancel** matches when every word you say after "reminder to" is in the reminder's text, ignoring case. One match is cancelled. Several are listed and none cancelled. None: Friday says so. "Cancel all reminders" cancels everything, timers included.

### Added while building

- Also refused with the forms, so no model answers them: alarm commands ("set an alarm", "wake me up at 6") and Hindi or Hinglish timer commands ("10 minute ka timer lagao").
- Also understood: "show me my reminders", "do I have any reminders", "stop the timer", "delete the reminder to ...", "cancel the stretch reminder", "I need a reminder to ...", a trailing "please".
- "Remind me what/how/why ..." with no time is a question and goes to the model.
- The wake listener lets go of the microphone when a reminder is due. Without this Friday never counts as idle while it waits for its name.

## When a reminder is due

- Friday waits until it is idle, using the same test as for finished background tasks. It then shows "Reminder: call the bank" in the transcript and as a toast, plays the ready sound if sounds are on, and says it. It is then removed. No snooze or repeat.
- **More than 2 minutes late**, for any reason (Friday was off, the computer slept, a long turn), it says "You missed a reminder at 3 pm: call the bank." Several late ones are said in one go.

## Storage and privacy

- `phase1/data/reminders.json` (git-ignored): `{"id", "text", "due", "created"}`, with `due` and `created` as UTC seconds. A timer is a reminder with the text "timer". Written to a temporary file and renamed. A file that cannot be read is renamed aside and logged, and an empty list is used.
- **Only the HUD server writes it**, so two programs cannot overwrite each other. The terminal version answers a reminder request with "Reminders work in the HUD."
- Your request and Friday's answer are recorded like any other: the request log (90 days) and the daily note in your vault (kept). Reminder text is not added to the usage or turn logs.
- The existing task list (`data\vault\directives.md`) is not used: it has no times and you edit it by hand.

## Code

| File | Change |
| --- | --- |
| `phase1/reminders.py` (new) | `handle(text, now)` returns a reply, or None when the text is not a reminder request. Storage and "what is due". The time is an argument, so tests need no clock. Durations in English reuse `router.parse_minutes`; Hindi and Hinglish are new. |
| `phase1/server.py` | Call `reminders.handle` in `handle()` before the router, so task and study rules never see a reminder ("remind me to log my study in 20 minutes" would otherwise log 20 minutes now). Move the idle test in `announce_loop` to `is_idle()` and check for due reminders in that loop. |
| `phase1/talk.py` | The terminal reply above. |
| `README.md`, `CHANGELOG.md` | The forms above. |

## Not in this version

Repeating reminders, snooze, dates other than today and tomorrow, Windows notifications (Friday speaks instead), a panel in the HUD, calendar events.

## Tests (`phase1/tests/test_reminders.py`)

Every form in the table with a fixed "now"; rules 2 to 5; a reminder request never calls a model; ordinary sentences with "remind" are left alone; "add a task" still adds a task; save and reload; a damaged file; due while busy waits; late reminders after a clock jump; the usage and turn logs hold no reminder text.

## Review

Six lenses, Haiku, read-only. Changed because of it: reminders moved out of the router's rule list; one writer; what counts as a request now covers list and cancel; the logging wording; late reminders defined by lateness; times stored in UTC; the timer stored as a plain reminder; no second loop.

Not taken: dropping Hindi and Hinglish (you speak Hinglish to Friday), dropping missed reminders (being told on arrival was part of your request), redacting reminder text from the request log (it is your own record on your own computer).
