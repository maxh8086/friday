# Mail rules judge the kind of mail, not only the sender (design)

Status: **waiting for the owner's approval; unreviewed.** No code written.

## Why

A rule names a sender. The owner deletes 98% of an insurer's mail, but its payment and reminder mails matter, and a
rule would move them too. Today a rule keeps starred, important and replied-to mail, job mail, and subjects with
receipt, invoice, payment, bank, statement, tax, security or password words. "Premium due" and "renewal reminder" have
none of them.

## Goals and non-goals

- A mail about money due, a renewal, an appointment or an account is never moved by a rule or a bulk button.
- The screen says, per sender, what would go and what would stay, with one sentence on what the sender writes about.
- Not in this work: reading mail text, counting habits separately for each kind, a new command.

## Kinds

| Kind | Examples | A rule or bulk button may move it |
|---|---|---|
| payment | premium, receipt, invoice, EMI, paid, refund | never |
| reminder | due, renewal, expiry, last date, appointment | never |
| account | policy, claim, statement, security, OTP, KYC | never |
| offer | offer, sale, discount, cashback, "% off" | yes |
| other | anything not recognised | only from a sender with no mail of the first three kinds |

A sender with any payment, reminder or account mail in what Friday has stored is **mixed**. For a mixed sender only
offers move; everything else stays. A sender with none behaves as today.

## How a kind is decided

1. Fixed English, Hindi and Hinglish words in the subject. A keeping kind wins over "offer": "Renew now, 10% off your
   premium" is kept.
2. For what the words do not decide, the local model may read the sender and subject (already allowed, decision D1 of
   the memory design). It can only **protect**: its answer can turn a mail into payment, reminder or account, never
   into offer. This keeps the rule "Gemma never decides that a mail may be removed".
3. Model not running or unsure: the mail is "other".

Gmail's promotions category counts as "offer" only when no keeping word matched.

## What is stored

- `mail_item` gets a `kind`. It outlives the subject, which is still blanked after 90 days, so a sender stays mixed.
- The one-sentence description is made from up to 20 stored subjects when the screen is built. It is not saved.
- Nothing new leaves the PC. Claude and ChatGPT get none of it.

## What changes on screen

Each sender row on the first-look screen and in the rule preview gains:

> Writes about health cover offers, premium reminders and receipts.
> Would move: 41 offers. Keeps: 3 payments, 2 reminders.

Confirmed rules take the new protection at once; nothing has to be confirmed again.

## Approaches considered

- **Protect more subject words only.** Small, but misses other wordings and still shows only a delete percentage.
- **Judge by kind, mixed senders keep all but offers (chosen).** Solves the insurer case without asking more questions.
- **Count a habit for each sender and kind.** More exact, but most kinds would not reach the 10 mails a habit needs,
  and every sender would bring several questions.

## Limits

- A payment mail with an unusual subject from a sender never seen writing a payment mail can still be moved. The 7-day
  preview and Undo remain the backstop.
- Mail already blanked of its subject has no kind.

## Build order

1. Keeping words for rules and bulk buttons. One pull request, ships first.
2. Kinds, mixed senders and the two screen lines. Second pull request.

Tests first, with invented senders and subjects and a fake Google and model. No test reads real mail.
