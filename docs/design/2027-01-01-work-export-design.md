# Taking your own notes from the work PC to the personal PC (design)

Status: **proposed, not approved, unreviewed** (the EGM review has not been run). Nothing is built. Build after memory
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

Proposed, to keep "never" true:

- A fact is not offered at all if it came from mail or the calendar, if either end of it is a Project or an
  Organisation, or if you marked it private.
- Friday cannot tell that a plain sentence or a picture note is official. That is why each one is shown in full and
  starts unticked.
- The preview also shows the "goes without ticking" lines (a study topic or a hearing word may name a work thing), and
  each can be unticked.

## 4. The file

`friday-notes-YYYY-MM-DD.json`, saved by the browser to your Downloads folder: a format number, the date, then
`roadmap`, `study_log`, `jobs`, `words`, `settings`, `facts` (the sentence, and its subject, link and object) and
`picture_notes` (title and text). It is not encrypted, so you can read it; Friday reminds you to delete both copies
after the import.

## 5. Import on the personal PC

Import **adds and never replaces**. Before anything is written, Friday shows the counts: new, and already there.

| Item | Already there when | Otherwise |
|---|---|---|
| roadmap topic | same text (ticked if ticked on either PC) | added at the end |
| study log line, hearing word | same line | added |
| job | same company and role (the personal status wins) | added |
| fact | same sentence | added **as private** |
| picture note | same title and text | added and indexed on the personal PC |
| voice and reply settings | | applied only if you tick "use these settings" |

**Imported facts are private** (proposed): they came from work and may name colleagues, so they are never sent to
Claude or ChatGPT, and reading them needs Windows Hello. The other choice is to import them as ordinary facts.

A file with an unknown format number is refused. A damaged file changes nothing. On a PC with a read-only copy
(sync secondary) the import is refused, like any other memory change.

## 6. Build (after approval)

One pull request: new `notes_export.py` (collect, preview, write, read, merge), small read functions in `kb_store.py`,
`memory.py` and `image_notes.py`, two messages in `server.py`, and a Settings block in both screens: "Export my notes"
on a work PC only, "Import my notes" on a personal PC only.

Tests first, made-up data: nothing from mail or the calendar and no project or company fact can appear in the file; an
unticked item never appears; importing twice adds nothing the second time; existing personal items are unchanged;
imported facts are not in what a cloud engine is given; no content reaches a log.

## 7. Before using it

Taking anything off a work PC may break company rules, even your own notes. Check with your company first.
