# Medicines and digital wellbeing

*30 December 2026. Asked for by the owner. Not reviewed. Stage 1 approved by the owner on 31 December 2026 and built the same day (see Stage 1 as built); stages 2 to 4 not approved (plan item 6.4).*

## Goal

Friday reminds the owner and elders at home about their medicines, checks whether they were taken, keeps track of
missed ones, and nudges the owner about long screen time and habits. Not too often, not silent, with a weekly summary.

It builds on the existing reminders (`docs/design/archive/2026-12-28-reminders-design.md`), which have no repeat, snooze or
follow-up today.

## People

Each medicine and each record belongs to one person: the owner or a named elder. The owner adds people and their
medicines ("Papa ki dawai, BP ki goli, subah 9 baje"). Each medicine has a name, one or more daily times, and the
person.

- Friday calls the person by name: "Papa, subah wali dawai le li?" An elder's answer is accepted by name. Until guest voices are
  built, Friday cannot tell who answered, so the record says only that someone said yes **(proposed)**.
- The owner sees everyone's records. An elder is told this once when added **(proposed)**.

## Medicine follow-up

1. At the time: "<name>, <label> le li?"
2. With no "yes": she asks again after about 1 hour and 2 hours.
3. At 3 hours with no "yes" it is recorded as **missed**, and the owner is told when next there. Nobody else is told (owner decision).

"Haan" records it as taken, with the time. "Baad mein" waits for the next ask. "Skip" records it as skipped. She asks
only while someone is at the computer; an ask that falls while nobody is there waits, and the 3-hour limit still
applies.

## Screen time and habits (owner only)

- Activity is read from how long since the last key or mouse input. No screen contents, window titles or keys are read.
- After 90 minutes without a 5-minute break, she suggests one: at most 3 times a day, never during a call, and not in
  quiet hours **(proposed numbers)**.
- Habit suggestions (late nights, long stretches) come one at a time, at most one a day. "Mat bolo" stops that kind.

## Weekly summary

Sunday evening, and on request: for each person, medicines taken, skipped and missed; for the owner, screen hours,
longest stretch and late nights, with one suggestion.

## Safety and privacy

- Friday only reminds and records. She never advises on a dose, a missed dose or a medicine.
- She can remind only while the computer is on and Friday is running. Anything critical also needs a phone alarm, and
  she says so when a medicine is added.
- With a guest there she says "your reminder", not the medicine's name.
- Everything is stored on this computer, protected like the portfolio data. It goes only to the local model, never to
  Claude, ChatGPT or web search.

## Stages

1. Medicines per person, follow-up and records, by voice and typing (built: the registration dialog, reasons, approximate times, follow-up choice and the missed-dose time question).
2. Weekly summary.
3. Screen time and break suggestions.
4. Habit suggestions.

## Stage 1 as built

[Plan](../superpowers/plans/2026-12-31-medicines-stage1.md). Settled by the owner on 31 December 2026:

- Records are the owner's only. Every records request, by name or "my", needs Windows Hello; an elder is told once, when added, that the owner can see their records.
- Records and "list medicines" need Windows Hello (already unlocked: no prompt). "Everyone's" means all people; "my" means the owner's.
- A plain reminder that names a medicine (or says tablet, goli, dawai) is not copied to Google Calendar.
- Someone is here means keyboard, mouse or a request to Friday in the last 5 minutes.
- A dose that passed while Friday was off is recorded as missed, "I couldn't ask" (up to 7 days back).
- Records are kept 90 days; a records answer covers the last 7 days.
- The owner chooses per medicine what Friday says aloud, asked after the follow-up: the name, the reason, the owner's own words (for example "safed goli"), or skip for the time of day ("dopahar wali dawai", with subah 04:00 to 11:59, dopahar 12:00 to 15:59, shaam 16:00 to 19:59, raat otherwise). A reason with no reason saved falls back to the time of day. The question, the reminder and the missed news follow the chosen label. A chosen name or reason is heard by anyone present.
- Fixed wordings only: no model reads medicine sentences. Friday's replies follow the language of the sentence:
  English, Hinglish (Hindi words in Latin script) or Hindi (Devanagari). A name or a medicine is kept as typed. An
  unprompted line (the question, the reminder, the missed news) follows the language the medicine was added in.
- A plain reminder that names a medicine stays an ordinary one-off reminder only when it has "in N minutes",
  "N minute baad" or "tomorrow", or does not say "take". "Remind me to take <medicine> at <time>" (or with no time) starts
  the registration dialog (name, reason, time, follow-up choice, read-back).
- Reason: "for <person> for <reason>", "<name> <reason> ke liye", or asked after the add ("What is it for?").
- Approximate times: morning, afternoon, evening and night, each with its meal (before or after breakfast, lunch, evening
  tea, dinner), on the fixed schedule 8/9 am, 1/2 pm, 5/6 pm, 8/9 pm; the exact time is confirmed before the read-back.
  Counts ("morning 1", "1-0-1") are stored and shown as said; Friday never asks for or suggests them.
- Follow-up choice per medicine: "each" (the stage 1 asks at T, T+1h, T+2h, missed at T+3h) or "missed" (a reminder at
  T, one question at T+2h if nothing was recorded, missed at T+3h). Either way a missed dose gets one question for the
  time ("dawai kitne baje li?") and the owner is told only as described in the README.
- The weekly summary of stage 2 follows the same language rule. The owner's wording for it is "You missed <medicine> 3
  times last week. You need to be careful next time." (not built; stage 2 not approved).
