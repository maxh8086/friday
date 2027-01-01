# Friday's memory: design and definitions

Date: 2026-12-29. Status: **approved**, with "yes" to D1 to D5 (all steps, in the order of section 9). M1 (v0.2.33), M2 (v0.2.35), M3 (v0.2.37), M4, M6b (v0.2.101), M6 (v0.2.108) and M7 (v0.2.110) are built, and so are M5 (v0.2.115, not yet tried with real mail) and M5b (v0.2.116, not yet tried in a running Friday). Six reviewers checked it and it was revised before approval.

**Built:** M0 to M4 (v0.2.29 to v0.2.37), M6b (v0.2.101), M6 (calendar linked to people and projects, v0.2.108) and M7 (suggestions and Claude's memory command, v0.2.110). M5 (mail cleanup rules, v0.2.115) and M5b (habit summaries, v0.2.116) are built and released too. **Open:** none of the M steps. M8 is replaced by the device-sync design. Checked against the code on 31 December 2026; release versions added from the changelog on 1 January 2027. State and order: [the master plan](../PLAN.md).

## 1. What this is for

Friday should remember what you tell it, learn how you treat your mail, connect what it learns across mail, calendar and chat, and get better without repeating its own mistakes. The memory stays on your laptop, with an encrypted backup to Google Drive.

**Goals**

1. "Remember ...", "forget ..." and questions about what Friday knows work in English, Hinglish and Hindi.
2. Friday notices what you do with mail (read, move to Trash, archive) and proposes rules you can accept or refuse.
3. One person or project is one thing, whether it appears in mail, calendar or chat.
4. Friday finds facts both by word and by meaning.
5. Every fact can say where it came from, and can be removed.
6. Friday can suggest new kinds of things and links, which you approve.

**Not goals**

- Changing Gemma's weights (no training of the model).
- A second device changing the same memory. Drive is for backup and restore.
- Replacing the task list and study log in `data\vault`, or the chat history. The memory sits beside them.
- A server or port that other programs connect to.

## 2. Definitions

**The parts of Friday**

| Term | Meaning |
|---|---|
| **Friday** | This assistant: the program on your laptop. |
| **Gemma** | The model on your laptop that answers in Local mode. |
| **Claude** | The model run by Anthropic. What it reads leaves your laptop. |
| **llama-server** | The program that runs Gemma on your laptop. |
| **HUD** | Friday's screen in the browser. |
| **SQLite** | A small database kept in one file. |
| **FTS5** | SQLite's built-in word search. |
| **sqlite-vec** | An add-on that lets SQLite search by meaning. |
| **EmbeddingGemma** | A small model that turns text into numbers for meaning search. |
| **T10, T11** | The mail and calendar work: T10 reads, T11 cleans up. |

**The memory**

| Term | Meaning |
|---|---|
| **Thing** | Anything Friday knows about: a person, a project, a topic. |
| **Type** | The kind of a thing: Person, Project, and so on. |
| **Link** | A named connection between two things: Ravi *helps with* SVM project. |
| **Fact** | A link, with where it came from and its status. |
| **Source** | Where something came from: you said it, a mail, a calendar event. |
| **Alias** | Another name for the same thing: "friend", "buddy", "दोस्त". |
| **Ontology** | The list of allowed types and links, and which types each link may join. |
| **Core ontology** | The part fixed in code. |
| **Grown ontology** | Types and links added later. Each needs your yes. |
| **Status** | `suggested` (Friday proposes it; never used), `confirmed` (you said it or accepted it), `refused`. |
| **Habit** | A count of what you did with mail from one sender. |
| **Rule** | A habit you confirmed, which Friday may act on. |
| **Open / local-only** | *Open* information may be shown to Claude. *Local-only* never is. |

**Search and use**

| Term | Meaning |
|---|---|
| **Word search** | Finds the same words. |
| **Meaning search** | Finds the same meaning in different words. |
| **Embedding** | A list of numbers standing for a text's meaning. |
| **Memory lookup** | Picking the few facts that belong in the model's prompt. Code does it before every reply. |
| **Command** | A fixed operation on the memory, such as `remember`. Models never write database queries. |
| **MCP** | A standard way to offer commands to an AI app. Used here only for Claude, inside Friday. |

## 3. Four rules

1. **Code decides when. The ontology decides what is allowed. Gemma only fills blanks.**
2. **Friday learns from your words and your actions, never from its own replies.**
3. **Friday says "saved", "removed" or "done" only after the database or Google confirms it.**
4. **When unsure, keep.** A mail is removed only by a rule you confirmed.

## 4. Architecture

```
 voice / typed request                  Gmail + Calendar (T10)
          |                                      |
          v                                      v
   server.handle() ---- commands ----> mail observer (mail_habits.py)
          |               |                      |
          |         kb_commands.py               |
          |               |                      |
          |         kb_store.py <----------------+
          |               |-----> data\memory.db  (SQLite + FTS5 + sqlite-vec)
          v               |
   kb_search.py ----------+----- kb_embed.py (second llama-server, on the processor)
          |
          v                         kb_backup.py ---> encrypted copy ---> Google Drive
   "Known facts" in the prompt ---> Gemma, or Claude (open information only)
```

Only Friday opens the database. All access goes through `kb_store.py`.

### 4.1 Storage

One file, `phase1\data\memory.db` (already ignored by git). Its path is `kb_store.PATH`, so tests use a temporary folder.

| Table | Columns |
|---|---|
| `meta` | key, value (schema version, mail sync position) |
| `thing` | id, type, name, status, private, source_kind, source_ref, created_at |
| `alias` | id, thing_id, text, status, private |
| `link` | id, src, rel, dst, note, status, private, source_kind, source_ref, created_at, ended_at |
| `type_def` | name, kind (`type` or `link`), from_types, to_types, description, status (grown ontology only) |
| `mail_sender` | id, address, name, thing_id |
| `mail_item` | msg_id, sender_id, category, subject, received_at |
| `mail_action` | msg_id, action (`read`, `trash`, `archive`, `restore`, `replied`, `tag`), actor (`you`, `friday`), at |
| `habit` | id, sender_id, category, action, seen, matched, status (`counting`, `suggested`, `confirmed`, `refused`, `paused`) |
| `search_text` | FTS5 rows for things, aliases, facts and subjects, each with `private` |
| `search_vec` | 256 numbers per row, each with `private` |

`source_kind` is `said`, `mail`, `calendar` or `web`. `private` marks local-only rows. A changed fact is not overwritten: the old link gets `ended_at` and a new one is added.

**Hindi:** word search must be created with `tokenize="unicode61 categories 'L* N* Co M*'"`. Tried on this PC (SQLite 3.53.1): the default setting breaks Hindi words into single letters. A test will hold this.

### 4.2 Ontology

**Core types:** Person, Organisation, Project, Topic, Task, Preference, Correction, Event. A mail sender is a Person or an Organisation. "You" is one Person.

| Core link | From → to |
|---|---|
| `works_on` | Person → Project |
| `helps_with` | Person → Project, Task, Topic |
| `member_of` | Person → Organisation |
| `likes`, `dislikes` | Person → Topic, Person, Organisation |
| `about` | Project, Task, Event, Preference → Topic, Project |
| `attends` | Person → Event |
| `corrects` | Correction → any |

**A fact is your own words.** The sentence you said is stored as it is, and that is what Friday reads back and hands to the model. Subject, link and object are only used to find it.

**The template.** To understand "remember ..." Friday asks Gemma to answer in exactly this shape. llama-server's JSON schema option restricts the types and links to the allowed list. Tried on this PC with your Gemma model: 8 of 8 sentences in English, Hinglish and Hindi fitted, taking 2 to 20 seconds. Forced to choose a link, it twisted facts that are not links ("my exam is in March" became "You attends exam"), so the list also has `note`, meaning a plain note about something; with it, all four such sentences were marked as notes.

```json
{"subject": {"name": "Ravi", "type": "Person", "other_names": ["रवि"]},
 "link": "helps_with",
 "object": {"name": "SVM project", "type": "Project", "other_names": []},
 "new_type_suggestion": null}
```

If the answer does not fit, nothing is saved and Friday asks you to say it again. Names are matched ignoring capitals, then by aliases.

**Growing the ontology**

1. Gemma may fill `new_type_suggestion` with a name and a one-line description.
2. Code looks for an existing type with the same name or a close meaning. If there is one, it is used.
3. Otherwise it is stored as `suggested`, and you accept or refuse it. Nothing is ever added without your yes.
4. Friday raises at most one suggestion a day.

### 4.3 Commands

| Command | You say | Confirmation |
|---|---|---|
| `remember` | "Remember that Ravi is helping with SVM" / "याद रखो कि ..." | reads back what was saved |
| `forget` | "Forget that about Ravi" | asks yes or no first |
| `correct` | "That's wrong, Priya is helping me with SVM" (the whole sentence) | reads back old and new |
| `ask_memory` | "What do you know about Ravi?" | none |
| `why` | "How do you know that?" | none |
| `suggestions` | "What did you want to ask me?" | your yes or no |

- Phrases are matched by code in `kb_commands.py`, as reminders are. It runs in `server.handle()` after reminders and before the instant answers (`router.route`).
- "Remember **to** ..." and "remind me ..." stay with tasks and reminders.
- A yes-or-no question expires after 2 minutes and is asked the way the web search question is today.
- The Local model's instructions now say it cannot change anything and that nothing is kept in "any memory". M1 rewords them: the model still changes nothing itself; the app handles these commands.

### 4.4 Memory lookup

Before every reply, code does this:

1. Find things named in the request, by name or alias.
2. Run word search and meaning search, 10 results each. For Claude, local-only rows are excluded **inside both searches**.
3. Merge the two lists by rank.
4. Add the direct links of each named thing.
5. Keep confirmed, current facts.
6. Add at most about 600 tokens under "Known facts", after the task notes and before the chat history. If nothing is relevant, add nothing.

It does not depend on Gemma choosing to use a tool.

### 4.5 Meaning search

- **Model:** [EmbeddingGemma 300M](https://ai.google.dev/gemma/docs/embeddinggemma/model_card): over 100 languages; its authors report under 200 MB of memory. Its Hindi quality on your sentences is **not tested**.
- **Where:** a second llama-server on the processor, port 11435, which Friday starts when first needed and stops when it quits. Your main llama-server holds one model at a time and would unload Gemma.
- **Numbers:** the first 256 of 768, scaled back to length 1, with the query and document prefixes from the model's card.
- **If it is down:** word search alone. A reply is never held up.

### 4.6 Learning from mail

**What is seen.** At each sync (on a mail request, and once a day) Friday reads what changed from Gmail's history list, using read requests only. Removing `UNREAD` means read, adding `TRASH` means deleted, removing `INBOX` means archived, removing `TRASH` means restored. A reply from you counts as `replied`. If Gmail no longer has the history (usually after a week or more), Friday compares the mails it knows and marks the gap. Gmail's categories (primary, social, promotions, updates, forums, spam) come from its labels.

**What is ignored.** Friday's own actions, which it records before calling Google, so it never learns from itself. Bulk changes such as "mark all as read" (more than 20 mails in the same minute).

**Limit found while building M2:** Gmail's history gives no time for a change. A change is treated as bulk when more than 20 mails change in one history entry, or since a check less than 10 minutes before; a bulk change between two checks further apart is counted. Only mail is counted so far, not meetings or what you ask about (those wait for M5b and M6).

**From habit to rule**

1. A habit needs at least 10 mails from one sender in one category, over at least 7 days, with 90% moved to Trash or 90% archived.
2. Friday asks: "You have deleted 19 of 20 of these. Clean them up automatically?"
3. If you say yes, the first 7 days show a preview before anything moves.
4. Delete means Gmail's Trash. Nothing is permanently deleted. Today's cleanup can be undone.
5. If you restore a mail a rule removed, the rule pauses and Friday asks.

**Kept, whatever the counts say**

- Anything outside the promotions and social categories.
- Job offers, comments, connection requests and invitations, matched by fixed subject and sender patterns.
- Mail from anyone you have replied to.
- A sender you ticked on the first-look screen ([mail first look](2026-12-29-mail-first-look-design.md)): your explicit exception, saved as a rule you confirmed.

**Gemma never decides that a mail may be removed.** A rule names a sender address; code applies it.

**As built (M5).** Rules move mail only while Settings "Clean up mail by my rules" is on (off by default), only inbox mail that arrived since the rule started, and only after 7 days with the preview seen once. Saved tag choices are not rules. A sender you have ever written to is skipped. "noreply" in an address does not count as a reply or a comment. Each category is its own rule: a promotions rule moves only promotions mail and a social rule only social mail, each with its own action, restore, Stop and question. A first-look choice ("any") covers each category that has no row of its own for that action. Rules are stored per sender, category and action (`mail_rule_cat`); `mail_moved` records the category of the rule that moved each mail. The panel that shows rules and senders needs the owner: an open private-items gate, a spoken request whose own voice is the owner (this opens the panel's buttons for 300 seconds, and does not open private items), or a Windows Hello check. A shared computer never prompts.

### 4.7 Calendar and chat

- A calendar event becomes an `Event` with `attends` links. People are matched by mail address; a match by name alone is a suggestion. These rows are local-only.
- "Remember ..." is saved at once. Anything Friday merely notices in chat is a suggestion.
- Friday's replies are never a source.

### 4.8 Claude

The same commands are offered through `create_sdk_mcp_server` (in the installed SDK, 0.2.205), inside Friday, added to the options in `brain.py`. Only `ask_memory` is on by default, and it returns open information only. `remember` and `forget` still go through your own words and Friday's confirmation.

### 4.9 Backup to Google Drive

- Once a day, if something changed: SQLite's backup function makes a copy, Friday encrypts it and uploads it. The live file is never synced.
- **Encryption:** AES-GCM; key made from your passphrase with scrypt (n = 2^15, r = 8, p = 1); a random salt and a fresh nonce stored at the start of each file. So that the daily backup can run by itself, the passphrase is kept on this PC protected by Windows.
- **Permission:** `drive.file`, which shows Friday only files it created. T10's sign-in already asks for it.
- The last 7 copies are kept.
- **Restore:** a button. It asks for the passphrase, closes the database, keeps the old file as `memory.db.old`, puts the backup in place and reopens it.
- **If you lose the passphrase, the backup cannot be opened.** On a new laptop only the passphrase works.
- If the Google sign-in expires, backup stops and Friday says so.

### 4.10 Habit summaries (added after approval, at your request)

Friday keeps a summary of your habits for each of five periods: **7 days, 30 days, 90 days, 6 months and 1 year**.

- **What is in one:** how you handled mail (read, moved to Trash, archived, by sender and category), meetings (how many, with whom), and the people, projects and topics you asked about most. Each is compared with the period before it, where there is one.
- **Where the numbers come from:** a `daily_count` table (day, what was counted, which thing or sender, count), filled from your actions and your requests. Never from Friday's replies.
- **Code writes the summary** from the counts. Gemma may only reword it and never adds a fact. Each period is counted from the daily numbers, not from a shorter summary, so errors do not pile up.
- **When:** recomputed once a day. The latest one for each period is kept in a `summary` table, with one saved copy per month so you can compare over time.
- **How long:** daily counts are kept 13 months. They hold no mail subjects, so the 90-day limit on subjects still applies.
- **A period is shown as incomplete** until there is that much data: the 1-year summary is only full after a year of use.
- **Privacy:** summaries that include mail or calendar are local-only.
- **You ask:** "What did I do this week?" / "पिछले 30 दिन की आदतें बताओ".

Counting starts with M2; the summaries are step M5b.

**As built (M5b).** Code writes every sentence; Gemma does not reword them. "Asked about" counts a typed or spoken request that names a person, project or topic you have, once per request, never a secret, portfolio or medicine request, and only from M5b on. You ask for one of the five periods; the answer needs the same unlock as private facts.

### 4.11 Web search results (added after approval, at your request)

- Friday keeps speaking a short answer from a search, with the sources on screen, as it does now. Nothing from it is saved by itself.
- **To keep it,** you say "remember that" or "इसे याद रखो" after the answer. Friday reads back what it will save and saves it only after your yes.
- It is saved with `source_kind = web`, the page addresses and the date. When used later, Friday says where it came from and how old it is, because search results change and can be wrong.
- What came from the web is open information, so Claude may see it.
- A search result never changes a fact you told Friday.

## 5. When something fails

| Failure | Result |
|---|---|
| Database cannot be opened | Friday answers without memory, says so once, keeps the damaged file, offers the last backup |
| Embedding model down | word search only |
| Gemma's answer does not fit the template | nothing saved; Friday asks you to say it again |
| Sync fails | tried again next time; nothing is removed on guesswork |
| Backup fails | shown on the settings screen |

## 6. Privacy

This design **changes a promise** the mail work makes today: the settings screen and `mail.py` say what is read is never saved or sent to a model. M2 changes that wording. It needs your answer to question D1.

| Information | Saved in memory.db | Models on your laptop | Claude (Anthropic) |
|---|---|---|---|
| Things and facts you told Friday | yes | yes | yes |
| Mail sender and subject | yes; subject for 90 days | yes | **never** |
| Mail body | **never** | **never** | **never** |
| Calendar title and attendees | yes | yes | **never** |
| Habits and rules | yes | yes | **never** |
| Tag names you use (read by the first look) | yes | yes | **never** |
| Choices saved on the first-look screen | yes | yes | **never** |

- Everything that came from mail or calendar is local-only: names, facts, search text and numbers, even after you confirm it. If you then say the same thing yourself, that new fact is open.
- The first look keeps tag names and the choices you save on its screen. When you confirm a Tag button, Friday can add your own tags to mail; it never creates, renames or deletes a tag.
- `forget` removes the fact, its search text and its numbers. Old backups still hold it until they are among the 7 no longer kept.
- `memory.db` is not encrypted on the laptop. The Google sign-in stays encrypted, as T10 does it.
- The code repository is public: tests and documents use made-up data only.

## 7. What it costs

| When | Extra work |
|---|---|
| Every reply | one embedding of your request on the processor, one database search; no extra Gemma call |
| Each "remember" or "correct" | one Gemma call, one or two embeddings |
| Each sync | one history request, plus one small request per new mail |
| Each day | one backup upload, if something changed |

Time added per reply is **not measured yet**. The target is under 300 ms; M3 measures it on this PC before it is accepted.

## 8. How we know it works

Test cases with made-up data, in `phase1\tests\kb_cases.json`, at least 20 each in English, Hinglish and Hindi.

| Measure | Target | Step |
|---|---|---|
| Right fact among the top 5, by word search | 70% | M1 |
| "Saved" or "removed" claimed when nothing changed | 0 | M1 |
| Friday's own actions counted as yours | 0 | M2 |
| Right fact among the top 5, word and meaning search | 90% | M3 |
| Added time per reply | under 300 ms | M3 |
| Kept mail removed by a rule | 0 | M5 |
| Local-only information reaching Claude | 0 | M7 |
| Backup restores to the same facts | yes | M8 |

Each real mistake you report becomes a new test.

## 9. Build order

One pull request per step, tested and merged before the next. Versions are taken at build time.

| Step | What you get | Main files (`phase1\`) | Must not change | State |
|---|---|---|---|---|
| M0 | Read today's mail and calendar (T10, built in v0.2.29) | `google_auth.py`, `mail.py`, `calendar_read.py` | no mail changed | v0.2.29 |
| M1 | Remember, forget, correct, why, find by word | new `kb_store.py`, `kb_ontology.py`, `kb_commands.py`, `kb_search.py`; `server.py`, `local_chat.py`, `hindi.py`, `tests\conftest.py` | tasks, study files, chat history | v0.2.33 |
| M2 | Friday counts what you do with mail | new `mail_habits.py`; `mail.py`, `hud\index.html` | read requests only; no rules yet | v0.2.35 |
| M3 | Meaning search | new `kb_embed.py`; `kb_search.py`, `requirements.txt` | Gemma stays loaded | v0.2.37 |
| M4 | Archive, Trash with preview, undo, daily summary (T11) | `mail.py`, new `daily.py`, `google_auth.py` | nothing permanently deleted | v0.2.32 |
| M5 | Habits become rules | `mail_rules.py`, `kb_store.py`, `server.py`, HUD | the kept list in 4.6 | v0.2.115 (plan 3.1); not tried with real mail |
| M5b | Habit summaries for 7, 30, 90, 180 and 365 days (4.10) | new `kb_summaries.py`; `kb_store.py`, `server.py` | numbers come from your actions only | v0.2.116 (plan 3.2); not tried in a running Friday |
| M6 | Calendar linked to people and projects | `calendar_read.py`, `kb_calendar.py`, `kb_store.py` | Friday's replies are not a source | v0.2.108 (plan 3.3) |
| M6b | "Remember that" after a web search (4.11) | `kb_commands.py`, `server.py` | nothing saved without your yes | v0.2.101 |
| M7 | Suggested types and links; Claude commands | `kb_ontology.py`, new `kb_mcp.py`, `brain.py` | core ontology | v0.2.110 (plan 5.1) |
| M8 | Drive backup and restore (**replaced by the device-sync design**) | new `kb_backup.py`; HUD, `requirements.txt` | live file never uploaded | replaced (plan 2.2) |

M2 comes early so your habits start being counted while the rest is built.

Acceptance for every step, from `phase1\`: `.venv\Scripts\python.exe -m pytest tests -q -p no:cacheprovider`, plus that step's rows in section 8. Tests use temporary folders for the database and for `data\vault`.

**A smaller first version**, if you prefer: M1, M2, M3 and M8, then decide on the rest after using it for two weeks.

## 10. New things to install

- `sqlite-vec`, a fixed version (M3).
- The EmbeddingGemma model file, a few hundred MB (M3).
- `cryptography` is already on the PC through another package; M8 lists it with a fixed version.

You are told before anything is downloaded.

## 11. Questions for you

| # | Question | Proposed |
|---|---|---|
| D1 | May the models on this laptop read mail **sender and subject** (never the body), and may Friday save them? | yes |
| D2 | Keep mail subjects for 90 days so you can search them? | yes |
| D3 | A habit needs 10 mails, 7 days, 90%? | yes |
| D4 | Protect the backup with a passphrase only you know? | yes |
| D5 | Build all steps in this order, or the smaller first version? | all steps |

## 12. Risks

- A small model may split a "remember" sentence wrongly. The read-back lets you correct it.
- Actions you take in Gmail while the history has expired are only partly seen.
- "Read" can mean opened by mistake, so no rule is built on it.
- A Google app left in "testing" status may need signing in again often, which also pauses mail learning and backup.
- The kept list relies on patterns; an unusual job offer in the promotions category could miss them. The preview and Trash's 30 days are the safety net.
- SQLite gets awkward for long chains of links. All access goes through `kb_store.py`, so a graph database can replace it later.
