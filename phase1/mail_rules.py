"""
Mail cleanup rules (mail_rules.py, M5): a habit you confirmed becomes a rule that moves that sender's new inbox mail to
Trash or the archive. No model is involved. The first 7 days of a rule move nothing, and only once its preview has been
on screen. Mail changes go only through mail_actions.apply (so Undo works); a mail you restore pauses its rule and is
never moved again. Google unreachable, or a mail that cannot be read, moves nothing. Nothing from mail is logged.
"""

import math
import re

import google_auth
import kb_store
import mail
import mail_actions
import mail_tags as mt
from mail_first_look import JOB

PREVIEW_DAYS = 7
RUN_LIMIT = 100                  # mails moved in one run, at most
DUE_SECONDS = 23 * 3600          # a run is due this long after the last one
DAY = 86400
RESTORE_DAYS = 30                # moved mails of this many days are checked for a restore
SEARCH_LIMIT = 500               # candidate ids read per rule
HABIT_CATEGORIES = ("promotions", "social")
UNSAFE_ADDRESS = re.compile(r'[\s"(){}]')
PROTECTED_LINKEDIN = mail.PROTECTED_LINKEDIN
PROTECTED_LINKEDIN_SENDER = mail.PROTECTED_LINKEDIN_SENDER
NO_REPLY = re.compile(r"(?:no|do[-_ ]?not)[-_ ]?reply", re.I)   # "noreply", "no-reply", "do not reply": not a reply
RUN_KEY = "mail_rules_run_at"
KEY = re.compile(r"(\d{1,12}):(trash|archive)(?::(promotions|social|any))?")   # sender_id:action[:category]


def _is_learned_protected(mail_row, learned_protected=None):
    """True when (sender_id, kind) is protected by a negative learned kind_score."""
    kind = mail.classify_kind(mail_row)
    sid = mail_row.get("sender_id")
    if learned_protected is None:
        return bool(sid) and kb_store.is_kind_protected(sid, kind)
    if isinstance(learned_protected, bool):
        return learned_protected
    if isinstance(learned_protected, dict):
        if (sid, kind) in learned_protected:
            val = learned_protected[(sid, kind)]
            return val if isinstance(val, bool) else float(val) < 0.0
        if kind in learned_protected:
            val = learned_protected[kind]
            return val if isinstance(val, bool) else float(val) < 0.0
        return False
    return (sid, kind) in learned_protected or kind in learned_protected


def kept(mail_row, categories, replied, overridden=False, learned_protected=None):
    """Why a mail stays in the inbox: a short reason, or "" when a rule may move it. A rule moves only mail of its own
    category (categories: promotions, social, or any for a first-look choice, which covers every category). overridden
    (your override of the protection for this sender) skips the keeping checks; the inbox and the category checks stay."""
    if not mail_row.get("inbox"):
        return "not in the inbox"
    if "any" not in categories:
        if mail_row.get("category") in HABIT_CATEGORIES:
            if mail_row.get("category") not in categories:
                return "another category"
        else:
            return "not promotions or social mail"
    if overridden:
        return ""
    reason = mail.protection(mail_row, replied)
    if reason:
        return reason
    subject = mail_row.get("subject") or ""
    sender = mail_row.get("sender") or ""
    local = (mail_row.get("address") or "").partition("@")[0]
    if JOB.search(subject) or JOB.search(sender) or JOB.search(local):
        return "job mail"
    subject = NO_REPLY.sub(" ", subject)
    local = NO_REPLY.sub(" ", local)
    if PROTECTED_LINKEDIN.search(subject) or PROTECTED_LINKEDIN_SENDER.search(local) or \
            PROTECTED_LINKEDIN.search(local):
        return "LinkedIn"
    reason = mail.keeping_reason(mail_row)     # money due, a renewal, an account, a ticket, an order, a job reply: kept
    if reason:
        return reason
    if _is_learned_protected(mail_row, learned_protected):
        return "learned keep"
    return ""


def _search_ids(query, limit):
    """Message ids of one search, up to limit (ids only, 500 to a list call)."""
    found, token = [], None
    while True:
        params = [("q", query), ("maxResults", "500")]
        if token:
            params.append(("pageToken", token))
        listing = google_auth.api(mail.LIST_URL, params)
        for item in listing.get("messages") or []:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                found.append(item["id"])
        token = listing.get("nextPageToken") or None
        if not token or len(found) >= limit:
            break
    return found[:limit]


def candidates(rule, replied):
    """The inbox mail a rule would move now. Read only. Empty when the address is unsafe for a search, when you
    ever wrote to that sender, or when "Not to do" holds the rule's action for that sender. Only mail whose parsed
    address is exactly the rule's address may move."""
    address = str(rule.get("address") or "").lower()
    if not address or UNSAFE_ADDRESS.search(address):
        return []
    tags = kb_store.sender_tags([address]).get(address, [])
    if mt.blocked(tags, rule.get("action")):
        return []
    sent = google_auth.api(mail.LIST_URL, [("q", f"in:sent to:{address}"), ("maxResults", "1")])
    if sent.get("messages"):
        return []
    moved = kb_store.moved_ids()
    categories = set(rule.get("categories") or ())
    overridden = mt.overridden(tags)
    excepted = set(rule.get("except") or ())
    sid = rule.get("sender_id")
    learned = {k for (_s, k), score in kb_store.kind_scores([sid]).items() if score < 0} if sid else set()
    out = []
    for mid in _search_ids(f"in:inbox from:{address} after:{int(rule['since'])}", SEARCH_LIMIT):
        if mid in moved:
            continue
        try:
            row = mail.fetch(mid)
        except google_auth.GoogleError as error:
            if error.status == 404:
                continue
            raise
        if (row.get("address") or "") != address:
            continue
        if row.get("category") in excepted:          # a category with a row of its own decides for itself
            continue
        if kept(row, categories, replied, overridden, learned_protected=learned):
            continue
        out.append(row)
    return out


def check_restored(now):
    """Marks the moved mails you put back (trash: no TRASH label; archive: back in the inbox). Returns how many.
    A mail that is gone (404) is not a restore; any other error propagates."""
    restored = 0
    for moved in kb_store.moved_since(now - RESTORE_DAYS * DAY):
        if moved["restored"] is not None:
            continue
        try:
            fresh = mail.fetch(moved["msg_id"])
        except google_auth.GoogleError as error:
            if error.status == 404:
                continue
            raise
        if moved["action"] == "trash":
            back = "TRASH" not in fresh.get("labels", [])
        else:
            back = bool(fresh.get("inbox"))
        if back:
            kb_store.mark_restored(moved["msg_id"], now)
            restored += 1
    return restored


def parse_key(key):
    """(sender_id, action, category or None) for a key the panel sent, or None when it is malformed."""
    found = KEY.fullmatch(key) if isinstance(key, str) else None
    if found is None:
        return None
    return int(found.group(1)), found.group(2), found.group(3)


def asks():
    """The questions the panel shows, habits first, then paused rules: [{"key", "item"}]. A habit's key and a paused
    rule's key are both sender_id:action:category; item has the shape kb_store.next_suggestion gives, so
    kb_store.answer_suggestion can take it."""
    out = []
    for habit in kb_store.habit_candidates():
        item = {"kind": "habit", "sender_id": habit["sender_id"], "name": habit["name"] or habit["address"],
                "category": habit["category"], "action": habit["action"], "seen": habit["seen"],
                "matched": habit["matched"]}
        out.append({"key": f"{habit['sender_id']}:{habit['action']}:{habit['category']}", "item": item})
    for paused in kb_store.paused_rules():
        item = {"kind": "paused", "sender_id": paused["sender_id"], "name": paused["name"] or paused["address"],
                "category": paused["category"], "action": paused["action"]}
        out.append({"key": f"{paused['sender_id']}:{paused['action']}:{paused['category']}", "item": item})
    return out


def still_on(sender_id, action, category, now):
    """True when this rule (sender, action and category) is still on now (a Stop press during a run turns it off)."""
    return any(r["sender_id"] == sender_id and r["action"] == action and r["category"] == category
               for r in kb_store.rules(now))


def run(now, move, stamp=True):
    """One pass: restores first, then every rule's candidates (all collected before anything moves), then the moves
    when move is True. Returns {"preview", "moved", "moved_by", "failed", "paused"}; a preview entry has the rule's
    category. The run's time is saved only when
    it finishes and stamp is True (the panel's look does not count as a run)."""
    if kb_store.read_only():         # a copy: shows the preview only; nothing moves, is stamped or is marked restored
        move, stamp = False, False
        paused = 0
    else:
        paused = check_restored(now)
    rules = kb_store.rules(now)
    replied = mail.replied_threads() if rules else set()
    found = [(rule, candidates(rule, replied)) for rule in rules]
    moved = failed = 0
    moved_by = {}
    done_all = set()
    budget = RUN_LIMIT
    if move:
        for rule, mails in found:
            ripe = now - rule["since"] >= PREVIEW_DAYS * DAY and rule.get("shown") is not None
            if not ripe or not mails or budget <= 0:
                continue
            if not still_on(rule["sender_id"], rule["action"], rule["category"], now):   # a Stop during a run ends it
                continue
            batch = mails[:budget]
            budget -= len(batch)
            done, failed_ids = mail_actions.apply(rule["action"], batch, mail_actions.new_batch())
            done_set = set(done)
            kb_store.add_moved([(m["id"], rule["sender_id"], rule["action"], rule["category"]) for m in batch
                                if m["id"] in done_set], now)
            done_all |= done_set
            moved += len(done)
            if done:
                moved_by[rule["action"]] = moved_by.get(rule["action"], 0) + len(done)
            failed += len(failed_ids)
    preview = []
    for rule, mails in found:
        remaining = rule["since"] + PREVIEW_DAYS * DAY - now
        preview.append({"sender_id": rule["sender_id"], "address": rule["address"], "name": rule["name"],
                        "category": rule["category"], "action": rule["action"], "since": rule["since"],
                        "shown": rule.get("shown"),
                        "days_left": max(0, math.ceil(remaining / DAY)),
                        "mails": [m for m in mails if m["id"] not in done_all]})
    if stamp:
        kb_store.meta_set(RUN_KEY, now)
    return {"preview": preview, "moved": moved, "moved_by": moved_by, "failed": failed, "paused": paused}


def due(now):
    """True when no run has been saved, the saved time cannot be read, or the last run is DUE_SECONDS old.
    Never on a copy (read-only memory): a copy moves nothing."""
    if kb_store.read_only():
        return False
    try:
        last = float(kb_store.meta_get(RUN_KEY))
    except (TypeError, ValueError):
        return True
    if not math.isfinite(last):
        return True
    return now - last >= DUE_SECONDS
