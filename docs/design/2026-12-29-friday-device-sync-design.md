# Friday on more than one PC (design)

Status: **approved 2026-12-29 for the Personal profile, unreviewed** (the EGM review has not been run). The Work
profile's Microsoft side (section 11) goes through classic Outlook and was approved for building on 2026-12-29.

Built: reminders in Google Calendar (v0.2.41), the Work or Personal choice (v0.2.42) and tasks in Google Calendar
(pending release; [plan](../superpowers/plans/2027-01-01-calendar-tasks.md)). Not built: sync,
the classic Outlook connection. State and order: [the master plan](../PLAN.md).

## 1. What this is for

Friday's memory and habits are restored on a second computer at regular intervals. The first computer owns the
memory; any computer can be made the primary from Settings. Windows PCs first (a phone later); copies in Google Drive
or OneDrive; reminders and tasks live in the calendar; the passphrase is only asked for a new PC and to change the
primary; with a lost passphrase and no PC left, start over from the empty database layout in the repository.

- **Goals:** every PC of the same profile (section 1a) has the same memory and habits; only one PC writes memory; the
  user can move that role;
  reminders and tasks are the same everywhere, including the phone's calendar.
- **Not goals:** a phone app, merging memory changes from two PCs, syncing chat history.

## 1a. Two profiles: Work and Personal

A work computer stays separate and uses Microsoft; a personal one uses Google.

| | Personal | Work |
|---|---|---|
| Sign-in, mail, calendar, reminders | Google | Microsoft (Outlook). **Nothing for Microsoft is built or designed yet.** |
| Memory copies | OneDrive (decided 2027-01-01; was Google Drive) | work OneDrive |

- The profile is chosen once, at first set-up. Changing it starts an empty memory.
- Nothing crosses between profiles: each has its own memory, passphrase, claims and copies. The profile is written in
  every copy and claim, and a different one is refused.
- A Work PC is offered no Google sign-in.
- This replaces the free choice of Google Drive or OneDrive below: the place follows the profile.
- Decided 2027-01-01: both profiles use their own OneDrive folder; the Google Drive way is not built. As built:
  [plan](../superpowers/plans/2027-01-01-device-sync.md).
- On a Work PC: Claude is off, web search is on, and the local model answers. The HUD's Google
  Fonts would be bundled.
- Copilot is not used. Copilot Chat without a paid add-on has no supported way in for another app. Microsoft's Work IQ
  API needs no add-on seat, but an administrator must set up billing per use and grant consent. GitHub Copilot: not
  wanted.
- ChatGPT as a choice when Claude is not wanted: see `2026-12-29-friday-chatgpt-engine-design.md`. A Work PC would
  use it only with the office ChatGPT sign-in, if the company allows it.
- Where sections 3 to 10 say Google Calendar or Gmail, they describe the Personal profile.
- To check before any Work build: whether the company allows Friday to be installed and to sign in to its Microsoft
  account.

## 2. Approaches

| Approach | Good | Bad |
|---|---|---|
| Encrypted copies in cloud storage, one writer (**chosen**) | works with either PC off; no merging | copies are up to 15 minutes old |
| Other devices connect to the primary | always current | primary must be on; opens Friday to the network |
| Every device writes, then merge | nothing is read-only | conflicts; the memory design rules it out |

**Where the copies are kept** is the user's choice in Settings, the same on every PC ("the cloud folder" below):

- **Google Drive:** through Friday's existing Google sign-in (`drive.file`).
- **OneDrive:** Friday writes the files into a folder inside the user's OneDrive folder, and Microsoft's OneDrive app
  syncs them. No Microsoft sign-in in Friday. Friday cannot tell when the sync has finished, so a copy can arrive
  later than 15 minutes.

## 3. Roles

- **Primary:** saves memory, learns from mail, runs mail rules, uploads copies.
- **Secondary:** restores the primary's copies and reads them. It never uploads a memory copy.

**Ownership** is a small claim file in the cloud folder. Its name carries a generation number, a time and a random
device id; the name the user gave the device is inside, encrypted. Claims are only added, never overwritten. The
owner is the claim with the highest generation; between two of the same generation, the earlier time, then the lower
device id.

- The first PC that turns sync on finds no claim, sets the passphrase and writes generation 1.
- A later PC finds a claim and becomes secondary. Memory it already had is kept as `memory.db.unsent`, and Friday
  says so.

## 4. Changing the primary

On the PC that should become primary, **Settings > Make this PC primary**:

1. Friday asks for the passphrase, and shows which device saved last and when.
2. It restores the newest copy. If that fails, nothing changes.
3. It adds a claim with the next generation, reads the claims again to check it won, and uploads a copy.

The old primary sees the higher generation at its next check, before it uploads anything, and becomes secondary.
Changes it had not uploaded are kept as `memory.db.unsent` and reported. They are not merged and not thrown away.

## 5. Passphrase and copies

- The user types a passphrase in two cases only: **once on each new PC**, and **to change the primary**. The regular
  restores never ask: each PC keeps the passphrase protected by Windows.
- A copy is made with SQLite's backup function, encrypted (AES-GCM, key from the passphrase with scrypt) and
  uploaded. The live file is never synced.
- **Why not Windows Hello as the key:** Microsoft describes a Hello credential as device-specific, and an app cannot
  read its private key. A second PC could not open the copy.
- The primary checks every 15 minutes and uploads only if something changed. A secondary checks at start and every
  15 minutes, and downloads only a newer copy.
- Kept: the newest copy, and the last one of each of the previous 7 days.
- A copy made by a newer Friday (newer database version) is not restored: Friday asks the user to update.

**If the passphrase is lost**, old copies cannot be opened. Then:

- On a PC that still has the memory, **Set a new passphrase** makes it primary and uploads new copies. The other PCs
  type the new one once. Nothing is lost.
- If no PC has it, **Start fresh** makes an empty memory from the database layout in the repository (`kb_store`
  already creates it; it holds no personal data), with a new passphrase.

## 6. What is copied

| Copied | Stays on each PC |
|---|---|
| the memory database: facts, things, mail habits and rules | Google sign-in and passphrase |
| settings: daily summary, voice, speaking speed, listening language, sounds | microphone, models, engine, web search, voice lock |
| | chat history, running timers |

Reminders and tasks are not in the copy: they live in Google Calendar (section 7).

## 7. Reminders and tasks in Google Calendar

- Friday makes its own calendar, "Friday", and writes only there. It reads it, with the user's other events, to read
  them out and remind.
- As built: the tasks are Friday's existing to-do list, and a task that came from Google is left out of what a model
  is told. A chat turn naming a task or reminder that came from Google is not sent to Claude or ChatGPT.
- A reminder is an event at its time. A task is an all-day event on its day (today if none is given); Friday lists it
  as pending until it is done, then deletes it.
- Every PC that is on says a reminder. The phone's calendar app can notify too, with no Friday on the phone.
- Any PC, primary or not, can add or finish one: Google holds the list, so there is nothing to merge.
- Friday keeps the last list on each PC, so reminders still ring without internet; ones made offline are sent later.
- Timers ("set a timer for 10 minutes") stay on the PC.
- **Changes a promise:** today reminders never leave the PC. Their text, including sender and subject for a reminder
  made from a mail, goes to the user's Google Calendar. It still goes to no model at Anthropic.
- **New permission:** `calendar.app.created` ("Make secondary Google calendars, and see, create, change, and delete
  events on them"), so Friday cannot change the user's other events. The user presses Connect Google once more.
  Without a Google sign-in, reminders stay on the PC as today.

## 8. On a secondary

- Questions are answered from memory as usual.
- "Remember", "forget" and "correct" are refused: "This PC has a copy. Make it primary in Settings to change it."
- The user can still act on mail by button. The primary sees those actions in Gmail's history and counts them as the
  user's own, which they are. Undo works on the PC that made the change.
- No mail rule runs and nothing is learned.
- A newly promoted primary also reads the copied `mail_action` table for Friday's own past actions, so it does not
  learn from what the old primary did by itself.

## 9. Setting up another PC

Install Friday, choose the same cloud folder, type the passphrase. For Google Drive also add the same Google client
file and press Connect Google; for OneDrive be signed in to the OneDrive app. To be confirmed on the first real try:
a second PC using the same Google client sees the first one's Drive files and Friday calendar.

## 10. Build

Two pull requests, in this order:

1. **Reminders and tasks in Google Calendar.** Useful on one PC too. `reminders.py`, `google_auth.py` (writes allowed
   only to the Friday calendar), `server.py`, the HUD.
2. **Sync.** New `kb_sync.py`, with Google Drive and the OneDrive folder behind one list, read, write and delete
   interface. `google_auth.py` (Friday's own Drive files only), `kb_commands.py` (read-only), `server.py`,
   `settings.py`, the HUD. Builds on memory step M1 and takes the place of step M8.

`cryptography` is already in Friday's environment through another package; list it in `requirements.txt` at a fixed
version. `server.py` and `kb_commands.py` are also being changed by the memory work, so build after its current step
merges.

Tests first, with temporary folders as PCs and a fake Google: claim rules; take-over; unsent changes are kept; wrong
and reset passphrase; newer database version refused; no readable text in an uploaded file; a secondary refuses
memory writes and runs no rules; calendar writes go only to the Friday calendar; reminders ring offline. No test
calls Google.

## 11. Microsoft on a Work PC (classic Outlook; approved)

**What limits it.** Microsoft's recommended consent setting does not let users approve an app that asks to read mail or
calendar ([app consent policies](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/manage-app-consent-policies)).
So signing Friday in to a work account through Microsoft Graph usually needs the company's administrator.

| Way in | Needs | Gives | Limit |
|---|---|---|---|
| **A. Classic Outlook on the PC** (proposed) | classic Outlook signed in; no sign-in in Friday, no app registration | calendar, reminders, tasks, mail, mail actions | new Outlook has no such interface; classic is supported until [at least 2029](https://learn.microsoft.com/en-us/microsoft-365-apps/outlook/get-started/guide-product-availability) |
| B. Microsoft Graph sign-in | an app registration and administrator approval | the same, with either Outlook | depends on the company saying yes |
| C. No Microsoft connection | nothing | local model, web search, memory copies in OneDrive, reminders on the PC | no work mail or calendar |

**Decided:** A. The work computer has classic Outlook (confirmed 2026-12-29).

| What Friday does | On the Work PC |
|---|---|
| "What's on my calendar", daily summary | reads the Outlook calendar and Inbox on the PC |
| Reminders | Outlook appointments with a reminder, in a calendar folder named Friday, so they reach the phone's Outlook |
| Tasks | Outlook tasks, which Microsoft To Do also shows |
| Mail | the same buttons as for Gmail: read, archive, move to Deleted Items. No sending, no permanent delete |
| Memory copies | a folder in OneDrive |
| Answers | the local model; ChatGPT only with the office sign-in, if the company allows it |
| Web search | on |
| Claude and Google | off; no Google sign-in is offered |

- Friday talks to the running Outlook program through Windows automation (`pywin32`, to be listed in
  `requirements.txt` at a fixed version). It holds no Microsoft password or token.
- Mail and calendar text goes to no model, request log or conversation store, as on a Personal PC.
- A company security setting can make Outlook ask before another program reads it. Friday does not work around it.
- If Outlook is later replaced by the new Outlook, this stops working; classic is supported until at least 2029.

**Build order:** the Work or Personal choice at first start, then calendar and reminders, then mail.

**Before building:** the company must allow Friday to be installed and to read work mail and calendar. Being
technically possible does not make it allowed.
