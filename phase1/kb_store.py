"""
Friday's memory database (data\\memory.db): the things Friday knows about, the facts that link them, and word
search over those facts.

Only this file opens the database. Each operation opens its own connection, does its writes in one transaction
and closes the connection. A file that cannot be opened raises KBError; it is never deleted or recreated.

A fact is the sentence the user said, stored as it was said. Subject, link and object only help to find it.
Only current facts are returned: confirmed, and not ended by a replace.
"""

import hashlib
import json
import logging
import re
import sqlite3
import time
import unicodedata
from array import array
from collections import namedtuple
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import mail

log = logging.getLogger("kb_store")
HERE = Path(__file__).resolve().parent
PATH = HERE / "data" / "memory.db"     # read at call time, so tests can point it elsewhere
SCHEMA_VERSION = 1
PRIVATE_SOURCES = ("mail", "calendar", "browsing")  # facts from these stay local-only (never shown to Claude)
CURRENT = "l.ended_at IS NULL AND l.status = 'confirmed'"

Fact = namedtuple("Fact", "id note subject rel object source_kind created_at private")
# A browsing topic: days is a comma-separated text of distinct ISO dates; state is one of the browse states
Topic = namedtuple("Topic", "name visits days last_at state fact_id asked_day")


class KBError(Exception):
    """The memory database cannot be opened or used. The file is left as it is."""


# Words that carry no topic, in English, Hinglish and Hindi. They are dropped from searches.
STOP_WORDS = frozenset(w.casefold() for w in """
what do does did you know about the is are was were my me i a an of and or to in on at for with by from
how when where which who whom am be it its her his their our your this that tell
kya ke ka ki ko hai hain mein mera meri mere mujhe tum aap main
kaun kab kahan kaisa kaisi kaise kaunsa kaunse kis kitna kitni tak se par baare bare
क्या के का की को में मेरा मेरी मेरे मुझे तुम आप मैं है हैं और से पर बारे कौन कब कहां कैसे कैसा कैसी किस
सा ने भी यह वह तक
""".split())

SCHEMA = [
    "CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)",
    "CREATE TABLE IF NOT EXISTS thing (id INTEGER PRIMARY KEY, type TEXT, name TEXT, status TEXT, "
    "private INTEGER, source_kind TEXT, source_ref TEXT, created_at REAL)",
    "CREATE TABLE IF NOT EXISTS alias (id INTEGER PRIMARY KEY, thing_id INTEGER, text TEXT, status TEXT, "
    "private INTEGER)",
    "CREATE TABLE IF NOT EXISTS link (id INTEGER PRIMARY KEY, src INTEGER, rel TEXT, dst INTEGER NULL, "
    "note TEXT NOT NULL, status TEXT, private INTEGER, source_kind TEXT, source_ref TEXT, created_at REAL, "
    "ended_at REAL NULL)",
    # The tokenizer keeps Hindi words whole: the default one splits them into letters.
    "CREATE VIRTUAL TABLE IF NOT EXISTS search_text USING fts5(body, link_id UNINDEXED, private UNINDEXED, "
    "tokenize=\"unicode61 categories 'L* N* Co M*'\")",
    # Meaning search (M3): one embedding per fact, float32 bytes. An ordinary table; sqlite-vec only searches it.
    "CREATE TABLE IF NOT EXISTS search_vec (link_id INTEGER PRIMARY KEY, vec BLOB, private INTEGER)",
    # Mail habits (M2): senders and subjects only, never a body. thing_id stays NULL: no thing is made for a sender.
    "CREATE TABLE IF NOT EXISTS mail_sender (id INTEGER PRIMARY KEY, address TEXT UNIQUE, name TEXT, "
    "thing_id INTEGER NULL)",
    "CREATE TABLE IF NOT EXISTS mail_item (msg_id TEXT PRIMARY KEY, thread_id TEXT, sender_id INTEGER, "
    "category TEXT, subject TEXT, received_at REAL, unread INTEGER, inbox INTEGER, trash INTEGER, kind TEXT)",
    "CREATE TABLE IF NOT EXISTS mail_action (id INTEGER PRIMARY KEY, msg_id TEXT, action TEXT, actor TEXT, at REAL)",
    "CREATE INDEX IF NOT EXISTS mail_action_msg ON mail_action (msg_id)",
    "CREATE INDEX IF NOT EXISTS mail_item_thread ON mail_item (thread_id)",
    "CREATE INDEX IF NOT EXISTS mail_item_sender ON mail_item (sender_id)",
    "CREATE TABLE IF NOT EXISTS habit (id INTEGER PRIMARY KEY, sender_id INTEGER, category TEXT, action TEXT, "
    "seen INTEGER, matched INTEGER, status TEXT, UNIQUE (sender_id, category, action))",
    "CREATE TABLE IF NOT EXISTS daily_count (day TEXT, what TEXT, category TEXT, sender_id INTEGER, "
    "thing_id INTEGER, count INTEGER)",
    # Calendar (M6): one row per event series kept (its last instance), counted = the ends last counted as a meeting.
    "CREATE TABLE IF NOT EXISTS calendar_item (key TEXT PRIMARY KEY, starts REAL, ends REAL, counted REAL)",
    # SHA-256 of the source_ref of a calendar link you forgot or corrected: the same link is never written again.
    "CREATE TABLE IF NOT EXISTS calendar_forgotten (key TEXT PRIMARY KEY)",
    # The grown ontology (M7): a new type or link Gemma suggested. status: suggested, confirmed or refused. Only
    # confirmed rows are offered to the model; from_types and to_types are comma-separated text (links only).
    "CREATE TABLE IF NOT EXISTS type_def (name TEXT, kind TEXT, from_types TEXT, to_types TEXT, description TEXT, "
    "status TEXT, created_at REAL, UNIQUE(name, kind))",
    # Mail cleanup rules (M5): a confirmed habit that moves mail from now on. since starts the 7-day preview; shown is
    # the first time the preview was on screen (NULL until then).
    # Unused since the per-category rules (mail_rule_cat). Kept so an old database opens as it did.
    "CREATE TABLE IF NOT EXISTS mail_rule (sender_id INTEGER, action TEXT, since REAL, shown REAL, "
    "UNIQUE(sender_id, action))",
    # One rule per sender, category and action (category promotions, social or any). since and shown as in mail_rule.
    "CREATE TABLE IF NOT EXISTS mail_rule_cat (sender_id INTEGER, category TEXT, action TEXT, since REAL, shown REAL, "
    "UNIQUE(sender_id, category, action))",
    # Every mail a rule moved, once: msg_id is never moved again, even after you restore it (restored is set then).
    # category is the rule's category (NULL for a row written before the per-category rules: all categories).
    "CREATE TABLE IF NOT EXISTS mail_moved (msg_id TEXT PRIMARY KEY, sender_id INTEGER, action TEXT, at REAL, "
    "restored REAL, category TEXT)",
    # Sender tags: one row per sender, column and tag. col is do or not; tag is trash, archive, label:<id> or note:<text>;
    # state is on (yours or an accepted suggestion), off (a default you overrode) or refused (a rejected suggestion).
    "CREATE TABLE IF NOT EXISTS sender_tag (sender_id INTEGER, col TEXT, tag TEXT, state TEXT, "
    "UNIQUE(sender_id, col, tag))",
    # Saved habit summaries (M5b): days is the period (7, 30, 90, 180, 365); month '' is the latest, 'YYYY-MM' a monthly copy.
    "CREATE TABLE IF NOT EXISTS summary (days INTEGER, month TEXT, made_at REAL, data TEXT, UNIQUE(days, month))",
    # Browsing topics (private): visit counts and dates per topic, and where it is in learning it. Names ignore case.
    "CREATE TABLE IF NOT EXISTS browse_topic (name TEXT PRIMARY KEY COLLATE NOCASE, visits INTEGER, days TEXT, "
    "last_at REAL, state TEXT, fact_id INTEGER, asked_day TEXT)",
    # Friday-internal tags decoupled from Gmail label ids, with optional 0-or-1 mapping per provider.
    "CREATE TABLE IF NOT EXISTS friday_tag (key TEXT PRIMARY KEY, name TEXT NOT NULL, created_at REAL NOT NULL)",
    "CREATE TABLE IF NOT EXISTS tag_map (tag_key TEXT NOT NULL, provider TEXT NOT NULL, external_id TEXT NOT NULL, "
    "external_name TEXT, PRIMARY KEY (tag_key, provider))",
    # Reinforcement learning feedback per (sender, kind): negative score protects/keeps automatically.
    "CREATE TABLE IF NOT EXISTS kind_score (sender_id INTEGER NOT NULL, kind TEXT NOT NULL, "
    "score REAL NOT NULL DEFAULT 0, updates INTEGER NOT NULL DEFAULT 0, "
    "accepts INTEGER NOT NULL DEFAULT 0, rejects INTEGER NOT NULL DEFAULT 0, "
    "last_at REAL NOT NULL, PRIMARY KEY (sender_id, kind))",
]
DAY = 86400
SUBJECT_DAYS = 90            # subjects of older mail are blanked
MAIL_DAYS = 400              # mail, its actions and its daily counts older than this are deleted
FRIDAY_DAYS = 45             # Friday's own change rows older than this are deleted

_FACT_SQL = (
    "SELECT l.id, l.note, s.name, l.rel, o.name, l.source_kind, l.created_at, l.private "
    "FROM link l JOIN thing s ON s.id = l.src LEFT JOIN thing o ON o.id = l.dst"
)


# ---------------------------------------------------------------------------
# Connections
# ---------------------------------------------------------------------------
def _ensure_schema(conn):
    with conn:
        for statement in SCHEMA:
            conn.execute(statement)
        # a mail_moved table made before the per-category rules gets its category column in place
        if "category" not in {row[1] for row in conn.execute("PRAGMA table_info(mail_moved)")}:
            conn.execute("ALTER TABLE mail_moved ADD COLUMN category TEXT")
        # an existing mail_item table gets its nullable kind column in place
        if "kind" not in {row[1] for row in conn.execute("PRAGMA table_info(mail_item)")}:
            conn.execute("ALTER TABLE mail_item ADD COLUMN kind TEXT")
        # existing kind_score tables get accepts / rejects consent counters in place
        kind_score_cols = {row[1] for row in conn.execute("PRAGMA table_info(kind_score)")}
        if "accepts" not in kind_score_cols:
            conn.execute("ALTER TABLE kind_score ADD COLUMN accepts INTEGER NOT NULL DEFAULT 0")
        if "rejects" not in kind_score_cols:
            conn.execute("ALTER TABLE kind_score ADD COLUMN rejects INTEGER NOT NULL DEFAULT 0")
        # the day this memory database first counted anything: summaries are complete only from here on (M5b)
        conn.execute("INSERT INTO meta (key, value) SELECT 'counting_since', COALESCE((SELECT MIN(day) FROM daily_count "
                     "WHERE what IN ('received', 'read', 'trash', 'archive')), ?) WHERE NOT EXISTS "
                     "(SELECT 1 FROM meta WHERE key = 'counting_since')", (_day(time.time()),))
        row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if row is None:
            conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        elif row[0] != str(SCHEMA_VERSION):
            raise KBError("the memory database has a schema version this Friday does not know")


_READ_ONLY = False          # a secondary PC: every write raises KBError (sync sets it; see kb_sync.apply_at_start)
UNSENT = "memory.db.unsent"  # the memory this PC had when it became secondary (kept, never merged)
LOCAL_META = ("llama_server_path",)   # kept on this PC when a copy is restored


def set_read_only(flag):
    global _READ_ONLY
    _READ_ONLY = bool(flag)


def read_only():
    return _READ_ONLY


def _open():
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(PATH, timeout=5)
    except (OSError, sqlite3.Error) as error:
        raise KBError("the memory database cannot be opened") from error
    try:
        _ensure_schema(conn)
        if _READ_ONLY:
            conn.execute("PRAGMA query_only=ON")
    except sqlite3.Error as error:
        conn.close()
        raise KBError("the memory database cannot be read") from error
    except KBError:
        conn.close()
        raise
    return conn


@contextmanager
def _db():
    conn = _open()
    try:
        with conn:                      # commits on success, rolls back on error
            yield conn
    except sqlite3.Error as error:
        raise KBError(f"the memory database failed ({type(error).__name__})") from error
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Sync copies (kb_sync). A copy is SQLite's backup of the whole file; nothing here reads a sync folder.
# ---------------------------------------------------------------------------
def snapshot(target):
    """Copies the live database to target with SQLite's backup function."""
    conn = _open()
    dst = None
    try:
        target = Path(target)
        target.parent.mkdir(parents=True, exist_ok=True)
        dst = sqlite3.connect(target)
        conn.backup(dst)
    except (OSError, sqlite3.Error) as error:
        raise KBError("the memory copy could not be made") from error
    finally:
        if dst is not None:
            dst.close()
        conn.close()


def _layout(conn):
    tables = {}
    for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'"):
        if not name.startswith("sqlite_"):
            tables[name] = {row[1] for row in conn.execute(f'PRAGMA table_info("{name}")')}
    return tables


def unknown_layout(source):
    """True when the copy at source has a table or column that a fresh database of this Friday lacks: a newer
    Friday wrote it, so this one must not restore it."""
    fresh = sqlite3.connect(":memory:")
    try:
        for statement in SCHEMA:
            fresh.execute(statement)
        known = _layout(fresh)
    finally:
        fresh.close()
    try:
        other = sqlite3.connect(Path(source).as_uri() + "?mode=ro", uri=True)
        try:
            found = _layout(other)
        finally:
            other.close()
    except sqlite3.Error as error:
        raise KBError("the memory copy cannot be read") from error
    return any(name not in known or not (columns <= known[name]) for name, columns in found.items())


def restore_from(source):
    """Replaces the live memory with the copy at source, all at once (SQLite's backup, one transaction). This PC's
    own llama_server_path is kept. It uses its own connection, so it works while the memory is read-only; a reader
    that is already in the file makes it wait until that read ends."""
    local = {key: meta_get(key) for key in LOCAL_META}
    origin = None
    live = None
    try:
        origin = sqlite3.connect(Path(source).as_uri() + "?mode=ro", uri=True)
        origin.execute("SELECT count(*) FROM sqlite_master").fetchone()   # a damaged copy fails before anything changes
        PATH.parent.mkdir(parents=True, exist_ok=True)
        live = sqlite3.connect(PATH, timeout=5)
        origin.backup(live)
        with live:
            for key in LOCAL_META:
                live.execute("DELETE FROM meta WHERE key = ?", (key,))
                if local[key] is not None:
                    live.execute("INSERT INTO meta (key, value) VALUES (?, ?)", (key, local[key]))
    except (OSError, sqlite3.Error) as error:
        raise KBError("the memory copy could not be restored") from error
    finally:
        if origin is not None:
            origin.close()
        if live is not None:
            live.close()


def keep_unsent():
    """Keeps the memory as it is now in memory.db.unsent, or .unsent-2, -3 and so on. Never replaces a kept copy."""
    number = 1
    target = PATH.with_name(UNSENT)
    while target.exists():
        number += 1
        target = PATH.with_name(f"{UNSENT}-{number}")
    snapshot(target)
    return target


# ---------------------------------------------------------------------------
# Matching text
# ---------------------------------------------------------------------------
def _words(text):
    """The words as the search sees them: runs of letters, digits, marks and private-use characters, casefolded."""
    out, current = [], []
    for ch in str(text or ""):
        category = unicodedata.category(ch)
        if category[0] in "LNM" or category == "Co":
            current.append(ch)
        elif current:
            out.append("".join(current))
            current = []
    if current:
        out.append("".join(current))
    return [w.casefold() for w in out]


def _clean(text):
    return " ".join(str(text or "").split())


def _key(text):
    return _clean(text).casefold()


def _contains(tokens, phrase):
    n = len(phrase)
    return n > 0 and any(tokens[i:i + n] == phrase for i in range(len(tokens) - n + 1))


def _is_you(name):
    return _words(name) == ["you"]


# ---------------------------------------------------------------------------
# Things and facts
# ---------------------------------------------------------------------------
def _thing_map(conn):
    """Every name and confirmed alias, casefolded, mapped to its thing id. Open things win over private ones, then
    the first one written wins. A private Event is never matched here (calendar events are found by their source)."""
    known = {}
    for tid, name in conn.execute("SELECT id, name FROM thing WHERE NOT (private = 1 AND type = 'Event') "
                                  "ORDER BY private, id"):
        known.setdefault(_key(name), tid)
    for tid, text in conn.execute("SELECT a.thing_id, a.text FROM alias a JOIN thing t ON t.id = a.thing_id "
                                  "WHERE a.status = 'confirmed' AND NOT (t.private = 1 AND t.type = 'Event') "
                                  "ORDER BY t.private, a.id"):
        known.setdefault(_key(text), tid)
    return known


def _names(conn, tid):
    names = [r[0] for r in conn.execute("SELECT name FROM thing WHERE id = ?", (tid,))]
    names += [r[0] for r in conn.execute("SELECT text FROM alias WHERE thing_id = ? AND status = 'confirmed' "
                                         "ORDER BY id", (tid,))]
    return names


def _thing(conn, spec, known, private, source_kind, source_ref, now):
    """The id of the thing named in spec, created if no name or alias matches it. New other names become aliases."""
    name = _clean(spec.get("name"))
    if not name:
        raise ValueError("a thing needs a name")
    tid = known.get(_key(name))
    if tid is None:
        cur = conn.execute(
            "INSERT INTO thing (type, name, status, private, source_kind, source_ref, created_at) "
            "VALUES (?, ?, 'confirmed', ?, ?, ?, ?)",
            (spec.get("type") or "Topic", name, int(private), source_kind, source_ref, now))
        tid = cur.lastrowid
        known[_key(name)] = tid
    for other in spec.get("other_names") or []:
        text = _clean(other)
        if text and _key(text) not in known:
            conn.execute("INSERT INTO alias (thing_id, text, status, private) VALUES (?, ?, 'confirmed', ?)",
                         (tid, text, int(private)))
            known[_key(text)] = tid
    return tid


def _is_private(source_kind, private=None):
    """Mail and calendar facts are always private. private=True adds privacy; False or None leaves the rule as it is."""
    return source_kind in PRIVATE_SOURCES or private is True


def _refs(source_ref):
    """Source addresses as one text: a list is joined by a newline, a text is kept as it is."""
    if isinstance(source_ref, (list, tuple)):
        return "\n".join(str(r).strip() for r in source_ref if str(r).strip())
    return str(source_ref or "")


def _add(conn, parsed, said, source_kind, source_ref, now, private=None):
    """Write one fact and its search text. Returns the new link id. A web fact never adds other names."""
    private = _is_private(source_kind, private)
    known = _thing_map(conn)
    subject, obj = dict(parsed["subject"]), dict(parsed["object"])
    if source_kind == "web":
        subject["other_names"] = []
        obj["other_names"] = []
    src = _thing(conn, subject, known, private, source_kind, source_ref, now)
    dst = _thing(conn, obj, known, private, source_kind, source_ref, now)
    if source_kind == "said" and not private:
        # Saying it yourself makes a matched private Person or Project open
        conn.execute("UPDATE thing SET private = 0 WHERE id IN (?, ?) AND type IN ('Person', 'Project') "
                     "AND private = 1", (src, dst))
    cur = conn.execute(
        "INSERT INTO link (src, rel, dst, note, status, private, source_kind, source_ref, created_at, ended_at) "
        "VALUES (?, ?, ?, ?, 'confirmed', ?, ?, ?, ?, NULL)",
        (src, parsed["link"], dst, said, int(private), source_kind, source_ref, now))
    lid = cur.lastrowid
    body = " ".join([said] + _names(conn, src) + _names(conn, dst))
    conn.execute("INSERT INTO search_text (body, link_id, private) VALUES (?, ?, ?)", (body, lid, int(private)))
    return lid


def _load(conn, lid):
    row = conn.execute(_FACT_SQL + " WHERE l.id = ?", (lid,)).fetchone()
    return Fact(row[0], row[1], row[2], row[3], row[4], row[5], row[6], bool(row[7]))


def _rows(conn, sql, params):
    return [Fact(r[0], r[1], r[2], r[3], r[4], r[5], r[6], bool(r[7])) for r in conn.execute(sql, params)]


def remember(parsed, said, source_kind="said", source_ref="", now=None, private=None):
    """Save one fact. parsed is the dict from kb_ontology.extract; said is the sentence as the user said it.
    Saying exactly the same sentence again returns the fact already saved. private=True makes it private, also when
    the sentence was already saved as open; the existing fact is otherwise returned unchanged."""
    said = str(said or "").strip()
    now = time.time() if now is None else now
    refs = _refs(source_ref)
    with _db() as conn:
        # calendar and browsing facts match only when saved again by their own source; a sentence said by the user never does
        row = conn.execute(f"SELECT l.id FROM link l WHERE l.note = ? AND {CURRENT} "
                           "AND (l.source_kind != 'calendar' OR ?) AND (l.source_kind != 'browsing' OR ?) "
                           "ORDER BY l.id LIMIT 1",
                           (said, int(source_kind == "calendar"), int(source_kind == "browsing"))).fetchone()
        if row is None:
            lid = _add(conn, parsed, said, source_kind, refs, now, private)
        else:
            lid = row[0]
            if _is_private(source_kind, private):
                conn.execute("UPDATE link SET private = 1 WHERE id = ?", (lid,))
                conn.execute("UPDATE search_text SET private = 1 WHERE link_id = ?", (lid,))
                conn.execute("UPDATE search_vec SET private = 1 WHERE link_id = ?", (lid,))
        return _load(conn, lid)


def source_ref(fact_id):
    """The source addresses of a fact, one per line, or "" when it has none or does not exist."""
    with _db() as conn:
        row = conn.execute("SELECT source_ref FROM link WHERE id = ?", (int(fact_id),)).fetchone()
    return (row[0] or "") if row else ""


def site_names(urls):
    """Host names of the addresses, without www., no repeats, at most three, joined by ", "."""
    names = []
    for url in urls:
        text = str(url or "").strip()
        if not text:
            continue
        try:
            host = urlsplit(text if "://" in text else "//" + text).hostname or ""
        except ValueError:
            continue
        if host.startswith("www."):
            host = host[4:]
        if host and host not in names:
            names.append(host)
    return ", ".join(names[:3])


def get(fact_id):
    """The current fact with this id, or None."""
    with _db() as conn:
        rows = _rows(conn, _FACT_SQL + f" WHERE l.id = ? AND {CURRENT}", (fact_id,))
    return rows[0] if rows else None


def panel_facts(include_private):
    """Current facts for the memory panel, newest first, calendar facts left out. Returns (facts, hidden): when
    include_private is False the private facts are not returned and hidden counts them; otherwise hidden is 0."""
    not_calendar = "COALESCE(l.source_kind, '') != 'calendar'"
    with _db() as conn:
        hidden = 0
        if not include_private:
            hidden = conn.execute(f"SELECT COUNT(*) FROM link l WHERE {CURRENT} AND {not_calendar} "
                                  "AND l.private = 1").fetchone()[0]
        private = "" if include_private else " AND l.private = 0"
        facts = _rows(conn, _FACT_SQL + f" WHERE {CURRENT} AND {not_calendar}{private}"
                                        " ORDER BY l.created_at DESC, l.id DESC", ())
    return facts, hidden


EXPORTABLE_TYPES = ("Person", "Topic", "Preference", "Correction")


def exportable_facts():
    """Current open facts whose source is neither mail nor calendar and whose ends are both Person, Topic,
    Preference or Correction."""
    tmarks = ",".join("?" * len(EXPORTABLE_TYPES))
    smarks = ",".join("?" * len(PRIVATE_SOURCES))
    sql = (f"SELECT l.id, l.note, s.type, s.name, l.rel, o.type, o.name "
           f"FROM link l JOIN thing s ON s.id = l.src JOIN thing o ON o.id = l.dst "
           f"WHERE {CURRENT} AND l.private = 0 AND COALESCE(l.source_kind, '') NOT IN ({smarks}) "
           f"AND s.type IN ({tmarks}) AND o.type IN ({tmarks}) ORDER BY l.id")
    params = (*PRIVATE_SOURCES, *EXPORTABLE_TYPES, *EXPORTABLE_TYPES)
    with _db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [
        {
            "id": r[0],
            "note": r[1],
            "subject": {"type": r[2], "name": r[3]},
            "link": r[4],
            "object": {"type": r[5], "name": r[6]},
        }
        for r in rows
    ]


def has_sentence(note):
    """True when a current fact has this exact sentence."""
    said = str(note or "").strip()
    if not said:
        return False
    with _db() as conn:
        row = conn.execute(f"SELECT 1 FROM link l WHERE l.note = ? AND {CURRENT} LIMIT 1", (said,)).fetchone()
    return row is not None


def known_name(name):
    """True when name matches an existing thing or confirmed alias (ignoring case and extra spaces)."""
    key = _key(name)
    if not key:
        return False
    with _db() as conn:
        return key in _thing_map(conn)


def _match_ids(conn, tokens, open_only=False, types=None):
    """Ids of things whose name or confirmed alias has the words as whole words. Private Events never match.
    open_only leaves out private things and private aliases; types limits the kinds of thing."""
    phrases = {}
    for tid, name, private, kind in conn.execute("SELECT id, name, private, type FROM thing"):
        if (private and kind == "Event") or (open_only and private) or (types and kind not in types):
            continue
        if not _is_you(name):
            phrases.setdefault(tid, []).append(_words(name))
    for tid, text_, private in conn.execute("SELECT thing_id, text, private FROM alias WHERE status = 'confirmed'"):
        if tid in phrases and not (open_only and private):
            phrases[tid].append(_words(text_))
    return sorted(tid for tid, options in phrases.items() if any(_contains(tokens, p) for p in options))


def find_things(text, open_only=False):
    """Ids of the things whose name or alias appears in text as whole words, ignoring case. "You" never matches.
    open_only skips private things and private aliases."""
    tokens = _words(text)
    if not tokens:
        return []
    with _db() as conn:
        return _match_ids(conn, tokens, open_only=open_only)


def facts_about(thing_id, open_only=False):
    """Current facts in which the thing is the subject or the object. Newest first."""
    private = " AND l.private = 0" if open_only else ""
    with _db() as conn:
        return _rows(conn, _FACT_SQL + f" WHERE (l.src = ? OR l.dst = ?) AND {CURRENT}{private}"
                                       " ORDER BY l.created_at DESC, l.id DESC", (thing_id, thing_id))


def you_facts():
    """Current facts of the thing "You" (the user), newest first."""
    with _db() as conn:
        you_ids = [tid for tid, name in conn.execute("SELECT id, name FROM thing") if _is_you(name)]
        facts = []
        for tid in you_ids:
            facts += _rows(conn, _FACT_SQL + f" WHERE l.src = ? AND {CURRENT}", (tid,))
    return sorted(facts, key=lambda f: (f.created_at, f.id), reverse=True)


def search(query, limit=10, open_only=False):
    """Current facts that share a word with the query, best match first (bm25). Common words are dropped.
    A query with no usable word gives an empty list."""
    terms = list(dict.fromkeys(w for w in _words(query) if w not in STOP_WORDS))
    if not terms:
        return []
    match = " OR ".join('"' + term + '"' for term in terms)
    private = " AND l.private = 0" if open_only else ""
    sql = ("SELECT l.id, l.note, s.name, l.rel, o.name, l.source_kind, l.created_at, l.private "
           "FROM search_text JOIN link l ON l.id = search_text.link_id "
           "JOIN thing s ON s.id = l.src LEFT JOIN thing o ON o.id = l.dst "
           f"WHERE search_text MATCH ? AND {CURRENT}{private} "
           "ORDER BY bm25(search_text), l.id DESC LIMIT ?")
    with _db() as conn:
        return _rows(conn, sql, (match, int(limit)))


def forget(fact_ids):
    """Delete these facts, their search text and vectors, and the things and aliases that only they used. A calendar
    fact also takes its ended wording (same source_ref) with it, and its source_ref is remembered as forgotten.
    Returns how many of the given facts were removed."""
    ids = [int(i) for i in fact_ids]
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    with _db() as conn:
        rows = conn.execute(f"SELECT id, src, dst, source_kind, source_ref FROM link WHERE id IN ({marks})",
                            ids).fetchall()
        refs = sorted({r[4] for r in rows if r[3] == "calendar"})
        extra = []
        for ref in refs:
            _mark_forgotten(conn, ref)
        if refs:
            rmarks = ",".join("?" * len(refs))
            extra = conn.execute(f"SELECT id, src, dst FROM link WHERE source_kind = 'calendar' "
                                 f"AND source_ref IN ({rmarks}) AND id NOT IN ({marks})", [*refs, *ids]).fetchall()
        removed = conn.execute(f"DELETE FROM link WHERE id IN ({marks})", ids).rowcount
        every = [r[0] for r in rows] + [r[0] for r in extra]
        if extra:
            conn.execute(f"DELETE FROM link WHERE id IN ({','.join('?' * len(extra))})", [r[0] for r in extra])
        emarks = ",".join("?" * len(every))
        conn.execute(f"DELETE FROM search_text WHERE link_id IN ({emarks})", every)
        conn.execute(f"DELETE FROM search_vec WHERE link_id IN ({emarks})", every)
        touched = sorted({r[1] for r in rows + extra} | {r[2] for r in rows + extra if r[2] is not None})
        if touched:
            tmarks = ",".join("?" * len(touched))
            # the questions counted about these things (M5b) and their names in saved summaries go too
            _strip_summaries(conn, [r[0] for r in conn.execute(f"SELECT name FROM thing WHERE id IN ({tmarks})",
                                                               touched)])
            conn.execute(f"DELETE FROM daily_count WHERE what = 'asked' AND thing_id IN ({tmarks})", touched)
            # only the things these facts used, and only when no fact uses them any more
            used = "SELECT src FROM link UNION SELECT dst FROM link WHERE dst IS NOT NULL"
            gone = [r[0] for r in conn.execute(f"SELECT id FROM thing WHERE id IN ({tmarks}) AND id NOT IN ({used})",
                                               touched)]
            if gone:
                gmarks = ",".join("?" * len(gone))
                conn.execute(f"DELETE FROM alias WHERE thing_id IN ({gmarks})", gone)
                conn.execute(f"DELETE FROM thing WHERE id IN ({gmarks})", gone)
                conn.execute(f"DELETE FROM daily_count WHERE thing_id IN ({gmarks})", gone)
    return removed


def _topic(row):
    return Topic(row[0], row[1], row[2], row[3], row[4], row[5], row[6])


def browse_count(name, times):
    """Add one visit per time (epoch seconds) to this topic, with their local dates. A new topic starts as 'counting'.
    Returns the topic as it is now."""
    name = _clean(name)
    times = [float(t) for t in times]
    with _db() as conn:
        row = conn.execute("SELECT days, visits, last_at FROM browse_topic WHERE name = ?", (name,)).fetchone()
        if row is None:
            conn.execute("INSERT INTO browse_topic (name, visits, days, last_at, state) "
                         "VALUES (?, 0, '', NULL, 'counting')", (name,))
            row = ("", 0, None)
        dates = set(filter(None, row[0].split(",")))
        dates.update(_day(t) for t in times)
        last = max([row[2] or 0.0, *times]) if times or row[2] else None
        conn.execute("UPDATE browse_topic SET visits = ?, days = ?, last_at = ? WHERE name = ?",
                     ((row[1] or 0) + len(times), ",".join(sorted(dates)), last, name))
        return _topic(conn.execute("SELECT name, visits, days, last_at, state, fact_id, asked_day "
                                   "FROM browse_topic WHERE name = ?", (name,)).fetchone())


def browse_set(name, state, fact_id=None, asked_day=None):
    """Set a topic's state. fact_id and asked_day stay as they were when None."""
    name = _clean(name)
    with _db() as conn:
        conn.execute("INSERT OR IGNORE INTO browse_topic (name, visits, days, last_at, state) "
                     "VALUES (?, 0, '', NULL, ?)", (name, state))
        conn.execute("UPDATE browse_topic SET state = ?, fact_id = COALESCE(?, fact_id), "
                     "asked_day = COALESCE(?, asked_day) WHERE name = ?", (state, fact_id, asked_day, name))


def browse_topics(state=None):
    """Browsing topics ordered by name, all of them or only those in this state."""
    sql = "SELECT name, visits, days, last_at, state, fact_id, asked_day FROM browse_topic"
    params = []
    if state is not None:
        sql += " WHERE state = ?"
        params.append(state)
    with _db() as conn:
        return [_topic(r) for r in conn.execute(sql + " ORDER BY name COLLATE NOCASE", params)]


def forget_browsing():
    """Forget every browsing fact (current or ended) and every browsing topic. Things that other facts use stay.
    Returns how many facts were removed."""
    with _db() as conn:
        ids = [r[0] for r in conn.execute("SELECT id FROM link WHERE source_kind = 'browsing'")]
    removed = forget(ids)
    with _db() as conn:
        conn.execute("DELETE FROM browse_topic")
    return removed


def replace(fact_id, parsed, said, private=None):
    """Correct a fact: the old one is ended (kept, not overwritten), and the new one is added. Returns the new fact.
    The new one keeps the old one's privacy; private=True makes it private too."""
    now = time.time()
    with _db() as conn:
        row = conn.execute(f"SELECT l.id, l.private, l.source_kind, l.source_ref FROM link l "
                           f"WHERE l.id = ? AND {CURRENT}", (fact_id,)).fetchone()
        if row is None:
            raise KBError("there is no current fact with that id")
        if row[2] == "calendar":
            _mark_forgotten(conn, row[3])
        conn.execute("UPDATE link SET ended_at = ? WHERE id = ?", (now, fact_id))
        conn.execute("DELETE FROM search_text WHERE link_id = ?", (fact_id,))
        conn.execute("DELETE FROM search_vec WHERE link_id = ?", (fact_id,))
        lid = _add(conn, parsed, str(said or "").strip(), "said", "", now, private=bool(row[1]) or private is True)
        return _load(conn, lid)


# ---------------------------------------------------------------------------
# Meaning search (M3). Vectors come from kb_embed; this file only stores and searches them.
# ---------------------------------------------------------------------------
_vec_warned = False          # the reason meaning search is off is logged once, by its kind only


def _load_vec(conn):
    """Loads sqlite-vec into this connection. False when the package is missing or cannot load (logged once)."""
    global _vec_warned
    try:
        import sqlite_vec
        conn.enable_load_extension(True)
        try:
            sqlite_vec.load(conn)
        finally:
            conn.enable_load_extension(False)
        return True
    except Exception as error:
        if not _vec_warned:
            _vec_warned = True
            log.warning("Meaning search is off (%s)", type(error).__name__)
        return False


def has_facts():
    """True when at least one current fact is saved."""
    with _db() as conn:
        return conn.execute(f"SELECT 1 FROM link l WHERE {CURRENT} LIMIT 1").fetchone() is not None


def facts_without_vectors(limit=32):
    """Current facts that have no vector yet: [(id, note, private)], oldest first."""
    sql = (f"SELECT l.id, l.note, l.private FROM link l WHERE {CURRENT} AND NOT EXISTS "
           "(SELECT 1 FROM search_vec v WHERE v.link_id = l.id) ORDER BY l.id LIMIT ?")
    with _db() as conn:
        return [(r[0], r[1], bool(r[2])) for r in conn.execute(sql, (int(limit),))]


def save_vectors(items):
    """Stores [(link_id, vector, private)]. A fact that is no longer current gets no vector."""
    rows = [(int(lid), array("f", vec).tobytes(), int(bool(private)), int(lid)) for lid, vec, private in items]
    if not rows:
        return
    sql = ("INSERT OR REPLACE INTO search_vec (link_id, vec, private) SELECT ?, ?, ? WHERE EXISTS "
           f"(SELECT 1 FROM link l WHERE l.id = ? AND {CURRENT})")
    with _db() as conn:
        conn.executemany(sql, rows)


def search_meaning(vector, limit=10, open_only=False, min_similarity=0.35):
    """Current facts whose vector is closest to vector, best first, with similarity (1 - cosine distance) of at
    least min_similarity. open_only leaves out private facts inside the query. [] when sqlite-vec is not there."""
    blob = array("f", vector).tobytes()
    private = " AND l.private = 0" if open_only else ""
    sql = ("SELECT l.id, l.note, s.name, l.rel, o.name, l.source_kind, l.created_at, l.private, "
           "vec_distance_cosine(v.vec, ?) AS distance "
           "FROM search_vec v JOIN link l ON l.id = v.link_id "
           "JOIN thing s ON s.id = l.src LEFT JOIN thing o ON o.id = l.dst "
           f"WHERE {CURRENT}{private} ORDER BY distance LIMIT ?")
    with _db() as conn:
        if not _load_vec(conn):
            return []
        rows = conn.execute(sql, (blob, int(limit))).fetchall()
    return [Fact(r[0], r[1], r[2], r[3], r[4], r[5], r[6], bool(r[7])) for r in rows
            if 1.0 - r[8] >= min_similarity]


def meta_set(key, value):
    with _db() as conn:
        conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET "
                     "value = excluded.value", (key, str(value)))


def meta_delete(key):
    with _db() as conn:
        conn.execute("DELETE FROM meta WHERE key = ?", (key,))


# ---------------------------------------------------------------------------
# Mail habits (M2). Only mail_habits.py calls these. Senders and subjects are kept; bodies never are, and nothing
# from mail goes into search_text, thing, alias or link.
# ---------------------------------------------------------------------------
def _day(moment):
    return time.strftime("%Y-%m-%d", time.localtime(moment))


def _mail_row(r):
    raw_kind = r[8]
    kind = raw_kind if raw_kind in mail.VALID_KINDS else "other"
    return {"msg_id": r[0], "thread": r[1], "category": r[2], "address": r[3] or "", "unread": bool(r[4]),
            "inbox": bool(r[5]), "trash": bool(r[6]), "received": r[7], "kind": kind}


_MAIL_SQL = ("SELECT m.msg_id, m.thread_id, m.category, s.address, m.unread, m.inbox, m.trash, m.received_at, m.kind "
             "FROM mail_item m LEFT JOIN mail_sender s ON s.id = m.sender_id")


def meta_get(key):
    with _db() as conn:
        row = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def _sender_id(conn, address, name):
    conn.execute("INSERT INTO mail_sender (address, name, thing_id) VALUES (?, ?, NULL) "
                 "ON CONFLICT(address) DO UPDATE SET name = excluded.name", (address, name))
    return conn.execute("SELECT id FROM mail_sender WHERE address = ?", (address,)).fetchone()[0]


def _bump(conn, day, what, category, sender_id, count):
    updated = conn.execute("UPDATE daily_count SET count = count + ? WHERE day = ? AND what = ? AND category IS ? "
                           "AND sender_id IS ? AND thing_id IS NULL",
                           (count, day, what, category, sender_id)).rowcount
    if not updated:
        conn.execute("INSERT INTO daily_count (day, what, category, sender_id, thing_id, count) "
                     "VALUES (?, ?, ?, ?, NULL, ?)", (day, what, category, sender_id, count))


CONSENT_THRESHOLD = 3
_SYNC_ACTION_REWARDS = {"restore": -3.0, "trash": 1.0, "archive": 1.0}
_POLICY_SCORE_RE = re.compile(r"\(score=([+-]?\d+(?:\.\d+)?)\)")
_FTAG_FEEDBACK_RE = re.compile(r"^ftag:[a-z0-9_-]+$")
_MAIL_FEEDBACK_ONTOLOGY = (
    ("mail_sender", "type", "", "", "Email sender address for mail policy feedback."),
    ("mail_kind", "type", "", "", "Mail content kind for mail policy feedback."),
    ("keeps_mail_kind", "link", "mail_sender", "mail_kind", "Sender mail kind is kept/protected."),
    ("moves_mail_kind", "link", "mail_sender", "mail_kind", "Sender mail kind is eligible to move."),
)


def _seed_mail_feedback_ontology(conn, now=None):
    ts = time.time() if now is None else float(now)
    for name, kind, from_types, to_types, desc in _MAIL_FEEDBACK_ONTOLOGY:
        conn.execute(
            "INSERT OR IGNORE INTO type_def (name, kind, from_types, to_types, description, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'confirmed', ?)",
            (name, kind, from_types, to_types, desc, ts),
        )


def ensure_mail_feedback_ontology(now=None):
    """Seeds confirmed type_def ontology entries for mail feedback (mail_sender, mail_kind, keeps/moves links)."""
    with _db() as conn:
        _seed_mail_feedback_ontology(conn, now=now)


def _feedback_thing(conn, thing_type, name, now):
    clean = _clean(name)
    if not clean:
        raise ValueError("thing name is required")
    row = conn.execute(
        "SELECT id FROM thing WHERE type = ? AND lower(name) = lower(?) ORDER BY id LIMIT 1",
        (thing_type, clean),
    ).fetchone()
    if row is not None:
        return row[0]
    cur = conn.execute(
        "INSERT INTO thing (type, name, status, private, source_kind, source_ref, created_at) "
        "VALUES (?, ?, 'confirmed', 0, 'mail_feedback', '', ?)",
        (thing_type, clean, now),
    )
    return cur.lastrowid


def _embed_text(text, kind="document"):
    try:
        import kb_embed
        vecs = kb_embed.embed([text], kind=kind)
        return vecs[0] if vecs else None
    except Exception:
        return None


def _is_valid_feedback_kind(kind):
    return isinstance(kind, str) and (kind in mail.VALID_KINDS or _FTAG_FEEDBACK_RE.fullmatch(kind) is not None)


def _sync_kind_policy_fact_conn(conn, address, kind, score, now=None):
    addr = str(address or "").strip().lower()
    if not addr or not _is_valid_feedback_kind(kind):
        return None
    ts = time.time() if now is None else float(now)
    score_val = float(score)
    _seed_mail_feedback_ontology(conn, now=ts)
    src_id = _feedback_thing(conn, "mail_sender", addr, ts)
    dst_id = _feedback_thing(conn, "mail_kind", kind, ts)
    existing = conn.execute(
        "SELECT id, rel, note FROM link WHERE src = ? AND dst = ? "
        "AND rel IN ('keeps_mail_kind', 'moves_mail_kind') "
        "AND source_kind = 'mail_feedback' AND ended_at IS NULL ORDER BY id",
        (src_id, dst_id),
    ).fetchall()
    if score_val == 0:
        _end_links(conn, [r[0] for r in existing], ts)
        return None
    rel = "keeps_mail_kind" if score_val < 0 else "moves_mail_kind"
    note = f"{addr} {kind} policy (score={score_val:+.1f})"
    keep_row = next((r for r in existing if r[1] == rel), None)
    to_end = [r[0] for r in existing if keep_row is None or r[0] != keep_row[0]]
    _end_links(conn, to_end, ts)
    if keep_row is not None:
        link_id = keep_row[0]
        if keep_row[2] != note:
            conn.execute("UPDATE link SET note = ? WHERE id = ?", (note, link_id))
            body = " ".join([note] + _names(conn, src_id) + _names(conn, dst_id))
            conn.execute("UPDATE search_text SET body = ? WHERE link_id = ?", (body, link_id))
    else:
        cur = conn.execute(
            "INSERT INTO link (src, rel, dst, note, status, private, source_kind, source_ref, created_at, ended_at) "
            "VALUES (?, ?, ?, ?, 'confirmed', 0, 'mail_feedback', ?, ?, NULL)",
            (src_id, rel, dst_id, note, addr, ts),
        )
        link_id = cur.lastrowid
        body = " ".join([note] + _names(conn, src_id) + _names(conn, dst_id))
        conn.execute("INSERT INTO search_text (body, link_id, private) VALUES (?, ?, 0)", (body, link_id))
    return link_id, note


def sync_kind_policy_fact(address, kind, score, vector=None, now=None):
    """Creates or updates the knowledge-graph policy fact for (address, kind), superseding opposite polarity,
    and stores its vector in search_vec when provided or embeddable online. Returns link_id or None."""
    with _db() as conn:
        synced = _sync_kind_policy_fact_conn(conn, address, kind, score, now=now)
    if synced is None:
        return None
    link_id, note = synced
    vec = vector if vector is not None else _embed_text(note, kind="document")
    if vec is not None:
        save_vectors([(link_id, vec, False)])
    return link_id


def semantic_kind_examples(vector, limit=6, min_similarity=0.35):
    """Semantic lookup of mail_feedback policy facts via sqlite-vec, returning [{"address", "kind", "score"}].
    Returns [] cleanly when vector is missing or sqlite-vec is unavailable."""
    if not vector:
        return []
    try:
        facts = search_meaning(vector, limit=limit, min_similarity=min_similarity)
    except Exception:
        return []
    out = []
    for fact in facts:
        if fact.source_kind != "mail_feedback":
            continue
        match = _POLICY_SCORE_RE.search(fact.note or "")
        score = float(match.group(1)) if match else (-1.0 if fact.rel == "keeps_mail_kind" else 1.0)
        out.append({"address": fact.subject, "kind": fact.object, "score": score})
    return out


def _valid_kind_feedback(sender_id, kind):
    """Returns positive int sender_id when (sender_id, kind) is valid for kind_score, else None."""
    if not sender_id or isinstance(sender_id, bool):
        return None
    try:
        sid = int(sender_id)
    except (TypeError, ValueError):
        return None
    if sid <= 0 or not _is_valid_feedback_kind(kind):
        return None
    return sid


def _upsert_kind_score(conn, sender_id, kind, delta, now=None, accepted=None):
    sid = _valid_kind_feedback(sender_id, kind)
    if sid is None:
        return None
    ts = time.time() if now is None else float(now)
    d = float(delta)
    if accepted is None and d <= -3.0:
        accepted = False
    _seed_mail_feedback_ontology(conn, now=ts)
    if accepted is True:
        conn.execute(
            "INSERT INTO kind_score (sender_id, kind, score, updates, accepts, rejects, last_at) "
            "VALUES (?, ?, ?, 1, 1, 0, ?) "
            "ON CONFLICT(sender_id, kind) DO UPDATE SET score = kind_score.score + excluded.score, "
            "updates = kind_score.updates + 1, accepts = kind_score.accepts + 1, rejects = 0, "
            "last_at = excluded.last_at",
            (sid, kind, d, ts),
        )
    elif accepted is False:
        conn.execute(
            "INSERT INTO kind_score (sender_id, kind, score, updates, accepts, rejects, last_at) "
            "VALUES (?, ?, ?, 1, 0, 1, ?) "
            "ON CONFLICT(sender_id, kind) DO UPDATE SET score = kind_score.score + excluded.score, "
            "updates = kind_score.updates + 1, accepts = 0, rejects = kind_score.rejects + 1, "
            "last_at = excluded.last_at",
            (sid, kind, d, ts),
        )
    else:
        conn.execute(
            "INSERT INTO kind_score (sender_id, kind, score, updates, accepts, rejects, last_at) "
            "VALUES (?, ?, ?, 1, 0, 0, ?) "
            "ON CONFLICT(sender_id, kind) DO UPDATE SET score = kind_score.score + excluded.score, "
            "updates = kind_score.updates + 1, last_at = excluded.last_at",
            (sid, kind, d, ts),
        )
    row = conn.execute(
        "SELECT k.score, s.address FROM kind_score k JOIN mail_sender s ON s.id = k.sender_id "
        "WHERE k.sender_id = ? AND k.kind = ?",
        (sid, kind),
    ).fetchone()
    if row is None:
        return None
    return _sync_kind_policy_fact_conn(conn, row[1], kind, row[0], now=ts)


def record_kind_feedback(sender_id, kind, delta, now=None, accepted=None):
    """Records a reward delta and optional consent outcome for (sender_id, kind). Ignores invalid inputs."""
    if _valid_kind_feedback(sender_id, kind) is None:
        return False
    with _db() as conn:
        synced = _upsert_kind_score(conn, sender_id, kind, delta, now=now, accepted=accepted)
    if synced is not None:
        link_id, note = synced
        vec = _embed_text(note, kind="document")
        if vec is not None:
            save_vectors([(link_id, vec, False)])
    return True


def record_kind_feedback_by_address(address, kind, delta, now=None, accepted=None):
    """Resolves sender_id from mail_sender by address (skipping if missing) and records kind feedback."""
    addr = str(address or "").strip().lower()
    if not addr or _valid_kind_feedback(1, kind) is None:
        return False
    with _db() as conn:
        row = conn.execute("SELECT id FROM mail_sender WHERE lower(address) = ?", (addr,)).fetchone()
    if row is None:
        return False
    return record_kind_feedback(row[0], kind, delta, now=now, accepted=accepted)


def _consent_state(accepts, rejects, kind="", score=0.0):
    if int(rejects) >= CONSENT_THRESHOLD:
        return "suppressed"
    if kind == "other" and float(score) < 0.0 and int(accepts) >= CONSENT_THRESHOLD:
        return "graduated"
    return "ask"


def kind_consent_state(sender_id, kind):
    """Returns 'suppressed' (rejects >= 3), 'graduated' (safe keep 'other' with accepts >= 3), or 'ask'."""
    sid = _valid_kind_feedback(sender_id, kind)
    if sid is None:
        return "ask"
    with _db() as conn:
        row = conn.execute(
            "SELECT score, accepts, rejects FROM kind_score WHERE sender_id = ? AND kind = ?",
            (sid, kind),
        ).fetchone()
    if row is None:
        return "ask"
    return _consent_state(row[1], row[2], kind=kind, score=row[0])


def kind_feedback_by_address(addresses=None):
    """{(address, kind): {'score', 'accepts', 'rejects', 'state'}} joined with mail_sender."""
    sql = ("SELECT s.address, k.kind, k.score, k.accepts, k.rejects "
           "FROM kind_score k JOIN mail_sender s ON s.id = k.sender_id")
    params = []
    if addresses is not None:
        addrs = [str(a).strip().lower() for a in addresses if a]
        if not addrs:
            return {}
        sql += f" WHERE lower(s.address) IN ({','.join('?' * len(addrs))})"
        params = addrs
    with _db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {
        (addr.lower(), kind): {
            "score": float(score),
            "accepts": int(acc),
            "rejects": int(rej),
            "state": _consent_state(acc, rej, kind=kind, score=score),
        }
        for addr, kind, score, acc, rej in rows
    }


def kind_scores(sender_ids=None):
    """{(sender_id, kind): score} for recorded kind feedback, optionally filtered to sender_ids."""
    sql = "SELECT sender_id, kind, score FROM kind_score"
    params = []
    if sender_ids is not None:
        ids = [int(i) for i in sender_ids if i and not isinstance(i, bool)]
        if not ids:
            return {}
        sql += f" WHERE sender_id IN ({','.join('?' * len(ids))})"
        params = ids
    with _db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {(sid, kind): float(score) for sid, kind, score in rows}


def kind_scores_by_address(addresses=None):
    """{(address, kind): score} joined with mail_sender, optionally filtered to addresses."""
    sql = "SELECT s.address, k.kind, k.score FROM kind_score k JOIN mail_sender s ON s.id = k.sender_id"
    params = []
    if addresses is not None:
        addrs = [str(a).strip().lower() for a in addresses if a]
        if not addrs:
            return {}
        sql += f" WHERE lower(s.address) IN ({','.join('?' * len(addrs))})"
        params = addrs
    with _db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return {(addr.lower(), kind): float(score) for addr, kind, score in rows}


def is_kind_protected(sender_id, kind):
    """True when (sender_id, kind) has a negative feedback score (score < 0)."""
    sid = _valid_kind_feedback(sender_id, kind)
    if sid is None:
        return False
    with _db() as conn:
        row = conn.execute("SELECT score FROM kind_score WHERE sender_id = ? AND kind = ?", (sid, kind)).fetchone()
    return row is not None and float(row[0]) < 0.0


def recent_kind_examples(limit=6):
    """Recent kind feedback rows [{"address", "kind", "score"}] joined with mail_sender, newest first."""
    n = max(0, int(limit))
    if n == 0:
        return []
    with _db() as conn:
        rows = conn.execute(
            "SELECT s.address, k.kind, k.score FROM kind_score k "
            "JOIN mail_sender s ON s.id = k.sender_id "
            "ORDER BY k.last_at DESC, k.sender_id DESC, k.kind ASC LIMIT ?",
            (n,),
        ).fetchall()
    return [{"address": addr, "kind": kind, "score": float(score)} for addr, kind, score in rows]


def write_sync(mails=(), states=(), actions=(), counts=(), meta=None):
    """One sync's writes in ONE transaction: mails (with their senders), state changes, actions by you or by Friday,
    daily counts and the sync position (meta, a dict). Nothing is written when one part fails."""
    synced_facts = []
    with _db() as conn:
        for m in mails:
            sid = _sender_id(conn, m["address"], m["name"])
            kind = m.get("kind")
            if kind not in mail.VALID_KINDS:
                kind = mail.classify_kind(m)
            conn.execute("INSERT OR REPLACE INTO mail_item (msg_id, thread_id, sender_id, category, subject, "
                         "received_at, unread, inbox, trash, kind) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (m["msg_id"], m["thread_id"], sid, m["category"], m["subject"], m["received_at"],
                          int(m["unread"]), int(m["inbox"]), int(m["trash"]), kind))
        for s in states:
            conn.execute("UPDATE mail_item SET unread = ?, inbox = ?, trash = ? WHERE msg_id = ?",
                         (int(s["unread"]), int(s["inbox"]), int(s["trash"]), s["msg_id"]))
        for a in actions:
            conn.execute("INSERT INTO mail_action (msg_id, action, actor, at) VALUES (?, ?, ?, ?)",
                         (a["msg_id"], a["action"], a["actor"], a["at"]))
            if a.get("actor") in ("you", "user"):
                act = a.get("action")
                delta = _SYNC_ACTION_REWARDS.get(act)
                if delta is not None:
                    item_row = conn.execute(
                        "SELECT sender_id, kind FROM mail_item WHERE msg_id = ?", (a["msg_id"],)
                    ).fetchone()
                    if item_row is not None and item_row[0]:
                        item_kind = item_row[1] if item_row[1] in mail.VALID_KINDS else "other"
                        accepted_flag = False if act == "restore" else None
                        synced = _upsert_kind_score(conn, item_row[0], item_kind, delta, now=a.get("at"),
                                                    accepted=accepted_flag)
                        if synced is not None:
                            synced_facts.append(synced)
                        if act == "restore" and item_kind != "offer":
                            conn.execute(
                                "UPDATE kind_score SET accepts = 0, rejects = rejects + 1, last_at = ? "
                                "WHERE sender_id = ? AND kind = 'offer'",
                                (float(a["at"]) if a.get("at") is not None else time.time(), item_row[0]),
                            )
        for c in counts:
            row = conn.execute("SELECT id FROM mail_sender WHERE address = ?", (c["address"],)).fetchone()
            _bump(conn, c["day"], c["what"], c["category"], row[0] if row else None, c["n"])
        for key, value in (meta or {}).items():
            conn.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET "
                         "value = excluded.value", (key, str(value)))
    for link_id, note in synced_facts:
        vec = _embed_text(note, kind="document")
        if vec is not None:
            save_vectors([(link_id, vec, False)])


def mail_known(msg_ids):
    """{msg_id: row} for the mails already saved among msg_ids."""
    ids = list(dict.fromkeys(msg_ids))
    found = {}
    with _db() as conn:
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            marks = ",".join("?" * len(chunk))
            for r in conn.execute(f"{_MAIL_SQL} WHERE m.msg_id IN ({marks})", chunk):
                found[r[0]] = _mail_row(r)
    return found


def mails_in_threads(thread_ids):
    ids = list(dict.fromkeys(thread_ids))
    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    with _db() as conn:
        return [r[0] for r in conn.execute(f"SELECT msg_id FROM mail_item WHERE thread_id IN ({marks})", ids)]


def known_mails_since(since, limit):
    """Saved mails that arrived at or after since and are not in Trash, newest first."""
    with _db() as conn:
        return [_mail_row(r) for r in conn.execute(f"{_MAIL_SQL} WHERE m.received_at >= ? AND m.trash = 0 "
                                                   "ORDER BY m.received_at DESC LIMIT ?", (since, int(limit)))]


def backfill_mail_kinds(classifier=None):
    """Backfills kind on mail_item rows where kind IS NULL and subject is still present (non-null/non-empty)."""
    classify = classifier or mail.classify_kind
    with _db() as conn:
        rows = conn.execute(
            "SELECT m.msg_id, m.category, m.subject, s.address, s.name "
            "FROM mail_item m LEFT JOIN mail_sender s ON s.id = m.sender_id "
            "WHERE m.kind IS NULL AND m.subject IS NOT NULL AND m.subject != ''"
        ).fetchall()
        updates = []
        for msg_id, category, subject, address, name in rows:
            kind = classify({"msg_id": msg_id, "category": category, "subject": subject,
                             "address": address or "", "sender": name or ""})
            if kind not in mail.VALID_KINDS:
                kind = "other"
            updates.append((kind, msg_id))
        if updates:
            conn.executemany("UPDATE mail_item SET kind = ? WHERE msg_id = ?", updates)
        return len(updates)


def friday_ids_since(since):
    """The mail ids Friday changed at or after since (its own changes are never counted as yours)."""
    with _db() as conn:
        return {r[0] for r in conn.execute("SELECT DISTINCT msg_id FROM mail_action "
                                           "WHERE actor = 'friday' AND at >= ?", (since,))}


def add_friday_changes(msg_ids, at):
    """Record that Friday is about to change these mails. Written before Google is called."""
    with _db() as conn:
        conn.executemany("INSERT INTO mail_action (msg_id, action, actor, at) VALUES (?, 'change', 'friday', ?)",
                         [(m, at) for m in msg_ids])


ASKED_TYPES = ("Person", "Project", "Topic")


def _strings(value):
    """Every text inside a stored summary (parsed JSON), casefolded."""
    if isinstance(value, str):
        yield value.casefold()
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _strip_summaries(conn, names):
    """Deletes the saved summaries that name one of these (a forgotten sender or thing). Recompute writes them again
    from the counts that are left. Only whole names count: a name inside another word does not match."""
    wanted = {n.casefold() for n in names if n and n.strip() and not _is_you(n)}
    if not wanted:
        return
    for rid, data in conn.execute("SELECT rowid, data FROM summary").fetchall():
        try:
            found = set(_strings(json.loads(data or "null")))
        except ValueError:
            found = {(data or "").casefold()}
        if found & wanted:
            conn.execute("DELETE FROM summary WHERE rowid = ?", (rid,))


def _bump_asked(conn, day, tid):
    updated = conn.execute("UPDATE daily_count SET count = count + 1 WHERE day = ? AND what = 'asked' "
                           "AND thing_id = ? AND category IS NULL AND sender_id IS NULL", (day, tid)).rowcount
    if not updated:
        conn.execute("INSERT INTO daily_count (day, what, category, sender_id, thing_id, count) "
                     "VALUES (?, 'asked', NULL, NULL, ?, 1)", (day, tid))


def count_asked(text, now):
    """Counts one 'asked' for each Person, Project or Topic the request names (whole words, once per request).
    Called once per typed or spoken request, never for Friday's replies. Never raises: returns how many were counted.
    A read-only memory (a secondary PC) counts nothing and logs nothing."""
    if _READ_ONLY:
        return 0
    try:
        tokens = _words(text)
        if not tokens:
            return 0
        with _db() as conn:
            ids = _match_ids(conn, tokens, types=ASKED_TYPES)
            for tid in ids:
                _bump_asked(conn, _day(now), tid)
        return len(ids)
    except Exception as error:
        log.warning("Counting a request failed (%s)", type(error).__name__)
        return 0


def counting_since():
    """The day this memory started counting (set when the database is first opened), or None."""
    return meta_get("counting_since")


def period_figures(start, end):
    """What was counted from start to end (days as YYYY-MM-DD, both included), read from daily_count only."""
    actions = "('received', 'read', 'trash', 'archive')"
    with _db() as conn:
        mail = {w: n for w, n in conn.execute(
            f"SELECT what, SUM(count) FROM daily_count WHERE day >= ? AND day <= ? AND what IN {actions} "
            "GROUP BY what", (start, end))}
        by_category = {}
        for category, what, n in conn.execute(
                f"SELECT category, what, SUM(count) FROM daily_count WHERE day >= ? AND day <= ? "
                f"AND what IN {actions} AND category IS NOT NULL GROUP BY category, what", (start, end)):
            row = by_category.setdefault(category, {"received": 0, "read": 0, "trash": 0, "archive": 0})
            row[what] = n
        top = [{"name": name, "count": n} for name, n in conn.execute(
            "SELECT COALESCE(NULLIF(m.name, ''), m.address), SUM(d.count) FROM daily_count d "
            "JOIN mail_sender m ON m.id = d.sender_id WHERE d.day >= ? AND d.day <= ? AND d.what IN " + actions +
            " GROUP BY d.sender_id ORDER BY SUM(d.count) DESC, 1 LIMIT 3", (start, end))]
        meetings = conn.execute("SELECT COALESCE(SUM(count), 0) FROM daily_count WHERE what = 'meeting' "
                                "AND day >= ? AND day <= ?", (start, end)).fetchone()[0]
        with_ = [name for name, _n in conn.execute(
            "SELECT t.name, SUM(d.count) FROM daily_count d JOIN thing t ON t.id = d.thing_id "
            "WHERE d.what = 'meeting' AND d.day >= ? AND d.day <= ? GROUP BY d.thing_id "
            "ORDER BY SUM(d.count) DESC, 1 LIMIT 3", (start, end))]
        asked_rows = conn.execute(
            "SELECT t.name, SUM(d.count) FROM daily_count d JOIN thing t ON t.id = d.thing_id "
            "WHERE d.what = 'asked' AND d.day >= ? AND d.day <= ? GROUP BY d.thing_id "
            "ORDER BY SUM(d.count) DESC, 1 LIMIT 3", (start, end)).fetchall()
        asked_total = conn.execute("SELECT COALESCE(SUM(count), 0) FROM daily_count WHERE what = 'asked' "
                                   "AND day >= ? AND day <= ?", (start, end)).fetchone()[0]
    return {"mail": {"received": mail.get("received", 0), "read": mail.get("read", 0),
                     "trash": mail.get("trash", 0), "archive": mail.get("archive", 0), "top": top,
                     "by_category": by_category},
            "meetings": {"count": meetings, "with": with_},
            "asked": [name for name, _n in asked_rows], "asked_total": asked_total}


def summary_has(days, month):
    with _db() as conn:
        return conn.execute("SELECT 1 FROM summary WHERE days = ? AND month = ?", (days, month)).fetchone() is not None


def summary_put(days, month, made_at, data):
    with _db() as conn:
        conn.execute("INSERT OR REPLACE INTO summary (days, month, made_at, data) VALUES (?, ?, ?, ?)",
                     (days, month, made_at, data))


def summary_prune(oldest_month):
    """Deletes the monthly copies older than oldest_month ('YYYY-MM'). The latest rows ('') are kept."""
    with _db() as conn:
        conn.execute("DELETE FROM summary WHERE month != '' AND month < ?", (oldest_month,))


def recount_habits():
    """Rebuilds the counts per sender and category: mails held (seen) and mails you trashed or archived (matched).
    A habit that is already suggested, confirmed, refused or paused keeps its status."""
    with _db() as conn:
        conn.execute("DELETE FROM habit WHERE status = 'counting'")
        pairs = conn.execute("SELECT DISTINCT sender_id, category FROM mail_item "
                             "WHERE sender_id IS NOT NULL").fetchall()
        for sid, category in pairs:
            seen = conn.execute("SELECT COUNT(*) FROM mail_item WHERE sender_id = ? AND category = ?",
                                (sid, category)).fetchone()[0]
            for action in ("trash", "archive"):
                matched = conn.execute(
                    "SELECT COUNT(DISTINCT a.msg_id) FROM mail_action a JOIN mail_item m ON m.msg_id = a.msg_id "
                    "WHERE m.sender_id = ? AND m.category = ? AND a.action = ? AND a.actor = 'you'",
                    (sid, category, action)).fetchone()[0]
                conn.execute("INSERT INTO habit (sender_id, category, action, seen, matched, status) "
                             "VALUES (?, ?, ?, ?, ?, 'counting') ON CONFLICT(sender_id, category, action) "
                             "DO UPDATE SET seen = excluded.seen, matched = excluded.matched",
                             (sid, category, action, seen, matched))


def prune(now=None):
    """Blanks the subjects of mail older than 90 days; deletes mail older than 400 days with its actions and daily
    counts; deletes Friday's change rows older than 45 days."""
    now = time.time() if now is None else now
    with _db() as conn:
        conn.execute("UPDATE mail_item SET subject = '' WHERE received_at < ? AND subject != ''",
                     (now - SUBJECT_DAYS * DAY,))
        conn.execute("DELETE FROM mail_action WHERE msg_id IN "
                     "(SELECT msg_id FROM mail_item WHERE received_at < ?)", (now - MAIL_DAYS * DAY,))
        conn.execute("DELETE FROM mail_item WHERE received_at < ?", (now - MAIL_DAYS * DAY,))
        conn.execute("DELETE FROM mail_action WHERE actor = 'friday' AND at < ?", (now - FRIDAY_DAYS * DAY,))
        conn.execute("DELETE FROM daily_count WHERE day < ?", (_day(now - MAIL_DAYS * DAY),))
        conn.execute("DELETE FROM mail_moved WHERE at < ?", (now - MAIL_DAYS * DAY,))


def senders_matching(text):
    """The mail senders whose name or address has the words of text as whole words:
    [{"id", "name", "address", "mails"}], the mails counted for each."""
    want = _words(text)
    if not want:
        return []
    out = []
    with _db() as conn:
        for sid, address, name in conn.execute("SELECT id, address, name FROM mail_sender ORDER BY id").fetchall():
            if _contains(_words(name or "") + _words(address or ""), want):
                mails = conn.execute("SELECT COUNT(*) FROM mail_item WHERE sender_id = ?", (sid,)).fetchone()[0]
                out.append({"id": sid, "name": name or "", "address": address or "", "mails": mails})
    return out


def forget_senders(sender_ids):
    """Deletes these senders with their mails, what was done to those mails, their habits and daily counts.
    Returns how many mails were removed."""
    ids = [int(i) for i in sender_ids]
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    with _db() as conn:
        _strip_summaries(conn, [r[0] for r in conn.execute(
            f"SELECT name FROM mail_sender WHERE id IN ({marks}) UNION SELECT address FROM mail_sender "
            f"WHERE id IN ({marks})", ids + ids)])
        conn.execute(f"DELETE FROM mail_action WHERE msg_id IN "
                     f"(SELECT msg_id FROM mail_item WHERE sender_id IN ({marks}))", ids)
        removed = conn.execute(f"DELETE FROM mail_item WHERE sender_id IN ({marks})", ids).rowcount
        conn.execute(f"DELETE FROM habit WHERE sender_id IN ({marks})", ids)
        conn.execute(f"DELETE FROM daily_count WHERE sender_id IN ({marks})", ids)
        conn.execute(f"DELETE FROM mail_rule_cat WHERE sender_id IN ({marks})", ids)
        conn.execute(f"DELETE FROM mail_moved WHERE sender_id IN ({marks})", ids)
        conn.execute(f"DELETE FROM sender_tag WHERE sender_id IN ({marks})", ids)
        conn.execute(f"DELETE FROM kind_score WHERE sender_id IN ({marks})", ids)
        conn.execute(f"DELETE FROM mail_sender WHERE id IN ({marks})", ids)
    return removed


def sender_tags(addresses=None):
    """{address: [(col, tag, state), ...]} for the senders that have tags (only these addresses when given), sorted."""
    sql = "SELECT s.address, t.col, t.tag, t.state FROM sender_tag t JOIN mail_sender s ON s.id = t.sender_id"
    params = []
    if addresses is not None:
        params = list(addresses)
        if not params:
            return {}
        sql += f" WHERE s.address IN ({','.join('?' * len(params))})"
    out = {}
    with _db() as conn:
        for address, col, tag, state in conn.execute(sql + " ORDER BY s.address, t.col, t.tag, t.state", params):
            out.setdefault(address, []).append((col, tag, state))
    return out


def set_sender_tags(address, name, tags):
    """Replaces one sender's tags with tags, a list of (col, tag, state). The caller cleans them (mail_tags.clean)."""
    with _db() as conn:
        sid = _sender_id(conn, address, name)
        conn.execute("DELETE FROM sender_tag WHERE sender_id = ?", (sid,))
        conn.executemany("INSERT OR REPLACE INTO sender_tag (sender_id, col, tag, state) VALUES (?, ?, ?, ?)",
                         [(sid, col, tag, state) for col, tag, state in tags])


def _normalize_tag_key(key):
    slug = re.sub(r"[^a-z0-9_-]+", "-", str(key or "").strip().lower()).strip("-")
    if not slug:
        raise ValueError("invalid friday tag key")
    return slug


DEFAULT_FRIDAY_TAGS = {
    "insurance": "Insurance",
    "finance": "Finance & Receipts",
    "bills": "Bills & Utilities",
    "shopping": "Shopping",
    "travel": "Travel",
    "promotions": "Promotions",
    "social": "Social",
    "work": "Work",
    "learning": "Learning",
    "orders": "Orders",
}
_DELETED_DEFAULT_FRIDAY_TAGS_KEY = "friday_tags_deleted"


def _deleted_default_friday_tags(conn):
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (_DELETED_DEFAULT_FRIDAY_TAGS_KEY,)).fetchone()
    if not row or not row[0]:
        return set()
    try:
        items = json.loads(row[0])
        return {str(x) for x in items if isinstance(x, str)} if isinstance(items, list) else set()
    except ValueError:
        return set()


def _save_deleted_default_friday_tags(conn, deleted):
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (_DELETED_DEFAULT_FRIDAY_TAGS_KEY, json.dumps(sorted(deleted))),
    )


def ensure_default_friday_tags(now=None):
    """Seeds missing DEFAULT_FRIDAY_TAGS without overwriting user renames or re-adding deleted defaults."""
    if _READ_ONLY:
        return
    created_at = time.time() if now is None else float(now)
    with _db() as conn:
        deleted = _deleted_default_friday_tags(conn)
        for key, name in DEFAULT_FRIDAY_TAGS.items():
            if key in deleted:
                continue
            conn.execute(
                "INSERT OR IGNORE INTO friday_tag (key, name, created_at) VALUES (?, ?, ?)",
                (key, name, created_at),
            )


def list_friday_tags():
    """Returns all Friday-internal tags ordered by key."""
    with _db() as conn:
        rows = conn.execute("SELECT key, name, created_at FROM friday_tag ORDER BY key").fetchall()
    return [{"key": r[0], "name": r[1], "created_at": r[2]} for r in rows]


def upsert_friday_tag(key, name, now=None):
    """Creates or updates a Friday-internal tag with a normalized lowercase slug key."""
    norm_key = _normalize_tag_key(key)
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("friday tag name is required")
    created_at = time.time() if now is None else float(now)
    with _db() as conn:
        deleted = _deleted_default_friday_tags(conn)
        if norm_key in deleted:
            deleted.discard(norm_key)
            _save_deleted_default_friday_tags(conn, deleted)
        conn.execute(
            "INSERT INTO friday_tag (key, name, created_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET name = excluded.name",
            (norm_key, clean_name, created_at),
        )
        row = conn.execute("SELECT key, name, created_at FROM friday_tag WHERE key = ?", (norm_key,)).fetchone()
    return {"key": row[0], "name": row[1], "created_at": row[2]}


def delete_friday_tag(key):
    """Deletes a Friday-internal tag, its provider mappings, and any sender_tag references."""
    try:
        norm_key = _normalize_tag_key(key)
    except ValueError:
        return False
    with _db() as conn:
        conn.execute("DELETE FROM tag_map WHERE tag_key = ?", (norm_key,))
        conn.execute("DELETE FROM sender_tag WHERE tag = ?", (f"ftag:{norm_key}",))
        deleted = conn.execute("DELETE FROM friday_tag WHERE key = ?", (norm_key,)).rowcount
        if deleted > 0 and norm_key in DEFAULT_FRIDAY_TAGS:
            skipped = _deleted_default_friday_tags(conn)
            skipped.add(norm_key)
            _save_deleted_default_friday_tags(conn, skipped)
    return deleted > 0


def set_tag_map(tag_key, provider, external_id, external_name=None):
    """Sets the 0-or-1 provider mapping for a Friday-internal tag."""
    norm_key = _normalize_tag_key(tag_key)
    norm_provider = str(provider or "").strip().lower()
    ext_id = str(external_id or "").strip()
    if not norm_provider or not ext_id:
        raise ValueError("provider and external_id are required")
    ext_name = str(external_name).strip() if external_name is not None else None
    with _db() as conn:
        conn.execute(
            "INSERT INTO tag_map (tag_key, provider, external_id, external_name) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(tag_key, provider) DO UPDATE SET external_id = excluded.external_id, "
            "external_name = excluded.external_name",
            (norm_key, norm_provider, ext_id, ext_name),
        )
    return {"tag_key": norm_key, "provider": norm_provider, "external_id": ext_id, "external_name": ext_name}


def get_tag_maps(tag_key=None, provider=None):
    """Returns provider mappings optionally filtered by tag_key and/or provider."""
    clauses, params = [], []
    if tag_key is not None:
        try:
            norm_key = _normalize_tag_key(tag_key)
        except ValueError:
            return []
        clauses.append("tag_key = ?")
        params.append(norm_key)
    if provider is not None:
        clauses.append("provider = ?")
        params.append(str(provider).strip().lower())
    sql = "SELECT tag_key, provider, external_id, external_name FROM tag_map"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY tag_key, provider"
    with _db() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [{"tag_key": r[0], "provider": r[1], "external_id": r[2], "external_name": r[3]} for r in rows]


CHOICE_STATUSES = ("confirmed", "refused")


def _action_state(conn, sid, action):
    """The statuses of every habit row of this sender and action, as a sorted tuple (its state for a rule)."""
    return tuple(sorted(r[0] for r in conn.execute("SELECT DISTINCT status FROM habit "
                                                   "WHERE sender_id = ? AND action = ?", (sid, action))))


def save_choices(items):
    """Saves what you decided on the first look: items {"address", "name", "action", "status", "seen", "matched"}.
    action is trash, archive or tag:<label id>; status is confirmed or refused. One habit row per sender and action
    (category "any"); a later choice replaces an earlier one. A refusal refuses every habit row of that sender and
    action; a confirmation un-pauses the paused ones. A change of state drops the sender's rule, so its preview
    restarts; saying the same again keeps it."""
    with _db() as conn:
        for item in items:
            if item["status"] not in CHOICE_STATUSES:
                raise ValueError("unknown choice status")
            sid = _sender_id(conn, item["address"], item.get("name") or "")
            action = item["action"]
            before = _action_state(conn, sid, action)
            conn.execute("INSERT INTO habit (sender_id, category, action, seen, matched, status) "
                         "VALUES (?, 'any', ?, ?, ?, ?) ON CONFLICT(sender_id, category, action) DO UPDATE SET "
                         "seen = excluded.seen, matched = excluded.matched, status = excluded.status",
                         (sid, action, int(item["seen"]), int(item["matched"]), item["status"]))
            if item["status"] == "refused":
                conn.execute("UPDATE habit SET status = 'refused' WHERE sender_id = ? AND action = ?", (sid, action))
            else:
                conn.execute("UPDATE habit SET status = 'confirmed' WHERE sender_id = ? AND action = ? "
                             "AND status = 'paused'", (sid, action))
            if _action_state(conn, sid, action) != before:
                conn.execute("DELETE FROM mail_rule_cat WHERE sender_id = ? AND action = ?", (sid, action))


def choices():
    """{(address, action): status} for every confirmed or refused choice saved by save_choices."""
    with _db() as conn:
        rows = conn.execute("SELECT s.address, h.action, h.status FROM habit h "
                            "JOIN mail_sender s ON s.id = h.sender_id "
                            "WHERE h.category = 'any' AND h.status IN ('confirmed', 'refused')").fetchall()
    return {(address, action): status for address, action, status in rows}


# ---------------------------------------------------------------------------
# Mail cleanup rules (M5). A habit becomes a rule when you confirm it; the rule engine (mail_rules.py) reads these
# and writes mail_moved. Only trash and archive are rules.
# ---------------------------------------------------------------------------
RULE_ACTIONS = ("trash", "archive")
HABIT_CATEGORIES = ("promotions", "social")
HABIT_MIN_SEEN = 10
HABIT_MIN_SPAN = 7 * DAY
HABIT_STATUSES = ("counting", "suggested", "confirmed", "refused", "paused")
ASKED_STATUSES = ("suggested", "confirmed", "refused", "paused")


def habit_candidates():
    """The habits to ask about: a counting row of promotions or social mail, trashed or archived for at least 90% of
    at least 10 mails from one sender, over at least 7 days, with no reply to that sender and no habit of that sender
    and action already asked about, confirmed, refused or paused for the same category or for any."""
    out = []
    marks = ",".join("?" * len(ASKED_STATUSES))
    with _db() as conn:
        rows = conn.execute(
            "SELECT h.sender_id, s.address, s.name, h.category, h.action, h.seen, h.matched FROM habit h "
            "JOIN mail_sender s ON s.id = h.sender_id "
            "WHERE h.status = 'counting' AND h.category IN (?, ?) AND h.action IN (?, ?) "
            "AND h.seen >= ? AND h.matched * 10 >= h.seen * 9 ORDER BY h.sender_id, h.category, h.action",
            (*HABIT_CATEGORIES, *RULE_ACTIONS, HABIT_MIN_SEEN)).fetchall()
        for sid, address, name, category, action, seen, matched in rows:
            span = conn.execute("SELECT MAX(received_at) - MIN(received_at) FROM mail_item "
                                "WHERE sender_id = ? AND category = ?", (sid, category)).fetchone()[0] or 0
            if span < HABIT_MIN_SPAN:
                continue
            if conn.execute("SELECT 1 FROM mail_action a JOIN mail_item m ON m.msg_id = a.msg_id "
                            "WHERE m.sender_id = ? AND a.action = 'replied' LIMIT 1", (sid,)).fetchone():
                continue
            if conn.execute(f"SELECT 1 FROM habit WHERE sender_id = ? AND action = ? AND category IN (?, 'any') "
                            f"AND status IN ({marks}) LIMIT 1",
                            (sid, action, category, *ASKED_STATUSES)).fetchone():
                continue
            out.append({"sender_id": sid, "address": address, "name": name or "", "category": category,
                        "action": action, "seen": seen, "matched": matched})
    return out


def set_habit(sender_id, category, action, status):
    """Sets the status of one habit row (created with no counts if it is not there yet)."""
    if status not in HABIT_STATUSES:
        raise ValueError("unknown habit status")
    with _db() as conn:
        conn.execute("INSERT INTO habit (sender_id, category, action, seen, matched, status) "
                     "VALUES (?, ?, ?, 0, 0, ?) ON CONFLICT(sender_id, category, action) DO UPDATE SET "
                     "status = excluded.status", (int(sender_id), category, action, status))


def rules(now):
    """The confirmed rules, one per sender, category and action. A confirmed row of promotions or social mail is a rule
    for that category. A confirmed first-look choice (category any) is a rule for each category that has no row of its
    own for that action (a row that is confirmed, refused or paused decides that category); it lists the categories it
    does not cover in except. Within one category archive wins over trash, and a specific row over an any choice.
    Returns dicts with sender_id, address, name, action, category ("promotions", "social" or "any"), categories (set),
    except (set), since and shown. A rule without a mail_rule_cat row gets one with since=now; rows of rules that no
    longer apply are deleted."""
    out = []
    with _db() as conn:
        status = {(sid, action, category): st for sid, action, category, st in conn.execute(
            "SELECT sender_id, action, category, status FROM habit "
            "WHERE action IN (?, ?) AND category IN ('promotions', 'social', 'any')", RULE_ACTIONS)}
        names = {sid: (address, name or "") for sid, address, name in conn.execute(
            "SELECT id, address, name FROM mail_sender")}
        covering = {}                                    # (sender, category) -> [(action, kind)]
        for (sid, action, category), st in status.items():
            if st == "confirmed" and category in HABIT_CATEGORIES:
                covering.setdefault((sid, category), []).append((action, "habit"))
        for (sid, action, category), st in status.items():
            if category != "any" or st != "confirmed":
                continue
            own = {c for c in HABIT_CATEGORIES if status.get((sid, action, c)) in ("confirmed", "refused", "paused")}
            for c in HABIT_CATEGORIES:
                if c not in own:
                    covering.setdefault((sid, c), []).append((action, "any"))
        won = {}                                         # (sender, action, kind) -> categories it decides
        for (sid, category), options in covering.items():
            action, kind = min(options, key=lambda option: 0 if option[0] == "archive" else 1)
            won.setdefault((sid, action, kind), set()).add(category)
        found = []
        for (sid, action, kind), categories in won.items():
            if sid not in names:
                continue
            address, name = names[sid]
            if kind == "habit":
                for category in categories:
                    found.append({"sender_id": sid, "address": address, "name": name, "action": action,
                                  "category": category, "categories": {category}, "except": set()})
            else:
                found.append({"sender_id": sid, "address": address, "name": name, "action": action,
                              "category": "any", "categories": {"any"},
                              "except": set(HABIT_CATEGORIES) - categories})
        keys = {(entry["sender_id"], entry["category"], entry["action"]) for entry in found}
        if not _READ_ONLY:               # a copy keeps its rule rows as they are; the preview starts from now
            for sid, category, action in conn.execute("SELECT sender_id, category, action FROM mail_rule_cat").fetchall():
                if (sid, category, action) not in keys:
                    conn.execute("DELETE FROM mail_rule_cat WHERE sender_id = ? AND category = ? AND action = ?",
                                 (sid, category, action))
        for entry in sorted(found, key=lambda e: (e["sender_id"], e["category"], e["action"])):
            if not _READ_ONLY:
                conn.execute("INSERT OR IGNORE INTO mail_rule_cat (sender_id, category, action, since, shown) "
                             "VALUES (?, ?, ?, ?, NULL)", (entry["sender_id"], entry["category"], entry["action"], now))
            row = conn.execute("SELECT since, shown FROM mail_rule_cat WHERE sender_id = ? AND category = ? "
                               "AND action = ?", (entry["sender_id"], entry["category"], entry["action"])).fetchone()
            since, shown = row if row is not None else (now, None)
            out.append(dict(entry, since=since, shown=shown))
    return out


def paused_rules():
    """One entry per sender, category and action that has a paused habit row: sender_id, address, name, category,
    action. A category of "any" is a first-look choice."""
    with _db() as conn:
        rows = conn.execute("SELECT DISTINCT h.sender_id, s.address, s.name, h.category, h.action FROM habit h "
                            "JOIN mail_sender s ON s.id = h.sender_id "
                            "WHERE h.status = 'paused' AND h.action IN (?, ?) "
                            "AND h.category IN ('promotions', 'social', 'any') "
                            "ORDER BY h.sender_id, h.category, h.action", RULE_ACTIONS).fetchall()
    return [{"sender_id": sid, "address": address, "name": name or "", "category": category, "action": action}
            for sid, address, name, category, action in rows]


def mark_rules_shown(keys, now):
    """Records that the preview of each (sender_id, category, action) was on screen (the first time only)."""
    with _db() as conn:
        for sid, category, action in keys:
            conn.execute("UPDATE mail_rule_cat SET shown = COALESCE(shown, ?) "
                         "WHERE sender_id = ? AND category = ? AND action = ?", (now, int(sid), category, action))


def add_moved(rows, now):
    """Records mails a rule moved: rows are (msg_id, sender_id, action, category), the category of the rule. A mail
    already recorded keeps its first row."""
    with _db() as conn:
        conn.executemany("INSERT OR IGNORE INTO mail_moved (msg_id, sender_id, action, at, restored, category) "
                         "VALUES (?, ?, ?, ?, NULL, ?)",
                         [(mid, int(sid), action, now, category) for mid, sid, action, category in rows])


def moved_since(since):
    """The mails moved at or after since: dicts msg_id, sender_id, action, at, restored, category."""
    with _db() as conn:
        rows = conn.execute("SELECT msg_id, sender_id, action, at, restored, category FROM mail_moved WHERE at >= ? "
                            "ORDER BY at", (since,)).fetchall()
    return [{"msg_id": mid, "sender_id": sid, "action": action, "at": at, "restored": restored, "category": category}
            for mid, sid, action, at, restored, category in rows]


def moved_ids():
    """Every mail id a rule has moved (kept after a restore, so it is never moved again)."""
    with _db() as conn:
        return {r[0] for r in conn.execute("SELECT msg_id FROM mail_moved")}


def mark_restored(msg_id, now):
    """You restored a mail a rule moved: it is marked restored, the habit row of that sender, action and category
    becomes paused, and that rule's mail_rule_cat row goes. A mail with no category (moved before the per-category
    rules) pauses every category of that sender and action. An unknown id does nothing."""
    with _db() as conn:
        row = conn.execute("SELECT sender_id, action, category FROM mail_moved WHERE msg_id = ?", (msg_id,)).fetchone()
        if row is None:
            return
        sid, action, category = row
        conn.execute("UPDATE mail_moved SET restored = ? WHERE msg_id = ?", (now, msg_id))
        if category is None:
            conn.execute("UPDATE habit SET status = 'paused' WHERE sender_id = ? AND action = ? "
                         "AND status = 'confirmed'", (sid, action))
            conn.execute("DELETE FROM mail_rule_cat WHERE sender_id = ? AND action = ?", (sid, action))
        else:
            conn.execute("UPDATE habit SET status = 'paused' WHERE sender_id = ? AND action = ? AND category = ? "
                         "AND status = 'confirmed'", (sid, action, category))
            conn.execute("DELETE FROM mail_rule_cat WHERE sender_id = ? AND action = ? AND category = ?",
                         (sid, action, category))


def resume_rule(sender_id, action, yes, category=None):
    """Your answer to a paused rule: yes confirms it again (a new preview starts), no refuses it. category None is every
    category of that sender and action; a category touches only its own row."""
    status = "confirmed" if yes else "refused"
    sid = int(sender_id)
    with _db() as conn:
        if category is None:
            conn.execute("UPDATE habit SET status = ? WHERE sender_id = ? AND action = ? AND status = 'paused'",
                         (status, sid, action))
            conn.execute("DELETE FROM mail_rule_cat WHERE sender_id = ? AND action = ?", (sid, action))
        else:
            conn.execute("UPDATE habit SET status = ? WHERE sender_id = ? AND action = ? AND category = ? "
                         "AND status = 'paused'", (status, sid, action, category))
            conn.execute("DELETE FROM mail_rule_cat WHERE sender_id = ? AND action = ? AND category = ?",
                         (sid, action, category))


# ---------------------------------------------------------------------------
# Calendar (M6). apply_calendar is the only writer of source_kind 'calendar' rows. Each event series is one
# Event thing (found by source_ref "cal:<key>"); each guest is a private Person found by a confirmed address alias.
# Link refs: "cal:<key>|<address>" (attends) and "cal:<key>|about|<project thing id>" (about).
# ---------------------------------------------------------------------------
CAL_MAX_GUESTS = 20
CAL_KEEP_DAYS = 90
MEETING_KEEP_DAYS = 396      # meeting counts are kept 13 months
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December")


def _cal_key(ref):
    text = str(ref or "")
    return text[4:].split("|", 1)[0] if text.startswith("cal:") else None


def _digest(ref):
    return hashlib.sha256(str(ref).encode("utf-8")).hexdigest()


def _mark_forgotten(conn, ref):
    conn.execute("INSERT OR IGNORE INTO calendar_forgotten (key) VALUES (?)", (_digest(ref),))


def _forgotten(conn, ref):
    return conn.execute("SELECT 1 FROM calendar_forgotten WHERE key = ?", (_digest(ref),)).fetchone() is not None


def _date_text(moment):
    day = time.localtime(moment)
    return f"{day.tm_mday} {MONTHS[day.tm_mon - 1]} {day.tm_year}"


def _guests(event):
    """The other guests as (address, name), each address once. "me" guests are left out."""
    out, seen = [], set()
    for person in event.get("people") or []:
        if not isinstance(person, dict) or person.get("me"):
            continue
        address = str(person.get("address") or "").strip().lower()
        if not address or address in seen:
            continue
        seen.add(address)
        out.append((address, _clean(person.get("name"))))
    return out


def _person_id(conn, address):
    row = conn.execute("SELECT a.thing_id FROM alias a JOIN thing t ON t.id = a.thing_id "
                       "WHERE a.status = 'confirmed' AND lower(a.text) = ? AND t.type = 'Person' "
                       "ORDER BY a.id LIMIT 1", (address,)).fetchone()
    return row[0] if row else None


def _new_person(conn, address, name, source_ref, now):
    """A private Person for a guest with no known address, plus a suggested alias on each existing Person whose
    name or confirmed alias is the display name or its first word. The suggestion is never used by a lookup."""
    display = name or address
    pid = conn.execute("INSERT INTO thing (type, name, status, private, source_kind, source_ref, created_at) "
                       "VALUES ('Person', ?, 'confirmed', 1, 'calendar', ?, ?)", (display, source_ref, now)).lastrowid
    conn.execute("INSERT INTO alias (thing_id, text, status, private) VALUES (?, ?, 'confirmed', 1)", (pid, address))
    if conn.execute("SELECT 1 FROM alias WHERE lower(text) = ? AND status IN ('suggested', 'refused')",
                    (address,)).fetchone() is None:
        words = display.split()
        wanted = {_key(display), _key(words[0]) if words else ""} - {""}
        for tid, tname in conn.execute("SELECT id, name FROM thing WHERE type = 'Person' AND id != ? ORDER BY id",
                                       (pid,)).fetchall():
            names = [tname] + [r[0] for r in conn.execute(
                "SELECT text FROM alias WHERE thing_id = ? AND status = 'confirmed'", (tid,))]
            if any(_key(n) in wanted for n in names):
                conn.execute("INSERT INTO alias (thing_id, text, status, private) VALUES (?, ?, 'suggested', 1)",
                             (tid, address))
    return pid


def _event_id(conn, key):
    row = conn.execute("SELECT id FROM thing WHERE type = 'Event' AND source_kind = 'calendar' AND source_ref = ? "
                       "ORDER BY id LIMIT 1", ("cal:" + key,)).fetchone()
    return row[0] if row else None


def _cal_links_by_key(conn):
    """Current calendar links grouped by event key: (id, rel, src, dst, note, source_ref)."""
    out = {}
    for row in conn.execute("SELECT id, rel, src, dst, note, source_ref FROM link "
                            "WHERE source_kind = 'calendar' AND ended_at IS NULL ORDER BY id"):
        out.setdefault(_cal_key(row[5]), []).append(row)
    return out


def _wanted_links(conn, key, title, starts, guests):
    """The links this event should have now, as dicts. Forgotten links are left out; a new person has no id yet."""
    date = _date_text(starts)
    out = []
    if len(guests) <= CAL_MAX_GUESTS:
        for address, name in guests:
            ref = f"cal:{key}|{address}"
            if _forgotten(conn, ref):
                continue
            pid = _person_id(conn, address)
            shown = conn.execute("SELECT name FROM thing WHERE id = ?", (pid,)).fetchone()[0] if pid else (name or address)
            out.append({"ref": ref, "rel": "attends", "pid": pid, "address": address, "name": name,
                        "note": f"{shown} attends {title} on {date}."})
    words = _words(title)
    for pid, pname in _ids_and_names(conn, words):
        ref = f"cal:{key}|about|{pid}"
        if not _forgotten(conn, ref):
            out.append({"ref": ref, "rel": "about", "pid": pid, "address": "", "name": "",
                        "note": f"{title} on {date} is about {pname}."})
    return out


def _ids_and_names(conn, words):
    """Projects whose name or alias is in the words of a title, as (id, name)."""
    if not words:
        return []
    out = []
    for tid in _match_ids(conn, words, types=("Project",)):
        out.append((tid, conn.execute("SELECT name FROM thing WHERE id = ?", (tid,)).fetchone()[0]))
    return out


def _write_link(conn, rel, src, dst, note, ref, now):
    lid = conn.execute("INSERT INTO link (src, rel, dst, note, status, private, source_kind, source_ref, created_at, "
                       "ended_at) VALUES (?, ?, ?, ?, 'confirmed', 1, 'calendar', ?, ?, NULL)",
                       (src, rel, dst, note, ref, now)).lastrowid
    body = " ".join([note] + _names(conn, src) + _names(conn, dst))
    conn.execute("INSERT INTO search_text (body, link_id, private) VALUES (?, ?, 1)", (body, lid))


def _end_links(conn, lids, now):
    if not lids:
        return
    marks = ",".join("?" * len(lids))
    conn.execute(f"UPDATE link SET ended_at = ? WHERE id IN ({marks})", [now, *lids])
    conn.execute(f"DELETE FROM search_text WHERE link_id IN ({marks})", lids)
    conn.execute(f"DELETE FROM search_vec WHERE link_id IN ({marks})", lids)


def _delete_links(conn, lids):
    if not lids:
        return
    marks = ",".join("?" * len(lids))
    conn.execute(f"DELETE FROM search_text WHERE link_id IN ({marks})", lids)
    conn.execute(f"DELETE FROM search_vec WHERE link_id IN ({marks})", lids)
    conn.execute(f"DELETE FROM link WHERE id IN ({marks})", lids)


def _apply_event(conn, event, current, now):
    key = _clean(event.get("key"))
    title = _clean(event.get("title")) or "(no title)"
    starts, ends = float(event["starts"]), float(event["ends"])
    wanted = {}
    for w in _wanted_links(conn, key, title, starts, _guests(event)):
        wanted.setdefault(w["ref"], w)
    kept, ended = set(), []
    for lid, _rel, _src, _dst, note, ref in current:
        w = wanted.get(ref)
        if w is not None and w["note"] == note and ref not in kept:
            kept.add(ref)
        else:
            ended.append(lid)          # guest removed, project no longer matches, or the wording changed
    _end_links(conn, ended, now)
    if not wanted:                     # not kept: nobody else and no project
        conn.execute("DELETE FROM calendar_item WHERE key = ?", (key,))
        return
    todo = [w for ref, w in wanted.items() if ref not in kept]
    eid = _event_id(conn, key)
    if eid is None and todo:
        eid = conn.execute("INSERT INTO thing (type, name, status, private, source_kind, source_ref, created_at) "
                           "VALUES ('Event', ?, 'confirmed', 1, 'calendar', ?, ?)",
                           (title, "cal:" + key, now)).lastrowid
    elif eid is not None:
        conn.execute("UPDATE thing SET name = ? WHERE id = ? AND name != ?", (title, eid, title))
    for w in todo:
        if w["rel"] == "attends":
            pid = w["pid"] or _new_person(conn, w["address"], w["name"], w["ref"], now)
            _write_link(conn, "attends", pid, eid, w["note"], w["ref"], now)
        else:
            _write_link(conn, "about", eid, w["pid"], w["note"], w["ref"], now)
    conn.execute("INSERT INTO calendar_item (key, starts, ends, counted) VALUES (?, ?, ?, NULL) "
                 "ON CONFLICT(key) DO UPDATE SET starts = excluded.starts, ends = excluded.ends", (key, starts, ends))


def _bump_meeting(conn, day, pid):
    updated = conn.execute("UPDATE daily_count SET count = count + 1 WHERE day = ? AND what = 'meeting' "
                           "AND thing_id = ? AND category IS NULL AND sender_id IS NULL", (day, pid)).rowcount
    if not updated:
        conn.execute("INSERT INTO daily_count (day, what, category, sender_id, thing_id, count) "
                     "VALUES (?, 'meeting', NULL, NULL, ?, 1)", (day, pid))


def _count_meetings(conn, now):
    """Each finished meeting counts once for each person it has a current attends link to: on the day it ended."""
    due = conn.execute("SELECT key, ends FROM calendar_item WHERE ends < ? AND (counted IS NULL OR counted < ends)",
                       (now,)).fetchall()
    for key, ends in due:
        eid = _event_id(conn, key)
        if eid is not None:
            for (pid,) in conn.execute("SELECT DISTINCT src FROM link WHERE rel = 'attends' AND dst = ? "
                                       "AND source_kind = 'calendar' AND ended_at IS NULL", (eid,)).fetchall():
                _bump_meeting(conn, _day(ends), pid)
        conn.execute("UPDATE calendar_item SET counted = ? WHERE key = ?", (ends, key))


def _end_absent(conn, event_keys, links, start, end, now):
    """The read covers every event that overlaps start..end, so a stored item that overlaps it and is not in the read
    was cancelled (or declined): its links end and it is dropped, past or future. Items that ended before start stay."""
    rows = conn.execute("SELECT key, starts FROM calendar_item WHERE ends > ? AND starts <= ?",
                        (start, end)).fetchall()
    for key, _starts in rows:
        if key in event_keys:
            continue
        _end_links(conn, [row[0] for row in links.get(key, [])], now)
        conn.execute("DELETE FROM calendar_item WHERE key = ?", (key,))


def _prune_calendar(conn, now):
    cut = now - CAL_KEEP_DAYS * DAY
    old = {r[0] for r in conn.execute("SELECT key FROM calendar_item WHERE ends < ?", (cut,))}
    doomed = [lid for lid, ref, ended in conn.execute(
        "SELECT id, source_ref, ended_at FROM link WHERE source_kind = 'calendar'").fetchall()
        if (ended is not None and ended < cut) or _cal_key(ref) in old]
    _delete_links(conn, doomed)
    conn.execute("DELETE FROM calendar_item WHERE ends < ?", (cut,))
    conn.execute("DELETE FROM thing WHERE type = 'Event' AND source_kind = 'calendar' AND id NOT IN "
                 "(SELECT src FROM link UNION SELECT dst FROM link WHERE dst IS NOT NULL)")
    conn.execute("DELETE FROM daily_count WHERE what = 'meeting' AND day < ?",
                 (_day(now - MEETING_KEEP_DAYS * DAY),))
    orphan = ("SELECT id FROM thing WHERE type = 'Person' AND source_kind = 'calendar' AND private = 1 "
              "AND id NOT IN (SELECT src FROM link UNION SELECT dst FROM link WHERE dst IS NOT NULL) "
              "AND id NOT IN (SELECT thing_id FROM daily_count WHERE thing_id IS NOT NULL)")
    conn.execute(f"DELETE FROM alias WHERE thing_id IN ({orphan})")
    conn.execute(f"DELETE FROM thing WHERE id IN ({orphan})")


def apply_calendar(events, start, end, now):
    """Brings the calendar facts in line with one read of events (from start to end, one per series), in ONE
    transaction. Meetings that ended are counted before and after the write. Nothing is written if one part fails."""
    now = float(now)
    with _db() as conn:
        links = _cal_links_by_key(conn)
        keys = {_clean(event.get("key")) for event in events}
        _end_absent(conn, keys, links, start, end, now)    # first: a cancelled meeting is never counted
        _count_meetings(conn, now)
        done = set()
        for event in events:
            key = _clean(event.get("key"))
            if key in done:
                continue
            done.add(key)
            _apply_event(conn, event, links.get(key, []), now)
        _count_meetings(conn, now)
        _prune_calendar(conn, now)


# ---------------------------------------------------------------------------
# Grown ontology (M7). Gemma's suggestions are kept in type_def; only confirmed ones are offered to the model.
# ---------------------------------------------------------------------------
def _split(text):
    return tuple(part for part in str(text or "").split(",") if part)


def defined_names(kind):
    """Every name of this kind ('type' or 'link') in type_def, whatever its status, in the order written."""
    with _db() as conn:
        return [r[0] for r in conn.execute("SELECT name FROM type_def WHERE kind = ? ORDER BY rowid", (kind,))]


def grown():
    """The confirmed types and links: {"types": [name], "links": {name: (from_types, to_types)}}. Suggested and
    refused ones are left out."""
    types, links = [], {}
    with _db() as conn:
        for name, kind, from_types, to_types in conn.execute(
                "SELECT name, kind, from_types, to_types FROM type_def WHERE status = 'confirmed' ORDER BY rowid"):
            if kind == "type":
                types.append(name)
            else:
                links[name] = (_split(from_types), _split(to_types))
    return {"types": types, "links": links}


def suggest(suggestion, from_types=(), to_types=()):
    """Stores a new type or link as suggested. suggestion is {kind, name, description}. Returns True when a row was
    added; an existing row (suggested, confirmed or refused) is left as it is and gives False."""
    now = time.time()
    with _db() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO type_def (name, kind, from_types, to_types, description, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, 'suggested', ?)",
            (_clean(suggestion["name"]), suggestion["kind"], ",".join(from_types), ",".join(to_types),
             _clean(suggestion["description"]), now))
        return cur.rowcount == 1


# ---------------------------------------------------------------------------
# What Friday asks (M7): a new type or link, then "is this the same person?" (calendar guest with a known name).
# Only suggested rows are asked about; a yes or no is written here, once.
# ---------------------------------------------------------------------------
def next_suggestion():
    """The next question, or None. Order: a new type or link (oldest first), then a paused mail rule, then a mail habit,
    then a same-person question. Shapes: {"kind": "type"|"link", "id", "name", "description"}; {"kind": "paused",
    "sender_id", "name", "category", "action"}; {"kind": "habit", "sender_id", "name", "category", "action", "seen", "matched"};
    {"kind": "person", "id", "address", "calendar_id", "calendar_name", "existing_id", "existing_name"}. The name of a
    mail sender falls back to its address. A same-person row that is stale (its address no thing holds any more, its
    two things are the same, or its target is gone) is deleted and the next one is taken."""
    with _db() as conn:
        row = conn.execute("SELECT rowid, name, kind, description FROM type_def WHERE status = 'suggested' "
                           "ORDER BY rowid LIMIT 1").fetchone()
        if row is not None:
            return {"kind": row[2], "id": row[0], "name": row[1], "description": row[3]}
    for paused in paused_rules():                  # these open their own connections: called outside _db()
        return {"kind": "paused", "sender_id": paused["sender_id"], "name": paused["name"] or paused["address"],
                "category": paused["category"], "action": paused["action"]}
    for habit in habit_candidates():
        return {"kind": "habit", "sender_id": habit["sender_id"], "name": habit["name"] or habit["address"],
                "category": habit["category"], "action": habit["action"], "seen": habit["seen"],
                "matched": habit["matched"]}
    with _db() as conn:
        skipped = 0
        while True:
            row = conn.execute("SELECT id, thing_id, text FROM alias WHERE status = 'suggested' "
                               "ORDER BY id LIMIT 1 OFFSET ?", (skipped,)).fetchone()
            if row is None:
                return None
            item = _same_person(conn, row[0], row[1], row[2])
            if item is not None:
                return item
            if _READ_ONLY:               # a copy cannot delete the stale row: it is passed over instead
                skipped += 1
            else:
                conn.execute("DELETE FROM alias WHERE id = ?", (row[0],))


def _same_person(conn, alias_id, existing_id, address):
    """The question for one suggested alias, or None when it is stale."""
    target = conn.execute("SELECT name, type FROM thing WHERE id = ?", (existing_id,)).fetchone()
    if target is None or target[1] != "Person":
        return None
    cal = conn.execute("SELECT t.id, t.name FROM alias a JOIN thing t ON t.id = a.thing_id "
                       "WHERE a.status = 'confirmed' AND lower(a.text) = lower(?) AND t.type = 'Person' "
                       "AND t.source_kind = 'calendar' ORDER BY a.id LIMIT 1", (address,)).fetchone()
    if cal is None or cal[0] == existing_id:
        return None
    return {"kind": "person", "id": alias_id, "address": address, "calendar_id": cal[0],
            "calendar_name": cal[1], "existing_id": existing_id, "existing_name": target[0]}


def _move_counts(conn, src, dst):
    """Daily counts of thing src move to dst; a day and kind both have already is added to, not repeated."""
    for rid, day, what, category, sender_id, count in conn.execute(
            "SELECT rowid, day, what, category, sender_id, count FROM daily_count WHERE thing_id = ?",
            (src,)).fetchall():
        added = conn.execute("UPDATE daily_count SET count = count + ? WHERE day = ? AND what = ? "
                             "AND category IS ? AND sender_id IS ? AND thing_id = ?",
                             (count, day, what, category, sender_id, dst)).rowcount
        if added:
            conn.execute("DELETE FROM daily_count WHERE rowid = ?", (rid,))
        else:
            conn.execute("UPDATE daily_count SET thing_id = ? WHERE rowid = ?", (dst, rid))


def refuse_rule(sender_id, action, category=None):
    """You pressed Stop on a mail rule: the habit row of that sender, action and category becomes refused, and its
    mail_rule_cat row goes. category None is every category of that sender and action. Mail already moved stays moved
    (Undo is still on the mails)."""
    sid = int(sender_id)
    with _db() as conn:
        if category is None:
            conn.execute("UPDATE habit SET status = 'refused' WHERE sender_id = ? AND action = ?", (sid, action))
            conn.execute("DELETE FROM mail_rule_cat WHERE sender_id = ? AND action = ?", (sid, action))
        else:
            conn.execute("UPDATE habit SET status = 'refused' WHERE sender_id = ? AND action = ? AND category = ?",
                         (sid, action, category))
            conn.execute("DELETE FROM mail_rule_cat WHERE sender_id = ? AND action = ? AND category = ?",
                         (sid, action, category))


def answer_suggestion(item, yes):
    """Writes a yes or no to a question from next_suggestion. A mail habit: yes confirms it (its preview starts), no
    refuses it. A paused mail rule: yes resumes it (a new preview), no refuses it. A type or link becomes confirmed or
    refused, in one transaction. A same-person yes moves the calendar person's links (current and ended), its confirmed address alias
    (still private) and its daily counts to the known person, deletes the other suggested rows for that address, and
    deletes the calendar person when nothing uses it. Its privacy does not change. A no refuses that one row."""
    if item["kind"] == "habit":                    # these open their own connections: before _db()
        set_habit(item["sender_id"], item["category"], item["action"], "confirmed" if yes else "refused")
        return
    if item["kind"] == "paused":
        resume_rule(item["sender_id"], item["action"], yes, item.get("category"))
        return
    with _db() as conn:
        if item["kind"] in ("type", "link"):
            conn.execute("UPDATE type_def SET status = ? WHERE rowid = ?",
                         ("confirmed" if yes else "refused", int(item["id"])))
            return
        if item["kind"] != "person":
            raise ValueError("unknown question kind")
        if not yes:
            conn.execute("UPDATE alias SET status = 'refused' WHERE id = ?", (int(item["id"]),))
            return
        known, cal = int(item["existing_id"]), int(item["calendar_id"])
        address = str(item["address"]).lower()
        still = conn.execute("SELECT 1 FROM alias a JOIN thing t ON t.id = a.thing_id WHERE a.status = 'confirmed' "
                             "AND lower(a.text) = ? AND a.thing_id = ? AND t.type = 'Person' "
                             "AND EXISTS (SELECT 1 FROM thing k WHERE k.id = ? AND k.type = 'Person')",
                             (address, cal, known)).fetchone()
        if still is None or cal == known:
            return                      # the question is no longer true: nothing is moved
        conn.execute("UPDATE link SET src = ? WHERE src = ?", (known, cal))
        conn.execute("UPDATE link SET dst = ? WHERE dst = ?", (known, cal))
        conn.execute("UPDATE alias SET thing_id = ? WHERE thing_id = ? AND status = 'confirmed' "
                     "AND lower(text) = ?", (known, cal, address))
        _move_counts(conn, cal, known)
        conn.execute("DELETE FROM alias WHERE status = 'suggested' AND lower(text) = ?", (address,))
        used = conn.execute("SELECT 1 FROM link WHERE src = ? OR dst = ? UNION ALL "
                            "SELECT 1 FROM daily_count WHERE thing_id = ? LIMIT 1", (cal, cal, cal)).fetchone()
        if used is None:
            conn.execute("DELETE FROM alias WHERE thing_id = ?", (cal,))
            conn.execute("DELETE FROM thing WHERE id = ?", (cal,))
