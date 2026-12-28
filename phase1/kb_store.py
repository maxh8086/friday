"""
Friday's memory database (data\\memory.db): the things Friday knows about, the facts that link them, and word
search over those facts.

Only this file opens the database. Each operation opens its own connection, does its writes in one transaction
and closes the connection. A file that cannot be opened raises KBError; it is never deleted or recreated.

A fact is the sentence the user said, stored as it was said. Subject, link and object only help to find it.
Only current facts are returned: confirmed, and not ended by a replace.
"""

import sqlite3
import time
import unicodedata
from collections import namedtuple
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
PATH = HERE / "data" / "memory.db"     # read at call time, so tests can point it elsewhere
SCHEMA_VERSION = 1
PRIVATE_SOURCES = ("mail", "calendar")  # facts from these stay local-only (never shown to Claude)
CURRENT = "l.ended_at IS NULL AND l.status = 'confirmed'"

Fact = namedtuple("Fact", "id note subject rel object source_kind created_at private")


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
]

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
        row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if row is None:
            conn.execute("INSERT INTO meta (key, value) VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        elif row[0] != str(SCHEMA_VERSION):
            raise KBError("the memory database has a schema version this Friday does not know")


def _open():
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(PATH, timeout=5)
    except (OSError, sqlite3.Error) as error:
        raise KBError("the memory database cannot be opened") from error
    try:
        _ensure_schema(conn)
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
    """Every name and alias, casefolded, mapped to its thing id. The first one written wins."""
    known = {}
    for tid, name in conn.execute("SELECT id, name FROM thing ORDER BY id"):
        known.setdefault(_key(name), tid)
    for tid, text in conn.execute("SELECT thing_id, text FROM alias ORDER BY id"):
        known.setdefault(_key(text), tid)
    return known


def _names(conn, tid):
    names = [r[0] for r in conn.execute("SELECT name FROM thing WHERE id = ?", (tid,))]
    names += [r[0] for r in conn.execute("SELECT text FROM alias WHERE thing_id = ? ORDER BY id", (tid,))]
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


def _add(conn, parsed, said, source_kind, source_ref, now):
    """Write one fact and its search text. Returns the new link id."""
    private = source_kind in PRIVATE_SOURCES
    known = _thing_map(conn)
    src = _thing(conn, parsed["subject"], known, private, source_kind, source_ref, now)
    dst = _thing(conn, parsed["object"], known, private, source_kind, source_ref, now)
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


def remember(parsed, said, source_kind="said", source_ref="", now=None):
    """Save one fact. parsed is the dict from kb_ontology.extract; said is the sentence as the user said it.
    Saying exactly the same sentence again returns the fact already saved."""
    said = str(said or "").strip()
    now = time.time() if now is None else now
    with _db() as conn:
        row = conn.execute(f"SELECT l.id FROM link l WHERE l.note = ? AND {CURRENT} ORDER BY l.id LIMIT 1",
                           (said,)).fetchone()
        lid = row[0] if row else _add(conn, parsed, said, source_kind, source_ref, now)
        return _load(conn, lid)


def get(fact_id):
    """The current fact with this id, or None."""
    with _db() as conn:
        rows = _rows(conn, _FACT_SQL + f" WHERE l.id = ? AND {CURRENT}", (fact_id,))
    return rows[0] if rows else None


def find_things(text):
    """Ids of the things whose name or alias appears in text as whole words, ignoring case. "You" never matches."""
    tokens = _words(text)
    if not tokens:
        return []
    with _db() as conn:
        names = conn.execute("SELECT id, name FROM thing").fetchall()
        aliases = conn.execute("SELECT thing_id, text FROM alias").fetchall()
    phrases = {}
    for tid, name in names:
        if not _is_you(name):
            phrases.setdefault(tid, []).append(_words(name))
    for tid, text_ in aliases:
        if tid in phrases:
            phrases[tid].append(_words(text_))
    return sorted(tid for tid, options in phrases.items() if any(_contains(tokens, p) for p in options))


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
    """Delete these facts, their search text, and any things and aliases no fact uses any more.
    Returns how many facts were removed."""
    ids = [int(i) for i in fact_ids]
    if not ids:
        return 0
    marks = ",".join("?" * len(ids))
    used = "SELECT src FROM link UNION SELECT dst FROM link WHERE dst IS NOT NULL"
    with _db() as conn:
        removed = conn.execute(f"DELETE FROM link WHERE id IN ({marks})", ids).rowcount
        conn.execute(f"DELETE FROM search_text WHERE link_id IN ({marks})", ids)
        conn.execute(f"DELETE FROM alias WHERE thing_id NOT IN ({used})")
        conn.execute(f"DELETE FROM thing WHERE id NOT IN ({used})")
    return removed


def replace(fact_id, parsed, said):
    """Correct a fact: the old one is ended (kept, not overwritten), and the new one is added. Returns the new fact."""
    now = time.time()
    with _db() as conn:
        row = conn.execute(f"SELECT l.id FROM link l WHERE l.id = ? AND {CURRENT}", (fact_id,)).fetchone()
        if row is None:
            raise KBError("there is no current fact with that id")
        conn.execute("UPDATE link SET ended_at = ? WHERE id = ?", (now, fact_id))
        conn.execute("DELETE FROM search_text WHERE link_id = ?", (fact_id,))
        lid = _add(conn, parsed, str(said or "").strip(), "said", "", now)
        return _load(conn, lid)
