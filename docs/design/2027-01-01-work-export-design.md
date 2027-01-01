# Taking your own notes from the work PC to the personal PC (design)

Status: **approved 1 January 2027, unreviewed** (the EGM review has not been run). Nothing is built. Build after memory
sync (plan 2.2) is merged.

## 1. What this is for

What you learn while working should stay with you: your study log, roadmap, job search, preferences, and what you know
about people. Official information stays on the work PC. You press a button on the work PC, check what will leave, move
one file yourself, and import it on the personal PC.

**Not goals:** moving mail or calendar data, company or project information, two-way or automatic transfer, sending the
file anywhere.

This is the one exception to "nothing crosses between profiles" in the [device sync design](2026-12-29-friday-device-sync-design.md)
§1a. It goes one way, by hand. Sync still refuses a copy from the other profile.

## 2. Approaches

| Approach | Good | Bad |
|---|---|---|
| **One indented JSON file** (proposed) | you can read it in Notepad; import is exact | looks like data, not a document |
| A Markdown document | nicest to read | import has to guess at structure; an edit can break it |
| A zip of the original files | least code | cannot be checked at a glance; whole databases carry what must stay |

## 3. What goes in

Decided by the owner on 1 January 2027:

| Goes without ticking | Only if you tick it (nothing starts ticked) | Never |
|---|---|---|
| Python roadmap, study log, job search list | facts about you | mail and calendar facts |
| your own hearing words | facts about colleagues | to-do list, shift, daily request log |
| voice and reply settings | picture notes that are general knowledge | facts about projects and the company |
| | | picture notes with official information |
| | | anything tied to the Windows account (medicines, news, portfolio, voice print) |

To keep "never" true:

- A fact is offered only if both ends of it are a person, a topic, a preference or a correction, it did not come
  from mail or the calendar, and you did not mark it private.
- Friday cannot tell that a plain sentence is official. That is why each one is shown in full and starts unticked.
- **Picture notes are left out of the first build:** Friday does not make them on a work PC, so there are none.
- The preview also shows the "goes without ticking" lines (a study topic or a hearing word may name a work thing), and
  each can be unticked.

## 4. The file

`friday-notes-YYYY-MM-DD.json`, saved by the browser to your Downloads folder: a format number, the date, then
`roadmap`, `study_log`, `jobs`, `words`, `settings` and `facts` (the sentence, and its subject, link and object). It is not encrypted, so you can read it; Friday reminds you to delete both copies
after the import.

## 5. Import on the personal PC

Status of this section: **extended on 1 January 2027 after the approval above; to be approved with the
[build plan](../superpowers/plans/2027-01-01-work-export.md).**

You choose the file in Settings. Friday reads and checks the whole file first, then shows every item as **new** or
**already there**. New items start ticked and you can untick any. Nothing is written until you press Import. Import
**adds and never replaces**.

| Item | Already there when | Otherwise |
|---|---|---|
| roadmap topic | same text (ticked if ticked on either PC) | added at the end |
| study log line, hearing word | same line | added |
| job | same company and role (the personal status wins) | added |
| fact | same sentence | added **as private** |
| voice and reply settings | | applied only if you tick "use these settings" |

- **Imported facts are private:** they came from work and may name colleagues, so they are never sent to Claude or
  ChatGPT, and reading them needs Windows Hello.
- **A fact you already have is left exactly as it is.** (Saving it again as private would hide your open one.)
- **Same name:** Friday joins facts by name, so a colleague called Priya joins a Priya you already know. The preview
  says "Friday already knows a Priya" so you can untick it.
- **Forgotten or corrected items** that are still in the file show as new; untick them.
- **The file is not trusted:** at most 2 MB, an unknown format number or a wrong shape is refused whole, line breaks
  are removed from single-line items, and an unknown type or link becomes a plain note.
- If a write fails part way, Friday says what was added. Importing again is safe.
- Hearing words: Friday uses the first 60, and says so if the list becomes longer.
- Facts go into memory, so they reach your other personal PCs by sync. The study log, roadmap, jobs and words stay on
  the PC you imported on.
- On a PC with a read-only copy (sync secondary) the import is refused.

## 6. Build (after memory sync is merged)

One pull request after approval of a short plan: new `notes_export.py` (collect, preview, write, read, merge), small read functions in `kb_store.py`,
and `memory.py`, two messages in `server.py`, and a Settings block in both screens: "Export my notes"
on a work PC only, "Import my notes" on a personal PC only.

Tests first, made-up data: nothing from mail or the calendar and no project or company fact can appear in the file; an
unticked item never appears; importing twice adds nothing the second time; existing personal items are unchanged;
imported facts are not in what a cloud engine is given; no content reaches a log.

## 7. Before using it

Taking anything off a work PC may break company rules, even your own notes. Check with your company first.
