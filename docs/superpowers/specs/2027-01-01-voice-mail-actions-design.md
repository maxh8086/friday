# Voice commands for the mail first look and the cleanup switch

Status: approved by the owner on 1 January 2027 ("Build it"). Not reviewed by the multi-reviewer design check (small change).

## Why

PLAN row 0.2 (the owner's check of the mail first look and Undo) and switching mail rules on could only be done with the
screen. The owner wants both by voice as well.

## Approaches

1. **Voice drives the same server code as the buttons** (chosen).
2. Voice presses the buttons in the HUD. Rejected: breaks with two screens open.
3. The local model picks the action. Rejected: no model may decide that mail is removed.

## What you can say (English, Hindi, Hinglish; whole sentences; "Friday" and "please" optional)

| Say | Result |
|---|---|
| "save my mail choices" | the ticked rows are saved, as the Save button does |
| "trash their mail now" / "archive their mail now" | Friday says how many mails from how many senders and asks yes or no; yes does it, as Confirm does |
| "trash these mails now" / "archive these mails now" (added on the owner's request, 1 January) | the same, only while the first look is open; otherwise handled as before |
| "turn mail cleanup on" | Friday says what it allows and asks yes or no; on yes, Windows Hello; only then on |
| "turn mail cleanup off" | off at once |

## Rules

- Personal computer only. The first-look commands work only while the first look is open; otherwise Friday says to say
  "look at my mail again".
- The commands use the ticks on the screen, saved or not: the HUD tells the server when a tick changes.
- The yes or no uses the normal question (30 seconds, Yes and No buttons, the caller's voice print when voice lock holds
  one). Anything but yes changes nothing.
- A yes acts only on the mails counted in the question. If the first look changed or closed since, nothing happens.
- Changes need a sign-in that may change mail, run under the mail job lock, and are undone by "undo last action".
- These turns are private: never logged, never sent to a model.
- "Tag their mail now" stays screen-only.
- The HUD checkbox follows the switch when voice changes it. Turning it on by clicking the checkbox is unchanged.
