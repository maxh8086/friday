# Friday: master plan

One list of everything planned, its state, and the order to build it in. Checked against the code, `CHANGELOG.md`, the
merged pull requests and the design documents on **31 December 2026**, at v0.2.101. The same day, the local turn log and data were checked for signs of real use, and Google Drive was asked once, read-only.
Where this file and a design disagree about **state**, this file is right; for **how** something works, the design is.

The priorities and order below are **proposed**; the owner has not confirmed them.

## Starting a new session

Say: *"Read `docs/PLAN.md` and start item N."* Then:

1. Read that item's design, if it has one. If it says "needs design", write one and get it approved before code.
2. Tests first. One change, one branch and pull request, with a note in `changelog.d\` (CI assigns the version).
3. In the same pull request, **before it is merged**, update this file, the status line at the top of the item's design
   and the boxes in its plan.

Test command, from `phase1\`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`

## Built

| Area | What | Since |
|---|---|---|
| Voice | wake name, Talk, voice lock, talk-over | v0.2.0 to v0.2.27 |
| Voice | listening sounds, one-breath commands, turn log | v0.2.9 to v0.2.11 |
| Voice | replies spoken while written (Local and Claude); quiet-wait setting | v0.2.19 to v0.2.22 |
| Voice | a soft two-note start chime | v0.2.48 |
| Voice | a wait for the speaker and echo cancellation, so Friday hears herself less | v0.2.59 to v0.2.66 |
| Voice | a short "yes" from another voice does not answer an open question | v0.2.68 |
| Voice | "mute yourself"; "wait" or "ruko" pauses a reply, then she carries on | v0.2.98 |
| Voice | learning and testing the owner's voice, after Windows Hello; nobody is refused yet | v0.2.95 |
| Voice | script that measures whether voices separate | v0.2.82 |
| Engines | Local (llama-server, the default) and Claude; ChatGPT | v0.2.0, v0.2.8; ChatGPT v0.2.38 |
| Engines | with Claude or ChatGPT selected, the local model answers first; the cloud only after a yes (`ask_claude`) | v0.2.98 |
| Chat | conversations kept on the PC, history recall, Hindi and Hinglish | v0.2.0 |
| Commands | web search with consent, research, "ask Claude" | v0.2.0 |
| Commands | reminders and timers; every new reminder is confirmed, in other wordings too | v0.2.25, v0.2.76 |
| Commands | the local model picks the action when no fixed phrase matches | v0.2.50, v0.2.76 |
| App | tray icon and Ctrl+Space; CI tests, release tags, restart after a crash; version assigned after merge | v0.2.26, v0.2.13, v0.2.93 |
| Security | `/ws` needs its origin and a per-run key; chat loads no Claude settings; request log expires | v0.2.12 to v0.2.17 |
| Mail and calendar | read today; mail table, Trash, Archive, Read with Undo, daily summary | v0.2.29 to v0.2.32 |
| Mail | first look at the last 30 days | v0.2.40 |
| Mail | today's mail by group, spoken actions with a yes or no, Skip | v0.2.53 |
| Mail | "explain X's mail" on the local model, nothing kept | v0.2.55 |
| Mail | "read the second one" and other references to the mail on screen; mail beside the chat | v0.2.63, v0.2.72 |
| Private items | unlock and lock with Windows Hello; private turns hidden from engines | v0.2.57 |
| Memory | remember, forget, correct (M1); mail counting (M2); meaning search (M3); mail actions (M4) | v0.2.32 to v0.2.37 |
| Memory | "remember that": read back with its source, kept only after a yes (M6b) | v0.2.101 |
| Calendar | reminders copied to a Google calendar named Friday | v0.2.41 |
| Profiles | Work or Personal computer: a work PC has Claude, ChatGPT and Google off | v0.2.42 |
| Answers | models told to say they do not know; Friday knows your name | v0.2.43, v0.2.45, v0.2.51 |
| Notes | lecture notes from a picture, on the local model, searchable later | v0.2.77 |
| Portfolio | prices from a Google Sheet; holdings, levels, watches, questions, Drive backup; new companies through the sheet | v0.2.64 to v0.2.99 |
| Portfolio | holdings sync from Upstox and Zerodha | v0.2.100 |
| Screen | preview of the redesigned screen at `/next`, system fonts only; `/` is still the default | v0.2.75 to v0.2.94 |

Item numbers that are finished and no longer listed below: 1.2 (v0.2.50, v0.2.76), 1.4 (v0.2.90), 1.5 (v0.2.83),
3.4 (v0.2.101), P.1 (v0.2.100), V.1 (v0.2.51).

## Open, in order

"Needs from the owner" is what cannot be done without you. Work nothing waits on can be taken in any order.

### First: try what is built (no code)

The automated tests fake Google, the brokers, the microphone and the models, so a check stays open until it has been seen to work for real.

| # | Check | State | Depends on | Needs from the owner |
|---|---|---|---|---|
| 0.1 | Choose **My personal computer**, then **Connect Google** | **done** 29 December; kept here because 0.2, 0.3 and 0.5 build on it | | |
| 0.2 | The mail first look: senders in the right groups? Try Archive, then Undo | failed 29 December on a Hindi question (fixed in v0.2.50); mail counting is working; groups and Undo not checked | 0.1 | 15 minutes with your mail |
| 0.3 | Set a reminder and see it on the phone | Hindi question failed 29 December (fixed in v0.2.50, v0.2.76); no reminder has been stored since, phone not checked | 0.1 | your phone |
| 0.4 | Sign in with ChatGPT and ask one question by voice | not done: no ChatGPT call is in the usage log | | your ChatGPT sign-in |
| 0.5 | "Do I have any new emails", Google connected and not | Google connected: **works** by voice in Hinglish (turn log, 29 and 30 December). Not connected: not tried | 0.1 | say it |
| 0.6 | Hinglish and Hindi hearing: record 30 to 50 clips in `phase1\tests\e2e\clips\` and run `tests\e2e\score_hinglish.py`; also the 20-sentence pass mark of the [voice lock and Hindi design](design/2026-12-27-memory-voice-hindi.md) | no result recorded | | record the clips |
| 0.7 | Sync Upstox and Zerodha for real | not run: no broker holdings are stored | | your broker sign-ins |
| 0.8 | Enable the Drive API in your Google Cloud project, then one portfolio backup and restore | **the Drive API is off** (asked 31 December), so no backup can have been made | | enable it in the Cloud console |
| 0.9 | "Remember that" by voice after a web search | not done: nothing is saved in memory | | say it |

### Then: decisions and builds

| # | Item | Design | State | Depends on | Needs from the owner | Size |
|---|---|---|---|---|---|---|
| 4.1 | Microsoft office: calendar, reminders, tasks and mail through classic Outlook on a work PC. The owner plans this **next** (31 December); no work starts before that planning. Also covers where OneNote (5.2) and OneDrive (2.2) fit | [device sync](design/2026-12-29-friday-device-sync-design.md) §11 | approved, not built | the planning | the planning; the company's permission to install Friday and read work mail | L |
| P.2 | CDSL mail of the last year gives companies to follow, asking "watchlist or portfolio?"; no quantities or status from it | [plan](design/2026-12-31-portfolio-tracker-stage3-plan.md), to be rewritten | approved, not built | | a masked sample mail | M |
| P.3 | Price alerts. No broker sync: Google Finance. Broker sync and a daily sign-in to one broker: that broker over MCP, else Google Finance. Today a watch is only stored, and Friday says that alerts are not built | [portfolio design](design/2026-12-30-portfolio-tracker-design.md) stage 4 | approved, not built | | a yes before it is built and merged | M |
| P.4 | Company announcements and a business news feed (no broker offers news) | portfolio design stage 5 | approved, not built | P.3 (announcing) | which feeds | M |
| V.2 | Measure whether voices separate on this laptop: owner, relatives, TV, Hindi and English | [speaker profiles](design/2026-12-29-speaker-profiles-design.md) stage 2; [plan](superpowers/plans/2026-12-30-voice-measurement.md) | partly done: the owner is scored and enrolled (31 December), and ordinary requests are now scored; "test my voice" and other people and TV are not, thresholds not set | | a second person and the TV; approve the thresholds | S |
| V.8 | Tune the voice lock on real recordings (0.30 and 0.50 are the starting values) | [voice lock design](design/2026-12-27-memory-voice-hindi.md) §5 | not done | V.2 (same sitting) | recordings; approve the values | S |
| V.5 | Friday hears her own voice and answers it. Cause seen in the log: a short sound in a pause between sentences is taken as talk-over, is not treated as echo, and is too short for the voice check | [self-hearing](design/2026-12-30-self-hearing-design.md) | steps 1 and 2 built (v0.2.59, v0.2.60); pass mark not run. The log of 31 December shows the echo reduction often under the 12 dB step 2 needs; step 3 not approved | | try it with your voice; approve step 3 or not | S |
| V.3 | Owner's voice and Windows Hello before private things | [owner voice](design/2026-12-30-owner-voice-design.md) | enrolled; the check is not built | V.2 | 30 ordinary requests (under way) | M |
| V.4 | Recognise relatives and guests, ask a new voice its name, relationships | speaker profiles stage 4 | not built; later changes to it are not reviewed | V.3 | review the changes of 30 December | L |
| V.6 | Save Friday's own voice as a voice print that is always ignored. On its own it would probably miss clips under 1 second | needs design | discussion | V.5 | discuss | S |
| V.7 | A personality for each person, including guest | needs design | discussion | V.4 | discuss | M |
| 1.6 | The `/` screen loads Google Fonts on a personal PC. Ship the fonts, or do 6.2 | [next improvements](design/2026-12-28-next-improvements-plan.md) T4 | open | | choose | S |
| 6.2 | Make the new screen the default: parity check, then `/` serves it and `/classic` the old | [HUD redesign](design/2026-12-30-hud-redesign-design.md) step 6 | `/next` exists; `/` unchanged, there is no `/classic` | | a look at `/next`; yes to swap | M |
| 2.1 | Tasks as all-day events in the Friday calendar | device sync §7 | approved, not built, unreviewed | 0.3 | | M |
| 2.2 | Sync memory to a second PC (Google Drive or OneDrive, passphrase). Replaces memory step M8 | device sync §3 to §10 | approved, not built, unreviewed | 2.1 | a second PC | L |
| 3.1 | M5: habits become cleanup rules, with a 7-day preview; uses the first look's saved choices. Until then your own rule (remove promotions and social mail, keep LinkedIn comments and requests) runs only by button | [memory](design/2026-12-29-friday-memory-design.md) §4.6 | built, not yet released; not tried with real mail | 0.2 | do 0.2 first, then turn it on after the previews | M |
| 3.2 | M5b: summaries for 7, 30, 90, 180 and 365 days. Daily counts are already written | memory §4.10 | approved, not built | 3.1 | | M |
| 3.3 | M6: calendar linked to people and projects | memory §4.7 | built, not yet released | | | M |
| 5.1 | M7: suggested types and links; Claude commands for memory | memory §4.2, §4.8 | built, not yet released | | | M |
| 1.3 | Check first: "I last checked your mail 40 minutes ago. Shall I check now?" | [check first](design/2026-12-29-check-first-offer-design.md) | **approved** 31 December, not built; the draft is unreviewed | | | M |
| 4.2 | Learn from Chrome searches | [browsing](design/2026-12-29-friday-browsing-learning-design.md) | approved, not built, unreviewed | a design review | a yes to run the review | M |
| 6.1 | Memory panel: see on screen what Friday remembers | [memory panel](design/2026-12-30-memory-panel-design.md) | approved, not built, unreviewed | best after 6.2 | | S |
| 6.3 | Encrypt private items (only if chosen); save facts from a mail that was read | [explain one mail](design/2026-12-29-mail-explain-design.md) stages 3 and 4 | **not now** (the owner, 31 December) | | | M |
| 6.4 | Medicine reminders, weekly summary, screen-time and habit nudges | [wellbeing](design/2026-12-30-wellbeing-design.md) | stage 1 (medicines per person, follow-up and records) **approved** 31 December, not built, unreviewed; stages 2 to 4 not approved | | the open question in it; approval of stages 2 to 4 | L |
| 6.6 | Keep the mail list after a request Friday treats as chat, so "explain it" still works | needs none | **approved** 31 December, not built | | | S |
| 5.2 | Meeting recording, transcript and notes to OneNote | next improvements, stage 2; [later-phase notes](notes/2026-12-30-later-phase-discussion.md) | outline, not reviewed | 4.1 planning | a design approval | L |
| 5.3 | A length cap on local chat replies | [low-level notes](../LLD.md) | not to be built: Friday has no length limit on answers, by a rule with its own test (`tests/test_reply_length.py`) | | nothing, unless you want to change that rule | S |
| 5.4 | Better end-of-turn detection than a fixed quiet | low-level notes | proposed | | | M |
| 5.5 | Capped thinking for research | low-level notes | proposed | | | S |
| 5.6 | Consider a wake-word model (false wakes are already counted) | [improvement notes](notes/2026-12-28-improvement-notes.md) 11 | idea | | a few days of turn log | M |
| 5.7 | Smaller research model on 8 GB cards; read-only file search for Local | improvement notes 12, 15 | idea | | | M |
| 5.8 | Split `server.py` (about 5,500 lines) and `hud/index.html` (about 2,700) | improvement notes 25 | idea | 6.2 (the old page may go) | | L |
| 5.9 | Phone app with its own model | [issue 9](https://github.com/maxh8086/friday/issues/9) | parked | | the phone | L |
| 5.10 | Let a background task work in a project folder you name (today it runs in Friday's session folder). It edits files | improvement notes 14 | idea, needs design | | | M |
| 6.5 | Other laptops and Mac, lectures, knowledge graph, domain packs, daily assistant | [later-phase notes](notes/2026-12-30-later-phase-discussion.md) | discussion only; starts after this plan | the rows above | choose an order | L |
| P.5 | End-to-end test of all of Friday | to be planned | approved, **last** | the approved rows above | | L |

Groww and Angel One broker sync: not feasible for now.

## Gaps in built features

Found on 31 December by checking what earlier sessions reported against the code. Not reproduced by running Friday; none
is approved for work yet.

| # | Gap | Where |
|---|---|---|
| G.1 | "New conversation", "enrol my voice", "test my voice" and "test this voice" work only with the exact phrase: the local model has no tool for them | `intent.py` |
| G.2 | If a local reply was fully written before you pause it and ask something else, the history keeps the whole reply, then the spoken part again | `local_chat.py` `_finish`, `server.py` `_keep_interrupted` |
| G.3 | A portfolio restore checks the shape of holdings, levels and watches, but not the company list or account contents, or that numbers are finite and positive | `portfolio_store.py` `_check` |

## Loose ends

- The design reviews for device sync, browsing learning and the ChatGPT engine were never run; the memory panel, HUD
  redesign, self-hearing and short-yes designs are also unreviewed.
- `drive.file` is used by the quote sheet and the portfolio backup (item 0.8).
- A public home page and privacy policy are on the `gh-pages` branch. **Update them when Friday starts sending Google
  data anywhere new**, or asks Google for a new permission.

## Documents

| Document | State |
|---|---|
| [memory, voice lock, Hindi](design/2026-12-27-memory-voice-hindi.md) | built v0.2.0; open 0.6, V.8 |
| [reminders](design/2026-12-28-reminders-design.md) | built v0.2.25 |
| [timing, sounds, one-breath](design/2026-12-28-timing-sounds-one-breath.md) | built v0.2.9 to v0.2.11 |
| [next improvements](design/2026-12-28-next-improvements-plan.md) | kept for history; open 1.6, 5.2 |
| [improvement notes](notes/2026-12-28-improvement-notes.md) | kept for history; open 5.6 to 5.8, 5.10 |
| [check first](design/2026-12-29-check-first-offer-design.md) | approved, not built (1.3) |
| [browsing learning](design/2026-12-29-friday-browsing-learning-design.md) | approved, not built (4.2) |
| [ChatGPT engine](design/2026-12-29-friday-chatgpt-engine-design.md) | built v0.2.38, unreviewed |
| [device sync and profiles](design/2026-12-29-friday-device-sync-design.md) | profiles and calendar reminders built; open 2.1, 2.2, 4.1 |
| [memory](design/2026-12-29-friday-memory-design.md) | M0 to M4, M6, M6b and M7 built; open 3.1 and 3.2 |
| [local model actions](design/2026-12-29-local-model-actions-design.md) | built v0.2.50, v0.2.76 |
| [explain one mail](design/2026-12-29-mail-explain-design.md) | stages 1, 1b, 2 built (v0.2.53 to v0.2.57); 3 and 4 put off (6.3) |
| [mail first look](design/2026-12-29-mail-first-look-design.md) | built v0.2.40 |
| [owner's name plan](design/2026-12-29-owner-name-stage1-plan.md) | built v0.2.51 |
| [speaker profiles](design/2026-12-29-speaker-profiles-design.md) | stage 1 and owner enrolment built; open V.2, V.4 |
| [HUD redesign](design/2026-12-30-hud-redesign-design.md), [drawing](design/2026-12-30-hud-final.html) | `/next` built v0.2.75; swap open (6.2) |
| [mail follow-ups](design/2026-12-30-mail-follow-ups-design.md) | built v0.2.63 |
| [memory panel](design/2026-12-30-memory-panel-design.md) | approved, not built (6.1) |
| [owner voice](design/2026-12-30-owner-voice-design.md) | stage 3a code built v0.2.95; open V.2, V.3 |
| [picked reminders plan](design/2026-12-30-picked-reminders-plan.md) | built v0.2.76 |
| [portfolio privacy wording](design/2026-12-30-portfolio-privacy-wording.md) | published on `gh-pages` |
| [portfolio concepts brief](design/2026-12-30-portfolio-tracker-concepts-brief.md) | kept for history |
| [portfolio tracker](design/2026-12-30-portfolio-tracker-design.md) | stages 0 to 2 and broker sync built; open P.2 to P.4 |
| [portfolio stage 1 plan](design/2026-12-30-portfolio-tracker-stage1-plan.md) | built v0.2.64 |
| [self-hearing](design/2026-12-30-self-hearing-design.md) | steps 1 and 2 built; open V.5 |
| [short yes](design/2026-12-30-short-yes-design.md) | built v0.2.68 |
| [wellbeing](design/2026-12-30-wellbeing-design.md) | stage 1 approved, not built (6.4) |
| [broker holdings](design/2026-12-31-broker-holdings-design.md) | built v0.2.100; open 0.7 |
| [sheet lookup](design/2026-12-31-portfolio-sheet-lookup-design.md) | built v0.2.99 |
| [portfolio stage 2 plan](design/2026-12-31-portfolio-tracker-stage2-plan.md) | built v0.2.99 (BSE list dropped); open 0.8 |
| [portfolio stage 3 plan](design/2026-12-31-portfolio-tracker-stage3-plan.md) | not built; to be rewritten (P.2) |
| [remember that plan](design/2026-12-31-remember-web-answer-plan.md) | built v0.2.101 |
| [broker sync plan](design/2026-12-31-upstox-sync-plan.md) | built v0.2.100 |
| [voice measurement plan](superpowers/plans/2026-12-30-voice-measurement.md) | script built v0.2.82; measuring partly done (V.2) |
| [voice enrolment plan](superpowers/plans/2026-12-30-voice-enrolment.md) | built v0.2.95; owner steps open (V.2) |
| [release on merge](superpowers/specs/2026-12-30-release-on-merge-design.md) | built v0.2.93 |
| [later-phase discussion](notes/2026-12-30-later-phase-discussion.md) | discussion only (6.5) |
| [low-level notes](../LLD.md) | reference; ideas are 5.3 to 5.5 |

Outside `docs`: [the app guide](../phase1/README.md) (how to install and run) and the [project README](../README.md).
