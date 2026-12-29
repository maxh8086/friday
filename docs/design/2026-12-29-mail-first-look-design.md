# Mail first look: learn from the last 30 days when an account is first connected

**Status:** built in v0.2.40; approved 29 December 2026; reviewed by six reviewers, their findings folded in. All names and numbers here
are made up.

## Why

Friday's mail counting (M2) starts empty and only sees what happens after you connect. The first look reads the month
you already have, so Friday can show what it understood about your preferences and let you correct it straight away.

## When it runs

| Event | Runs? |
|---|---|
| **Connect Google** succeeds for an account that has not answered a first look | yes, in the background |
| Connecting the same account again, after you answered | no |
| Connecting a different account | yes, and the mail history position starts again for it |
| "Look at my mail again" (Settings button, typed or said) | yes |
| You pressed neither Save nor Not now, or the run failed | again at the next start |

People already connected use the button. Friday knows the account by the address in Gmail's profile. It holds one
sign-in at a time, so connecting another account replaces the first.

## What it reads

`in:anywhere newer_than:30d` (Trash and Spam included), the newest 5,000 at most, leaving out sent mail, drafts and
chats: sender, subject, labels, arrival time, conversation. Also the sent conversations (for "you replied") and the
names of your tags. No body, no attachments, only read requests (renewing the sign-in is the one other call). At most
four requests at a time. A mail that cannot be read is skipped and counted on the screen; if more than half cannot be
read, the run fails. No model is involved.

**Nothing about last month's mail is saved.** It is held in memory for the screen. Only your choices are saved, so no
guess about last month enters the habit counts or later summaries, and the database needs no migration.

## The template

Spoken once, when the run ends with the Friday window open:

> I looked at your last 30 days of mail: {total} mails from {sender_count} senders. Nothing has been changed.
> My suggestions are on the screen.

If no window is open, the screen waits and nothing is spoken.

```
YOUR MAIL, LAST 30 DAYS                            {total} mails from {sender_count} senders
Trash {%}   Inbox {%}   Archived {%}   Spam {%}   (these add to 100%)          Unread {%}
Your tags in use: {tag_name} ({count}), ...
Gmail already sent {spam_count} mails to Spam.          [capped: the newest 5,000]  [{n} could not be read]

TAG (you put these under the same tag)
 [x] {sender}            {count} mails   {%} tagged {tag_name}

TRASH (you almost always trash these)
 [x] {sender}            {count} mails   {%} trashed

ARCHIVE (you almost always archive these)
 [x] {sender}            {count} mails   {%} archived

YOU USUALLY TRASH THESE
 [ ] {sender}            {count} mails   {%} trashed

YOU USUALLY ARCHIVE THESE
 [ ] {sender}            {count} mails   {%} archived

YOU LEAVE THESE UNREAD (unread now; may have been read elsewhere)
 [ ] {sender}            {count} mails   {%} unread

YOU READ THESE (left alone)
     {sender}            {count} mails   {%} read

NEVER TRASHED
     {sender}            {count} mails   {reason}

 [ Save my choices ]  [ Not now ]
 [ Trash their mail now ]  [ Archive their mail now ]  [ Tag their mail now ]
```

A sender is one mail address. Each percentage is out of that sender's mails in the window.

A sender is in **at most one** of the groups from Trash to Read: the first that fits, in this order.

| Group | A sender fits when | Ticked at the start |
|---|---|---|
| Trash | promotions or social, 10 or more mails, first and last 7 or more days apart, 90% trashed, not protected, not tagged | yes |
| Archive | 10 or more mails, 7 or more days, 90% archived | yes, unless protected |
| Usually trash | 3 or more mails, 80% trashed, not protected | no |
| Usually archive | 3 or more mails, 80% archived | no |
| Unread | promotions or social, 5 or more mails, 90% unread, not protected | no (a tick means trash) |
| Read | 3 or more mails, 80% read, 20% or less trashed, not protected | nothing to tick |
| Never trashed | protected, and in neither archive group | nothing to tick |

**Tag** is a separate list, so a sender can also appear there: 3 or more mails with 80% carrying the same tag of yours
(the most used one). It is ticked at the start with 10 or more mails over 7 or more days and 90% tagged. "Tagged" in the
Trash row means 80% or more carry one tag: tagged mail is never pre-ticked for trash.

**Protected** (never offered for trash): any mail from the sender is starred, marked important, in a conversation you
replied in, a bill, money or security mail, a LinkedIn comment, reply, mention, message or invitation, or job mail
(subject says job, hiring, interview, recruiter, opportunity, application, offer letter or career). The job rule is
the first look's own; it does not change what "all in this filter" protects.

A sender in none of these is not listed. Empty groups are left out.

## What the buttons do

**Save my choices** (changes no mail):

- A ticked row is saved as a rule you confirmed: sender plus trash, archive or that tag.
- A row that was ticked at the start and that you unticked is saved as refused.
- Any other unticked row is left undecided and saves nothing.
- On a later run, confirmed rows start ticked; refused rows start unticked and say "you said no before".
- "Forget about <sender>" removes its rules, as it does today.

**Not now** saves no choice. Either button ends the first look for this account.

**Trash / Archive / Tag their mail now** act on the rows ticked on the screen of that kind. Friday reads those mails
again, drops any that are gone or already in that state (and, for Trash, any that are now protected), and shows how
many from whom. Only **Confirm**
changes them, through the same path as today's mail actions, with **Undo**. On a read-only sign-in the three buttons are
off and say to connect Google again.

Friday only adds tags you already have. It never creates, renames or deletes a tag; Undo removes only what it added.
Cleaning up new mail by itself belongs to M5, with its 7-day preview. M5 is not built. A sender you ticked here is your
explicit exception to section 4.6's "outside promotions and social is kept".

## Limits to show on the screen

- A mail in Trash, or out of the inbox, may have been put there by a Gmail filter, not by you. Friday cannot tell.
- Gmail empties Trash after 30 days, so there is nothing older to learn from.

## Approaches considered

| Approach | Trade-off | Choice |
|---|---|---|
| Code fills a fixed template; you tick | predictable, private, nothing is assumed without you; no free-text insight | **chosen** |
| A model writes your preferences from the mail | richer wording; sends senders and subjects to a model and can invent | no |
| Learn silently, suggest later | nothing to read; you cannot correct it "at first glance" | no |

## Changes needed

| Part | Change |
|---|---|
| new `mail_first_look.py` | read, group, hold the result, save choices, pick the mails for a button |
| `kb_store.py` | save and read confirmed or refused rules in `habit` (action `trash`, `archive` or `tag:<label id>`); delete a `meta` key |
| `mail.py` | say why a mail is protected |
| `google_auth.py` | `post` also accepts your own tags (ids starting `Label_`); no new Google permission |
| `mail_actions.py` | a `tag` action with Undo; an unknown action raises; old undo entries still load |
| `mail_habits.py` | count the tags you add from then on (not Friday's own, not bulk changes) |
| `server.py`, `hud/index.html` | when to run, the screen, the buttons, the typed or said command, the Settings text |
| memory design, README, public privacy page | say that Friday reads tag names, saves your choices and can add your tags |

## Test before release

Made-up mailbox: each group and threshold at the edge; a protected sender never offered for trash and never pre-ticked;
an archive or tag tick never trashes; no tag created or deleted; no request other than GET before Confirm; a second
connect does not run; an unanswered look runs again; a different account runs; existing undo entries survive.
