# Mail follow-ups: referring to the mail on the screen

**Status:** approved by the user in chat, 30 December 2026. Not reviewed. **Built in v0.2.63.** Checked against the code on 31 December 2026.

## Problem

After showing mail, Friday cannot be asked about it. "Read the second mail" shows the list again, "what is the last one
about" lists reminders, "explain the bank one" searches for a sender called "bank", and "tell me more" goes to chat
with no mail. Only naming the sender works.

## Behaviour

While mail is on the screen (a mail list, a group, the daily summary or an explained mail):

- **Pick from the screen:** "read the second one", "the last one", "the one from Meera", "the one about the
  electricity bill", in English, Hinglish or Hindi. That mail is explained as "read the mail from X" does today.
- **The same mail:** "tell me more", "what does it say", "next one".
- **Actions on it:** "archive it", "delete it", "mark it read", "skip it": the usual yes or no, then the change.
- "Read it" with several mails on screen and none chosen: Friday asks which one.
- The context lasts 3 minutes and ends as soon as you ask about something else.

## How

Fixed phrases and matching in Friday's own code, on the sender and subject shown. No new model call to choose a mail.
When the local model names a sender (`explain_mail`), the screen is searched first, then Gmail as today.

## Privacy

Unchanged: these turns are private, only the chosen mail's text goes to the model on this computer, and neither the
text nor the explanation is stored.
