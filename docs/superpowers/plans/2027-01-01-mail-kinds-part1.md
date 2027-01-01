# Keeping words for rules and bulk buttons (mail kinds, part 1)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox syntax.

**Goal:** a mail about money, a due date, an account, a ticket, support, an order, a course or a job reply is never
moved by a rule or a bulk button.

**Architecture:** one new pure function, `mail.keeping_reason(mail_row) -> str`, beside `mail.protection`. Every rule and
bulk path asks both. One mail the user names ("delete this mail") keeps using `protection` only.

**Spec:** `docs/superpowers/specs/2027-01-01-mail-kinds-design.md` (approved by the owner).

## Global Constraints

- Subject words only, English, Hindi (Devanagari) and Hinglish, whole words, any case. No mail text, no model.
- `protection()` is not widened. "Delete this mail" behaves as today.
- No personal data in the word lists or tests. Nothing from mail is logged. No version or `CHANGELOG.md` edit.

## Review Focus

1. A reason string missing from `mail_first_look.REASON_ORDER` crashes the first-look screen.
2. "Offer letter" is a job reply, not an offer; "Renew now, 10% off your premium" is kept.
3. Word boundaries: "duet", "borderline", "recourse" must not match "due", "order", "course".
4. A bulk action where every mail is kept says nothing changed and does not crash.
5. A saved, already confirmed rule gets the new protection without being confirmed again.

### Task 1: the words

**Files:** modify `phase1\mail.py`; create `phase1\tests\test_mail_keeping.py`.

**Interface:** `keeping_reason(mail_row: dict) -> str`, one of "payment", "reminder", "account", "ticket", "support",
"order", "learning", "job reply", or "". Words per kind are the design's "What the mail is" table, with their Hindi and
Hinglish forms.

- [ ] Failing tests: one invented subject per kind in English, Hindi and Hinglish; the Review Focus 2 and 3 cases; a
  plain offer gives "". Implement, pass, commit.

### Task 2: rules and bulk buttons

**Files:** modify `phase1\mail_rules.py` (`kept`), `phase1\mail_first_look.py` (`_why`, `REASON_ORDER`, `fresh_mails`
for trash and archive), `phase1\server.py` (group trash and archive, "all in this filter", voice bulk actions); tests
beside the existing ones.

- [ ] Find every path that moves more than one mail, or moves mail without the user naming it. List them in the report.
- [ ] Failing tests for each path: a payment and a renewal mail stay, an offer from the same sender moves.
- [ ] A test that "delete this mail" on a renewal mail still asks yes or no.
- [ ] Implement, pass, commit.

### Task 3: documents

- [ ] `changelog.d\feat-mail-kinds.md`; the sentences in `README.md`, `phase1\README.md` and `phase1\hud\next.html` that
  list what is protected. Full suite from `phase1\`, commit.
