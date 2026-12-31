# Friday: next improvements

**What shipped** (Checked against the code on 31 December 2026):

| Task | Shipped |
|---|---|
| T1 CI, tags, restart | v0.2.13 |
| T2 README and llama-server wording | v0.2.14 |
| T3 pinned packages, sample `models.ini` | v0.2.15 |
| T4 log expiry, local fonts | log expiry v0.2.16; **fonts not shipped** for `/` (plan item 1.6) |
| T5 chat loads no Claude settings | v0.2.17 |
| T6 end-to-end tests, Hinglish scorer | v0.2.18 |
| T7 quiet wait | v0.2.19 |
| T8, T9 streaming | v0.2.20, v0.2.21 |
| T10 Google sign-in, read mail and calendar | v0.2.29 (read-only fix v0.2.31) |
| T11 mail actions, daily summary | v0.2.32; the automatic cleanup rules moved to memory M5, **not built** |
| T12 tray and hotkey (Ctrl+Space, not Ctrl+Alt+F) | v0.2.26 |
| Stage 2: reminders | v0.2.25, v0.2.41 |
| Stage 2: meeting recording and notes | **not built** (plan item 5.2) |
| Phone app | parked (plan item 5.9) |


**Out of date (kept for history).** Most of this was built later, with other version numbers. For current state and order see [the master plan](../PLAN.md).

Status: **not approved.** Stage 1 was reviewed by six Haiku reviewers and revised. Stage 2 is an outline that no reviewer has seen. Date: 2026-12-28.
Base: `main` at `7784cb1` (v0.2.11) plus pull request 8 (`/ws` fix, v0.2.12). Code paths are under `phase1\`; `CHANGELOG.md`, `README.md` and `docs\` are at the repo root. There is no `.github\` yet. Line numbers are approximate.

## 1. Goal

**Stage 1:** the twelve improvements below. **Stage 2:** meeting notes and calendar reminders. A phone app is parked as a future improvement. Each stage is one approval and a series of small pull requests, each tested and merged before the next.

| # | Item |
|---|---|
| 1 | Speak replies as they arrive; make the 5 s quiet wait adjustable |
| 2 | Tests on every pull request, end-to-end voice tests, release tags, restart after a crash |
| 3 | A measured Hinglish accuracy score |
| 4 | Tray icon and global hotkey |
| 5 | Merge the `/ws` fix (pull request 8) |
| 6 | Stop loading your global Claude settings into chat turns |
| 7 | Correct the README |
| 8 | Expire the request log |
| 9 | Ship the HUD fonts |
| 10 | Pin packages, sample `models.ini`, clearer setup |
| 11 | Replace user-facing "Ollama" wording |
| 12 | Calendar (read) and email (read, archive, move to Trash), with a daily summary |

Items 1–4 are the ones that could raise the comparison rank against Wispr Flow and Claude Duet. Building them does not guarantee a higher place.

**Terms.** *HUD*: Friday's screen in the browser. *llama-server*: the program on this computer that runs the local models. *Gemma*: hears English and Hindi, and answers in Local mode. *Whisper*: checks the wake word and is the fallback for hearing. *Kokoro*: Friday's voice. *Talk-over*: you speaking while Friday talks, which stops it. *Turn*: one request and everything Friday does because of it.

## 2. Before the run

1. You merge pull request 8 (item 5). Nothing that changes mail may ship before it.
2. The main folder is updated to `main`, Friday is restarted, and it runs for a day. `python turnlog.py --days 1` gives the delay baseline.

## 3. Stage 1 tasks, in order

One at a time, because most edit `server.py`. Acceptance command for every task, from `phase1`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider` (1137 pass today). Tests are written first and seen to fail. Every task also updates `CHANGELOG.md`. "Calls" is the most tool calls the worker model may use.

| Task | Ver. | Item | What | Files | Must not change | Calls |
|---|---|---|---|---|---|---|
| T1 | 0.2.13 | 2 | New CI workflow (Windows, Python 3.12); tags; restart after a crash | new `.github/workflows/tests.yml`, `run_hud.ps1` | app behaviour | 30 |
| T2 | 0.2.14 | 7, 11 | Correct the README; llama-server wording on screen and in messages | `README.md`, `phase1/README.md`, `server.py`, `local_chat.py`, `research.py`, `hud/index.html`, `tests/test_llama_server_labels.py` | stored keys, usage-log values, HUD message fields | 35 |
| T3 | 0.2.15 | 10 | Pin every package; `pytest` to its own file; sample for `AI\models.ini`; setup reports what is missing | `requirements.txt`, new `requirements-dev.txt`, `setup.ps1`, `tests.yml`, new `models.sample.ini` | installed versions | 30 |
| T4 | 0.2.16 | 8, 9 | Drop `data\log.jsonl` rows older than 90 days; local fonts | `server.py`, `hud/index.html`, new `hud/fonts/` | the figures on screen | 35 |
| T5 | 0.2.17 | 6 | Chat turns load no user, project or local settings | `brain.py`, `tests/test_brain.py` | background tasks, the tool hook | 25 |
| T6 | 0.2.18 | 2, 3 | End-to-end tests from audio clips, including the Hinglish score | new `tests/e2e/` | product code | 45 |
| T7 | 0.2.19 | 1 | Quiet-wait setting | `settings.py`, `server.py`, `hud/index.html`, `tests/test_listen_until_quiet.py` | follow-up pause, 8 s and 120 s limits | 30 |
| T8 | 0.2.20 | 1 | Streaming for Local | `llama.py`, `local_chat.py`, `server.py`, `settings.py` | answers, search consent, voice lock | 70 |
| T9 | 0.2.21 | 1 | Streaming for Claude | `brain.py`, `server.py` | search consent | 50 |
| T10 | 0.2.22 | 12 | Google sign-in; read today's calendar and mail | new `google_auth.py`, `calendar_read.py`, `mail.py`; `server.py`, HUD, `requirements.txt` | no mail is changed | 70 |
| T11 | 0.2.23 | 12 | Archive; cleanup with preview; undo; daily summary | `mail.py`, new `daily.py`; `server.py`, `settings.py`, HUD | nothing is permanently deleted | 70 |
| T12 | 0.2.24 | 4 | Tray icon and hotkey | new `tray.py`; `server.py`, `settings.py`, `requirements.txt` | the HUD in the browser | 40 |

## 4. Design notes

### CI and restart (T1)

- The first job is a trial: some speech libraries may not install on a clean machine. Tests that cannot run there are marked and listed, not deleted.
- `run_hud.ps1` restarts the server if it exits with an error, at most 5 times in 10 minutes, and never after `stop_friday.ps1`.

### Request log and fonts (T4)

- Pruning runs at startup and daily, under the same lock as writing, with a test for a write during pruning.
- Remove the Google Fonts links (`hud/index.html:7-9`). Your daily notes are yours and are not pruned.

### Claude settings (T5)

Change the chat path (`brain.py:318`) only. `test_brain.py:136` expects the old value; replace it and assert the tool hook is still set. Record input tokens before and after.

### Quiet wait (T7)

Replaces `SILENCE_SECONDS` only. Choices 1.5, 2, 3, 5 s; default 5.

### Streaming (T8, T9)

- A setting `stream_replies` turns it off and restores today's path.
- `llama.py` gets a streaming reader with an overall time limit. Stop and talk-over close the connection.
- Sentences are cut with `normalizer.split_sentences` and sent to the existing speech path. The screen shows the line when the reply is complete.
- A tool call, including one written as text, is never spoken; that turn uses today's path.
- A Hindi or Hinglish request (`hindi.looks_hindi`, `hindi.wants_hinglish`) is not streamed, because the Devanagari rewrite needs the whole reply.
- Claude streams only when web search is **Automatic** or **Off**, not **Ask first**.
- Done when a test shows sentence one reaching Kokoro before the reply is complete, and median `first_audio_ms` is compared with the baseline.

### Mail and calendar (T10, T11)

Assumes Gmail and Google Calendar.

- **Access:** `calendar.readonly` and `gmail.modify` (read, label, archive, Trash; no permanent delete). You create the Google sign-in client and approve it yourself. The sign-in uses a state value and PKCE. The token is encrypted with Windows' own data protection under `data\`.
- **Expired sign-in:** cleanup and summary are skipped, and the screen says to sign in again. Google may expire sign-ins weekly for an app left in "testing" status; check the current rule before T10.
- **Cleanup rules, first match wins:**
  1. Keep: starred, important, or a thread you replied to.
  2. Keep: subjects about receipts, invoices, banking, tax, security or one-time codes.
  3. Keep: LinkedIn comment notices, connection requests, direct messages and mentions.
  4. Trash: other LinkedIn mail in Promotions or Social.
  5. Trash: other mail in Promotions or Social.
  6. Everything else: keep. An unrecognised LinkedIn mail is listed in the summary.
- **Delete means Trash**, which Gmail empties after 30 days. "Undo today's cleanup" restores the day's messages.
- **Preview:** cleanup is off by default and only reports. After at least three previews, you turn it on in Settings. The first real run covers the last 7 days, at most 200 messages.
- **Archive** is on request. A voice command that changes more than one mail needs a button press on screen.
- **Daily summary**, at the first greeting of the day or when you ask: counts, senders and subjects of mail worth reading, and today's events. It is built by code, not by a model.
- **Privacy:** mail and calendar text goes to no model, and never into `log.jsonl`, the daily note or the conversation store (which can be replayed to Claude). The summary is a direct turn, not a background task, because task results are stored. Tests check each of these.
- The spoken greeting gives counts only, as another program can trigger it. Senders and subjects appear on screen.
- The action log holds message IDs, the rule used and the sender's domain, for 45 days.

### Tray (T12)

`pystray` and the Windows `RegisterHotKey` call, inside the server so it holds the key. Menu: Talk, Stop, Open Friday, Quit. Hotkey Ctrl+Alt+F. The HUD stays in the browser, so this alone is unlikely to change the rank.

## 5. Stage 2 (outline, not reviewed)

A detailed design and review follow Stage 1, before any building.

| Part | Approach | Open points |
|---|---|---|
| Reminders | Read and create calendar events (adds `calendar.events`; you approve again). Friday speaks a reminder when due, or at your next unlock if you were away | "Upon arrival" is taken to mean the reminder's time, not reaching a place |
| Meeting recording | "Start meeting notes" records your microphone and the computer's sound; a clear on-screen mark while recording | Capturing computer sound needs an extra library |
| Transcript and notes | Whisper transcribes on the laptop; the local model writes summary and action items; audio is deleted afterwards | Speakers are "you" and "others", not named |
| Saving | OneNote, through your Microsoft sign-in, so notes sync to your other devices | Ask only for permission to create pages; check this before building |

Tell participants before recording; consent may be legally required. Synced notes and transcripts are stored by Microsoft. They are never given to Claude.

## Future improvement, parked: phone app

Not part of this plan's work. Tracked in [issue 9](https://github.com/maxh8086/friday/issues/9). Your notes on it:

- A Friday app on the phone that runs its own model, under 2 billion parameters, on the phone's GPU.
- It syncs meeting reminders, notes, transcripts and alerts through Google.
- Before building it: confirm the phone, and trial models and runtimes on it for speed, memory, battery use and Hinglish quality.

## 6. What only you can do

1. Merge pull request 8.
2. Create the Google sign-in client and sign in (before T10).
3. Record 30–50 short Hinglish clips and type what each says (for T6's score). Dictate the same clips into Wispr Flow to compare.
4. Turn mail cleanup on after reading the previews.

## 7. Decisions

| # | Question | Recommendation |
|---|---|---|
| 1 | Gmail and Google Calendar? | Assumed yes |
| 2 | Once you turn cleanup on, run it daily or ask each time? | Daily |
| 3 | Keep LinkedIn direct messages and mentions? Your rule would otherwise remove them. | Keep |
| 4 | May the run merge its own pull requests? | Yes: after local tests until T1, then only when CI passes |
| 5 | May it download the two fonts (JetBrains Mono, Space Grotesk, open licence)? | Yes |
| 6 | Meeting notes in Google Docs or OneNote? | **Decided: OneNote** |
## 8. Risks

| Risk | Handling |
|---|---|
| A wanted mail goes to Trash | Keep rules, previews, 30-day Trash, undo |
| Streaming breaks talk-over or speaks half a tool call | Off switch; tests for both; end-to-end tests first |
| Removing Claude settings removes something Friday relied on | Check sign-in and one question before merging |
| CI cannot run a speech library | Trial run first |

## 9. Not included

Permanent deletion, sending or replying to mail, a phone app (parked above), other mail providers, Mac or Linux, and a new wake-word model.
