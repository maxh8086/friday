"""
The mail first look (mail_first_look.py): reads the last 30 days of mail once a Google account is connected (or when
the user asks again), groups the senders by what you did with their mail, and holds that screen in memory. Only your
choices are saved (kb_store.save_choices); nothing about last month's mail is kept, and no model is involved.

read() is read-only (list, metadata and label calls). Mail changes happen only in fresh_mails' callers, through
mail_actions, after the user presses a button on the screen. Made-up examples only in the tests.
"""

import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import google_auth
import kb_store
import mail
import mail_tags as mt

PROFILE_URL = "https://gmail.googleapis.com/gmail/v1/users/me/profile"
LABELS_URL = "https://gmail.googleapis.com/gmail/v1/users/me/labels"
DAYS = 30                 # the window
CAP = 5000                # the newest mails read at most
MIN_SENDER_MAILS = 3      # senders with fewer mails in the window are excluded from First Look
WORKERS = 4               # reads from Google at the same time
LIST_PAGE = 500           # mails per list call
CHUNK = 100               # mails handed to the workers between two checks of should_stop
OWN = frozenset(("SENT", "DRAFT", "CHAT"))   # your own mail: never part of the screen
DAY = 86400
GROUP_ORDER = ("tag", "trash", "archive", "usually_trash", "usually_archive", "unread", "read", "never_trashed")
FIT_ORDER = ("trash", "archive", "usually_trash", "usually_archive", "unread", "read")
REASON_ORDER = ("starred", "marked important", "you replied", "bill or security", "LinkedIn", "job mail", "payment",
                "reminder", "account", "ticket", "support", "order", "learning", "job reply")
JOB = re.compile(r"\b(?:jobs?|hiring|interviews?|recruiters?|opportunit(?:y|ies)|applications?|offer letters?|"
                 r"careers?)\b", re.I)
# group -> (action, ticked at the start (None: ticked unless protected), the share the row shows, matched field)
ROWS = {
    "trash": ("trash", True, "trashed", "trashed"),
    "archive": ("archive", None, "archived", "archived"),
    "usually_trash": ("trash", False, "trashed", "trashed"),
    "usually_archive": ("archive", False, "archived", "archived"),
    "unread": ("trash", False, "unread", "trashed"),
    "read": (None, False, "read", None),
    "never_trashed": (None, False, "trashed", None),
}


class Stopped(Exception):
    """The user asked to stop (should_stop returned True) before the read or the re-read was finished."""


# ---------------------------------------------------------------------------
# Reading Google
# ---------------------------------------------------------------------------
def account():
    """The signed-in Gmail address, in lower case."""
    address = google_auth.api(PROFILE_URL).get("emailAddress")
    if not isinstance(address, str) or not address:
        raise google_auth.GoogleError("Google sent no account address.")
    return address.lower()


def _fetch_one(mail_id):
    """(mail row, missed). A mail that cannot be read is tried once more, then counted as missed. Not being signed
    in is not a missed mail: it stops the run."""
    try:
        return mail.fetch(mail_id), False
    except google_auth.NotConnected:
        raise
    except google_auth.GoogleError:
        pass
    try:
        return mail.fetch(mail_id), False
    except google_auth.NotConnected:
        raise
    except google_auth.GoogleError:
        return None, True


def _fetch_all(ids, should_stop=None):
    """(mail rows in order, missed count). WORKERS reads at a time."""
    results = []
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for start in range(0, len(ids), CHUNK):
            if should_stop and should_stop():
                raise Stopped()
            results.extend(pool.map(_fetch_one, ids[start:start + CHUNK]))
    rows = [row for row, gone in results if not gone]
    return rows, sum(1 for _, gone in results if gone)


def _newest_ids(should_stop=None):
    """(ids of the newest CAP mails in the window, capped). Trash and Spam are included."""
    found, token = [], None
    while True:
        params = [("q", f"in:anywhere newer_than:{DAYS}d"), ("maxResults", str(LIST_PAGE)),
                  ("includeSpamTrash", "true")]
        if token:
            params.append(("pageToken", token))
        reply = google_auth.api(mail.LIST_URL, params)
        found.extend(item["id"] for item in reply.get("messages") or []
                     if isinstance(item, dict) and isinstance(item.get("id"), str))
        token = reply.get("nextPageToken") or None
        if not token or len(found) > CAP:
            break
        if should_stop and should_stop():
            raise Stopped()
    return found[:CAP], len(found) > CAP


def _replied_threads():
    """The thread ids of the mail you sent in the window."""
    threads, token = set(), None
    while True:
        params = [("q", f"in:sent newer_than:{DAYS}d"), ("maxResults", str(LIST_PAGE))]
        if token:
            params.append(("pageToken", token))
        reply = google_auth.api(mail.LIST_URL, params)
        for item in reply.get("messages") or []:
            if isinstance(item, dict) and isinstance(item.get("threadId"), str):
                threads.add(item["threadId"])
        token = reply.get("nextPageToken") or None
        if not token:
            return threads


def _tags():
    """{label id: name} for the tags you made in Gmail. Friday never makes, renames or deletes one."""
    reply = google_auth.api(LABELS_URL)
    return {label["id"]: label["name"] for label in reply.get("labels") or []
            if isinstance(label, dict) and label.get("type") == "user" and isinstance(label.get("id"), str)
            and isinstance(label.get("name"), str) and google_auth.USER_LABEL.fullmatch(label["id"])}


def read(should_stop=None):
    """The window's mail: {"rows", "replied", "tags", "capped", "missed"}. Read-only. A run where more than half the
    mails cannot be read raises GoogleError. Not being signed in raises NotConnected. should_stop() is checked
    between groups of reads and raises Stopped when it is True."""
    ids, capped = _newest_ids(should_stop)
    rows, missed = _fetch_all(ids, should_stop)
    if ids and missed * 2 > len(ids):
        raise google_auth.GoogleError(f"Friday could not read {missed} of {len(ids)} mails, so the first look stopped.")
    rows = [row for row in rows if not OWN & set(row["labels"])]
    return {"rows": rows, "replied": _replied_threads(), "tags": _tags(), "capped": capped, "missed": missed}


# ---------------------------------------------------------------------------
# The screen (pure: no Google, no files)
# ---------------------------------------------------------------------------
def _state(labels):
    if "TRASH" in labels:
        return "trash"
    if "SPAM" in labels:
        return "spam"
    if "INBOX" in labels:
        return "inbox"
    return "archived"


def _at_least(part, whole, share):
    """part is at least share per cent of whole, in whole numbers."""
    return part * 100 >= share * whole


def _percent(part, whole):
    return round(part * 100 / whole) if whole else 0


def _shares(counts, total):
    """Whole percentages that add to 100 when total is not 0 (largest remainders get the extra point)."""
    if not total:
        return {key: 0 for key in counts}
    raw = {key: counts[key] * 100 / total for key in counts}
    floors = {key: int(raw[key]) for key in counts}
    for key in sorted(counts, key=lambda k: raw[k] - floors[k], reverse=True)[:100 - sum(floors.values())]:
        floors[key] += 1
    return floors


def _why(mail_row, replied):
    """Why one mail is kept ("" when it is not): mail.protection, the job-mail rule, then the kind of mail."""
    if mail.protection(mail_row, replied):
        return mail.protection(mail_row, replied)
    if JOB.search(mail_row.get("subject") or ""):
        return "job mail"
    return mail.keeping_reason(mail_row)


_KIND_LABELS = {
    "offer": ("offer", "offers"),
    "payment": ("payment", "payments"),
    "reminder": ("reminder", "reminders"),
    "account": ("account", "accounts"),
    "ticket": ("ticket", "tickets"),
    "support": ("support", "support"),
    "order": ("order", "orders"),
    "learning": ("learning", "learning"),
    "job reply": ("job reply", "job replies"),
    "other": ("other", "other"),
}
_KEPT_KIND_ORDER = ("payment", "reminder", "account", "ticket", "support", "order", "learning", "job reply", "other")


def _plural_kind(kind, count):
    singular, plural = _KIND_LABELS[kind]
    return f"{count} {singular if count == 1 else plural}"


def _content_summary(kind_counts, moves_count, kept_count):
    if moves_count > 0:
        parts = [f"{_plural_kind('offer', moves_count)} (moves)"]
        if kept_count > 0:
            kept_bits = [_plural_kind(k, kind_counts[k]) for k in _KEPT_KIND_ORDER if kind_counts.get(k)]
            parts.append(f"{', '.join(kept_bits)} (kept)")
        return " | ".join(parts)
    named_kept = [_plural_kind(k, kind_counts[k]) for k in _KEPT_KIND_ORDER if k != "other" and kind_counts.get(k)]
    if named_kept:
        if kind_counts.get("other"):
            named_kept.append(_plural_kind("other", kind_counts["other"]))
        return f"{', '.join(named_kept)} (kept)"
    return f"{kept_count} kept"


def _sender(address, mails, replied, tags):
    """What the screen needs about one sender's mails in the window."""
    times = [m["received"] for m in mails]
    tag_counts = Counter(label for m in mails for label in set(m["labels"]) if label in tags)
    top_id, top_count = max(sorted(tag_counts.items()), key=lambda kv: kv[1]) if tag_counts else (None, 0)
    reasons = [why for why in (_why(m, replied) for m in mails) if why]
    kind_counts = Counter(mail.classify_kind(m) for m in mails)
    n = len(mails)
    moves_count = sum(c for k, c in kind_counts.items() if mail.is_movable_kind(k))
    kept_count = n - moves_count
    unread = sum(1 for m in mails if m["unread"])
    states = Counter(_state(m["labels"]) for m in mails)
    return {
        "address": address, "name": mails[0]["sender"], "n": n, "ids": [m["id"] for m in mails],
        "span": max(times) - min(times) >= 7 * DAY,
        "trashed": states["trash"], "archived": states["archived"], "spam": states["spam"],
        "unread": unread, "read": n - unread,
        "promo": sum(1 for m in mails if m["category"] in ("promotions", "social")),
        "top_id": top_id, "top_count": top_count, "tag_name": tags.get(top_id, "") if top_id else "",
        "reason": min(reasons, key=REASON_ORDER.index) if reasons else "",
        "kinds": dict(kind_counts), "moves_count": moves_count, "kept_count": kept_count,
        "content_summary": _content_summary(kind_counts, moves_count, kept_count),
    }


def _fit(s):
    """The one group a sender fits first (FIT_ORDER), "never_trashed" for protected mail that fits none, else None."""
    n, protected = s["n"], bool(s["reason"])
    promo_major = s["promo"] * 2 > n
    tagged = _at_least(s["top_count"], n, 80)
    fits = {
        "trash": promo_major and n >= 10 and s["span"] and _at_least(s["trashed"], n, 90) and not protected
        and not tagged,
        "archive": n >= 10 and s["span"] and _at_least(s["archived"], n, 90),
        "usually_trash": n >= 3 and _at_least(s["trashed"], n, 80) and not protected,
        "usually_archive": n >= 3 and _at_least(s["archived"], n, 80),
        "unread": promo_major and n >= 5 and _at_least(s["unread"], n, 90) and not protected,
        "read": n >= 3 and _at_least(s["read"], n, 80) and s["trashed"] * 100 <= 20 * n and not protected,
    }
    for group in FIT_ORDER:
        if fits[group]:
            return group
    return "never_trashed" if protected else None


def _row(group, s, tags_for_row=None):
    action, ticked, share_field, matched_field = ROWS[group]
    n = s["n"]
    row = {"key": f"{group}:{s['address']}", "address": s["address"], "sender": s["name"], "count": n,
           "percent": _percent(s[share_field], n), "action": action, "tag": "", "reason": s["reason"],
           "ids": list(s["ids"]), "refused_before": False,
           "matched": s[matched_field] if matched_field else 0,
           "kinds": dict(s["kinds"]), "moves_count": s["moves_count"], "kept_count": s["kept_count"],
           "content_summary": s["content_summary"]}
    if group == "archive":
        row["ticked"] = not s["reason"]
    else:
        row["ticked"] = bool(ticked)
    return row


def _tag_row(s, tags):
    n = s["n"]
    return {"key": f"tag:{s['address']}", "address": s["address"], "sender": s["name"], "count": n,
            "percent": _percent(s["top_count"], n), "action": f"tag:{s['top_id']}", "tag": s["tag_name"],
            "ticked": n >= 10 and s["span"] and _at_least(s["top_count"], n, 90), "refused_before": False,
            "reason": "", "ids": list(s["ids"]), "matched": s["top_count"],
            "kinds": dict(s["kinds"]), "moves_count": s["moves_count"], "kept_count": s["kept_count"],
            "content_summary": s["content_summary"]}


def _with_choice(row, choices):
    status = choices.get((row["address"], row["action"])) if row["action"] else None
    if status == "confirmed":
        row["ticked"] = True
    elif status == "refused":
        row["ticked"] = False
        row["refused_before"] = True
    return row


def _tag_action(action):
    """The action as mail_tags names it: tag:<id> is label:<id>."""
    return "label:" + action[len("tag:"):] if action.startswith("tag:") else action


def _defaults(s, action):
    """What Friday concluded for one row: the protection of a protected sender (its "Not to do" default), and what the
    row would do (its "To do" default) unless the protection already names that action."""
    out = []
    if s["reason"]:
        out.append({"col": "not", "tag": "trash", "why": s["reason"]})
    if action and not (s["reason"] and _tag_action(action) == "trash"):
        out.append({"col": "do", "tag": _tag_action(action), "why": "what you did"})
    return out


def analyse(rows, replied, tags, choices, sender_tags=None):
    """The screen for the window's mail (see the design's "The template"). rows are mail.fetch rows, replied the
    thread ids you answered, tags {label id: name}, choices {(address, action): "confirmed" | "refused"}, sender_tags
    {address: [(col, tag, state), ...]} (kb_store.sender_tags). Each row gains its saved "tags" and its "defaults";
    your tags set the start state (blocked unticked, wanted ticked) whatever the choices say."""
    sender_tags = sender_tags or {}
    by_address = {}
    for row in rows:
        by_address.setdefault(row["address"], []).append(row)
    eligible = {address: mails for address, mails in by_address.items() if len(mails) >= MIN_SENDER_MAILS}
    senders = [_sender(address, mails, replied, tags) for address, mails in eligible.items()]
    states = Counter(_state(row["labels"]) for row in rows)
    total = len(rows)
    shares = _shares({k: states[k] for k in ("trash", "inbox", "archived", "spam")}, total)
    tag_totals = Counter()
    for row in rows:
        for label in set(row["labels"]):
            if label in tags:
                tag_totals[label] += 1

    grouped = {group: [] for group in GROUP_ORDER}
    for s in senders:
        if s["top_count"] >= 3 and _at_least(s["top_count"], s["n"], 80):
            grouped["tag"].append(_with_choice(_tag_row(s, tags), choices))
        fit = _fit(s)
        if fit is not None:
            grouped[fit].append(_with_choice(_row(fit, s), choices))
    sender_of = {s["address"]: s for s in senders}
    for group_rows in grouped.values():
        for row in group_rows:
            mine = [tuple(t) for t in sender_tags.get(row["address"], [])]
            row["tags"] = mine
            row["defaults"] = _defaults(sender_of[row["address"]], row["action"])
            if row["action"] and mt.blocked(mine, _tag_action(row["action"])):
                row["ticked"] = False
            elif row["action"] and mt.wanted(mine, _tag_action(row["action"])):
                row["ticked"] = True
    out_groups = []
    for group in GROUP_ORDER:
        members = sorted(grouped[group], key=lambda r: (-r["count"], r["address"]))
        if members:
            out_groups.append({"key": group, "rows": members})
    return {
        "total": total,
        "senders": len(senders),
        "percent": {"trash": shares["trash"], "inbox": shares["inbox"], "archived": shares["archived"],
                    "spam": shares["spam"], "unread": _percent(sum(1 for r in rows if r["unread"]), total)},
        "spam_count": states["spam"],
        "tags_used": [{"id": label, "name": tags[label], "count": count}
                      for label, count in sorted(tag_totals.items(), key=lambda kv: (-kv[1], tags[kv[0]]))],
        "groups": out_groups,
    }


def choice_items(screen, ticked_keys):
    """What "Save my choices" saves: a ticked row is confirmed; a row ticked at the start and unticked now is refused;
    any other row saves nothing. Rows with no action save nothing."""
    items = []
    for group in screen["groups"]:
        for row in group["rows"]:
            if not row["action"]:
                continue
            if row["key"] in ticked_keys:
                status = "confirmed"
            elif row["ticked"]:
                status = "refused"
            else:
                continue
            items.append({"address": row["address"], "name": row["sender"], "action": row["action"],
                          "status": status, "seen": row["count"], "matched": row["matched"]})
    return items


def picked(screen, kind, ticked_keys):
    """The ticked rows for one button: kind "trash", "archive" or "tag"."""
    if kind not in ("trash", "archive", "tag"):
        raise ValueError("unknown button")
    out = []
    for group in screen["groups"]:
        for row in group["rows"]:
            action = row["action"] or ""
            if row["key"] in ticked_keys and (action.startswith("tag:") if kind == "tag" else action == kind):
                out.append(row)
    return out


def fresh_mails(rows, kind, replied, should_stop=None, tags=None):
    """Re-reads the mails of the rows for one button now and keeps those that still need the change:
    [(action, label or None, [mail rows])]. trash: not already in Trash or Spam, not protected, not job mail.
    archive: still in the inbox. tag: not already carrying the tag, not in Trash or Spam. A mail that is gone or
    cannot be read is skipped. tags is {address: [(col, tag, state), ...]}: a sender with "Not to do" for the action
    is left out whole; with your override (mail_tags.overridden) trash and archive ignore the protection and the
    keeping checks. Reads only."""
    wanted = {"trash": lambda r: r["action"] == "trash", "archive": lambda r: r["action"] == "archive",
              "tag": lambda r: (r["action"] or "").startswith("tag:")}
    if kind not in wanted:
        raise ValueError("unknown button")
    tags = tags or {}
    chosen = [r for r in rows if wanted[kind](r)
              and not mt.blocked(tags.get(r.get("address") or "", []), _tag_action(r["action"]))]
    ids = list(dict.fromkeys(mid for r in chosen for mid in r["ids"]))
    fetched, _missed = _fetch_all(ids, should_stop)
    by_id = {m["id"]: m for m in fetched}
    out = {}
    for row in chosen:
        label = row["action"][4:] if kind == "tag" else None
        skip_checks = kind in ("trash", "archive") and mt.overridden(tags.get(row.get("address") or "", []))
        for mid in row["ids"]:
            m = by_id.get(mid)
            if m is None:
                continue
            labels = m["labels"]
            if kind == "trash":
                keep = "TRASH" not in labels and "SPAM" not in labels and (skip_checks or not _why(m, replied))
            elif kind == "archive":
                keep = "INBOX" in labels and (skip_checks or not mail.keeping_reason(m))
            else:
                keep = label not in labels and "TRASH" not in labels and "SPAM" not in labels
            if keep:
                key = (kind if kind != "tag" else "tag", label)
                bucket = out.setdefault(key, [])
                if m["id"] not in {x["id"] for x in bucket}:
                    bucket.append(m)
    return [(key[0], key[1], mails) for key, mails in out.items() if mails]


# ---------------------------------------------------------------------------
# When it runs (kb_store meta keys: mail_account, first_look_pending, first_look_done)
# ---------------------------------------------------------------------------
def on_connected():
    """Called when Google connects. A different account starts the mail history again. Returns True when a first look
    is waiting for this account (not answered yet). A copy (read-only memory) writes nothing and waits for nothing."""
    if kb_store.read_only():
        return False
    address = account()
    known = kb_store.meta_get("mail_account")
    if known is not None and known != address:
        for key in ("mail_history_id", "mail_synced_at", "mail_learning_since"):
            kb_store.meta_delete(key)
    kb_store.meta_set("mail_account", address)
    if address != kb_store.meta_get("first_look_done"):
        kb_store.meta_set("first_look_pending", address)
    else:
        kb_store.meta_delete("first_look_pending")     # answered already: nothing waits for an old account
    return kb_store.meta_get("first_look_pending") is not None


def pending():
    """True when a first look is waiting and Google is connected (never on a copy)."""
    if kb_store.read_only():
        return False
    return kb_store.meta_get("first_look_pending") is not None and google_auth.status() == "connected"


def answered():
    """The first look ended (Save my choices or Not now): the account is answered and nothing waits.
    A copy (read-only memory) records nothing."""
    if kb_store.read_only():
        return
    address = kb_store.meta_get("first_look_pending") or kb_store.meta_get("mail_account")
    if address is None:
        try:
            address = account()
        except (google_auth.GoogleError, OSError):
            return                                  # nothing recorded; Save and Not now still work
        kb_store.meta_set("mail_account", address)
    kb_store.meta_set("first_look_done", address)
    kb_store.meta_delete("first_look_pending")
