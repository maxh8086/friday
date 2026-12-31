# Friday: master plan

One list of everything planned, its state, and the order to build it in. Checked against the code, `CHANGELOG.md` and
the design documents on **31 December 2026**, at v0.2.99 (by searching the code and the changelog; nothing was run). Where this file and a design disagree about **state**, this
file is right; for **how** something works, the design is.

The priorities and order below are **proposed**; the owner has not confirmed them.

## Starting a new session

Say: *"Read `docs/PLAN.md` and start item N."* Then:

1. Read that item's design, if it has one. If it says "needs design", write one and get it approved before code.
2. Tests first. One change, one version, one branch and pull request.
3. In the same pull request, update this file: the item's state, and anything found on the way.

Test command, from `phase1\`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`

## Built

| Area | What | Since |
|---|---|---|
| Voice | wake name, Talk, one-breath commands, listening sounds, talk-over, voice lock | up to v0.2.27 |
| Voice | replies spoken while written (Local and Claude); quiet-wait setting | v0.2.19–v0.2.22 |
| Engines | Local (llama-server, the default), Claude, ChatGPT | ChatGPT v0.2.38 |
| Chat | conversations kept on the PC, history recall, Hindi and Hinglish | |
| Commands | web search with consent, research, reminders and timers, "ask Claude" | reminders v0.2.25 |
| App | tray icon, Ctrl+Space, restart after a crash, turn log, tests on every pull request, release tags | |
| Security | `/ws` needs its origin and a per-run key; chat loads no Claude settings; request log expires | v0.2.12–v0.2.17 |
| Mail and calendar | read today, mail table, Trash/Archive/Read with Undo, daily summary | v0.2.29–v0.2.32 |
| Portfolio | prices from a Google Sheet; holdings, buy and sell levels, watches, questions and Drive backup by voice or typing ([portfolio design](design/2026-12-30-portfolio-tracker-design.md) stages 1–2; new companies through the [sheet lookup](design/2026-12-31-portfolio-sheet-lookup-design.md)) | v0.2.64–v0.2.99 |
| Mail groups | today's mail by group (bank, bills, health, LinkedIn, social, promotions, other), spoken group and action requests with a yes or no, Skip | v0.2.53 |
| Private items | "unlock private items" and "lock private items" with Windows Hello (5 minutes, not sliding; a Windows lock closes it); private turns hidden from engines and locked in the Transcript | v0.2.57 |
| Explain one mail | "explain X's mail": the newest mail from that person, read once and explained by the local model in at most four sentences; nothing kept; sign-in codes on screen only (stage 1) | v0.2.55 |
| Memory | remember/forget/correct (M1), mail counting (M2), meaning search (M3), mail actions (M4) | v0.2.33–v0.2.37 |
| Mail first look | last 30 days on first connect: senders, tags, saved choices | v0.2.40 |
| Reminders on Google Calendar | copied to a calendar named Friday | v0.2.41 |
| Work or Personal computer | a work PC has Claude, ChatGPT and Google off | v0.2.42 |
| Asking and guessing | more mail/calendar phrasings; models told to say they do not know | v0.2.43 |
| Greeting by name | a "What should I call you?" setting, else the Windows first name | v0.2.45 |
| Start chime | a soft two-note chime replaces the start beep, the same for either voice | v0.2.48 |
| Voice enrolment | learning and testing the owner's voice, after Windows Hello; nobody is refused yet | v0.2.95 |
| New screen at `/next` | preview of the redesigned screen, system fonts only; `/` is still the default | |
| Usage report | counts likely false wakes | |

## Portfolio: what is next

Approved by the owner on 31 December 2026. Publishing wording, reading real mail and merging later stages are still asked for.

| # | Item | Design | State |
|---|---|---|---|
| P.1 | Sync holdings from Upstox or Zerodha; ask before treating a lone symbol as a portfolio word | [plan](design/2026-12-31-upstox-sync-plan.md) | built (Upstox and Zerodha); not yet run live |
| P.2 | CDSL mail of the last year gives companies to follow, asking "watchlist or portfolio?"; no quantities or status from it | [plan](design/2026-12-31-portfolio-tracker-stage3-plan.md), to be rewritten | approved; needs a masked sample mail first |
| P.3 | Price alerts. No broker sync: Google Finance. Broker sync and a daily sign-in to one broker: that broker over MCP, else Google Finance | stage 4 of the portfolio design | approved, not built |
| P.4 | Company announcements and a business news feed (no broker offers news) | stage 5 of the portfolio design | approved, not built |
| P.5 | End-to-end test of all of Friday | to be planned | approved, last |

Groww and Angel One: not feasible for now.

## Priority 0: try what is built with real accounts

The automated tests fake Google and ChatGPT. None of these is confirmed to work for real. No code; an hour of use for 0.1–0.5, and the recordings for 0.6.

| # | Check |
|---|---|
| 0.1 | Choose **My personal computer**, then **Connect Google** (gives the new calendar permission). **Done 29 December** |
| 0.2 | The mail first look: are senders in the right groups? Try Archive, then Undo. **Failed 29 December:** a Hindi question about mail was not recognised (1.2). Groups and Undo not yet checked |
| 0.3 | Set a reminder and see it on the phone. **Failed 29 December** for a Hindi question (1.2). Not yet checked on the phone |
| 0.4 | Sign in with ChatGPT and ask one question by voice |
| 0.5 | Ask "do I have any new emails", with Google connected and not. **Failed 29 December** in Hinglish (1.2). The English and Hindi forms are recognised in code, not yet tried by voice |
| 0.6 | Score Hinglish hearing: record 30–50 short clips with their text in `phase1\tests\e2e\clips\`, then run `tests\e2e\score_hinglish.py`. No result is recorded yet |

## Priority 1: small fixes and requests

| # | Item | Design | State | Size |
|---|---|---|---|---|
| 1.2 | Hindi and Hinglish questions such as "क्या कोई नए emails हैं" or "reminder सेट कर सकती हो" match no command, so the local model says it cannot. **Stage 1 built (v0.2.50):** show mail, calendar, summary, reminders list. **Stage 2 built (v0.2.76):** reminders in other wordings, each asked yes or no before it is kept | [local model actions](design/2026-12-29-local-model-actions-design.md) | stage 1 and stage 2 built | M |
| 1.3 | Check first: "I last checked your mail 40 minutes ago. Shall I check now?" | [check-first](design/2026-12-29-check-first-offer-design.md) | designed, **not approved** | M |
| 1.4 | "Look at my mail again" then Save does not record the account, so a later reconnect runs the first look again | none needed | built (v0.2.90) | S |
| 1.5 | A Claude that is not signed in says "had a problem" instead of saying it is not signed in | none needed | built (v0.2.83) | S |
| 1.6 | The default screen loads Google Fonts on a personal PC; `/next` does not. Ship the fonts or make `/next` the default | plan T4 | open | S |

## Voice: who is speaking

State on **30 December 2026**. **In progress** here means being discussed with the owner: nothing is being coded. The
order among these is not decided. Discussion comes first, then plan and design, design review, and code.

| # | Item | Design | State | Needs |
|---|---|---|---|---|
| V.1 | Friday knows the owner's name | [speaker profiles](design/2026-12-29-speaker-profiles-design.md) stage 1 | **built** (v0.2.51) | |
| V.2 | Measure whether voices separate on this laptop: owner, relatives, TV, Hindi and English | speaker profiles stage 2 | **pending** | |
| V.3 | Owner's voice and Windows Hello before private things (enrolment is built, v0.2.95) | [owner voice](design/2026-12-30-owner-voice-design.md) | enrolment built; the check is **pending** | V.2 |
| V.4 | Recognise relatives and guests, ask a new voice its name, relationships | speaker profiles stage 4 | **pending** | V.3 |
| V.5 | Friday hears its own voice and answers it, again and again. Cause seen in the log: a short sound in a pause between sentences is taken as talk-over, is not treated as echo, and is too short for the voice check | [self-hearing](design/2026-12-30-self-hearing-design.md) | **in progress**: a 0.9 s wait for the speaker (v0.2.59) and echo cancellation (v0.2.60) built; to be tried with the user's voice; step 3 not approved | |
| V.6 | Save Friday's own voice as a voice print that is always ignored. On its own it would probably miss clips under 1 second | needs design; not in the speaker profiles design | **in progress** (discussion) | V.5 |
| V.7 | A personality for each person, including guest | needs design; not in the speaker profiles design | **in progress** (discussion) | V.4 |

## Priority 2: finish the approved calendar and sync work

| # | Item | Design | State | Needs | Size |
|---|---|---|---|---|---|
| 2.1 | Tasks as all-day events in the Friday calendar | [device sync](design/2026-12-29-friday-device-sync-design.md) §7 | approved, not built, unreviewed | 0.3 working | M |
| 2.2 | Sync memory to a second PC (Google Drive or OneDrive, passphrase). Replaces memory step M8 | [device sync](design/2026-12-29-friday-device-sync-design.md) §3–§10 | approved, not built, unreviewed | 2.1 | L |

## Priority 3: memory learns habits

Your first mail rule (remove promotions and social mail, keep LinkedIn comments and requests) does not run by itself:
today you act by button. M5 removes only senders that your habits or your ticks confirm.

| # | Item | Design | State | Needs | Size |
|---|---|---|---|---|---|
| 3.1 | M5: habits become cleanup rules, with a 7-day preview; uses the first look's saved choices | [memory](design/2026-12-29-friday-memory-design.md) §4.6 | approved, not built | 0.2 | M |
| 3.2 | M5b: summaries for 7, 30, 90, 180 and 365 days | memory §4.10 | approved, not built | 3.1 | M |
| 3.3 | M6: calendar linked to people and projects | memory §4.7 | approved, not built | | M |
| 3.4 | M6b: "remember that" after a web search | memory §4.11 | built, not merged | | S |

## Priority 4: needs something from outside

| # | Item | Design | State | Waiting for | Size |
|---|---|---|---|---|---|
| 4.1 | Work PC: calendar, reminders, tasks and mail through classic Outlook | device sync §11 | approved, not built | the company's permission to install Friday and read work mail | L |
| 4.2 | Learn from Chrome searches | [browsing](design/2026-12-29-friday-browsing-learning-design.md) | approved, not built, unreviewed | run the design review first | M |

## Microsoft ecosystem for office: planned next

Not built. The owner (31 December 2026) will plan it next, after a day's break. No work starts before that planning.

| Item | Earlier mention |
|---|---|
| Calendar, reminders, tasks and mail through classic Outlook on a work PC | 4.1; device sync §11 |
| Meeting notes to OneNote | 5.2 |
| OneDrive as a place for sync | 2.2 |

## Priority 5: later

| # | Item | Source | State |
|---|---|---|---|
| 5.1 | M7: suggested types and links; Claude commands for memory | memory design | approved, not built |
| 5.2 | Meeting recording, transcript and notes to OneNote | next-improvements plan, stage 2 | outline, not reviewed |
| 5.3 | A length cap on local replies | `LLD.md` | proposed |
| 5.4 | Better end-of-turn detection than a fixed quiet | `LLD.md` | proposed |
| 5.5 | Capped thinking for research; a delegation tool for the local model | `LLD.md` | proposed |
| 5.6 | Consider a wake-word model (false wakes are already counted) | improvement notes | idea |
| 5.7 | Smaller research model on 8 GB cards; read-only file search for Local | improvement notes | idea |
| 5.8 | Split `server.py` (about 5,300 lines) and `hud/index.html` (about 2,700) | improvement notes | idea |
| 5.9 | Phone app with its own model | [issue 9](https://github.com/maxh8086/friday/issues/9) | parked |
| 5.10 | Let a background task work in a project folder you name (today it runs in Friday's session folder). Needs a design: it edits files | improvement notes, 14 | idea |

## Loose ends

- `drive.file` is used by the quote sheet and the portfolio backup. The Drive API must be enabled in the owner's Google
  Cloud project for the backup.
- The reviews for the device-sync, browsing and ChatGPT designs were never run.
- A public home page and privacy policy are on the `gh-pages` branch. **Update them when Friday starts sending Google
  data anywhere new**, or asks Google for a new permission.

## Design documents

| Document | State |
|---|---|
| [portfolio tracker](design/2026-12-30-portfolio-tracker-design.md) | stages 1–2 built; broker sync and stages 3–5 open |
| [memory, voice, Hindi](design/2026-12-27-memory-voice-hindi.md) | built |
| [memory panel](design/2026-12-30-memory-panel-design.md) | approved, not built, unreviewed |
| [speaker profiles](design/2026-12-29-speaker-profiles-design.md) | approved; stage 1 built (v0.2.51), voice enrolment built (v0.2.95), the rest pending |
| [timing, sounds, one-breath](design/2026-12-28-timing-sounds-one-breath.md) | built |
| [reminders](design/2026-12-28-reminders-design.md) | built |
| [memory](design/2026-12-29-friday-memory-design.md) | M1–M4 built; M6b (save from the recent talk) built, not merged; M5, M6, M7 open; M8 replaced by sync |
| [mail first look](design/2026-12-29-mail-first-look-design.md) | built |
| [ChatGPT engine](design/2026-12-29-friday-chatgpt-engine-design.md) | built, unreviewed |
| [device sync and profiles](design/2026-12-29-friday-device-sync-design.md) | profiles and reminders built; tasks, sync and Outlook open |
| [browsing learning](design/2026-12-29-friday-browsing-learning-design.md) | approved, not built |
| [check first](design/2026-12-29-check-first-offer-design.md) | draft, not approved |
| [local model actions](design/2026-12-29-local-model-actions-design.md) | approved; stage 1 built (v0.2.50), stage 2 not built |
| [next improvements](design/2026-12-28-next-improvements-plan.md) | out of date; stage 1 built apart from local fonts (1.6) |
| [improvement notes](notes/2026-12-28-improvement-notes.md) | out of date; what is still open is listed above |
