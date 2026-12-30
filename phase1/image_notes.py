"""
Lecture notes from a picture (a screenshot, a camera shot or a file from the new HUD).

The picture goes to the local model on this PC and nowhere else, and it is not stored. The notes go into
data\\notes.db with one embedding per part (kb_embed, also on this PC), so they can be searched later. They are not
added to a conversation, so no cloud engine sees them.
"""

import base64
import binascii
import json
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import kb_embed
import llama
import local_chat

PATH = Path(__file__).resolve().parent / "data" / "notes.db"
MAX_CHARS = 8_000_000                  # of the data URL (about 6 MB of picture)
PART_CHARS = 1200
TIMEOUT_SECONDS = 240
MIN_SIMILARITY = 0.35
_HEAD = re.compile(r"data:image/(?:jpeg|png);base64,")
PROMPT = ("Make study notes from this picture of a lecture slide, board or page. Start with one line '# <short "
          "title>'. Then the key points as short bullets, any formulas or code exactly as shown, and a short list of "
          "terms with their meaning. Use only what is in the picture. Say which parts you cannot read.")


class NotesError(Exception):
    pass


def check(data_url):
    """The picture as a data URL the model may be given, or NotesError."""
    head = _HEAD.match(data_url or "")
    if not head or len(data_url) > MAX_CHARS:
        raise NotesError("I can read a JPEG or PNG picture up to 6 MB.")
    try:
        base64.b64decode(data_url[head.end():], validate=True)
    except (binascii.Error, ValueError):
        raise NotesError("That picture could not be read.") from None
    return data_url


def make(data_url, ask="", model=""):
    """Notes for one picture, saved: {"id", "title", "text"}."""
    check(data_url)
    if not model:
        raise NotesError("No local model is chosen. Pick one in Settings.")
    prompt = PROMPT + (f"\nThe user asks: {ask.strip()[:300]}" if ask.strip() else "")
    body = {"model": model, "stream": False, "temperature": 0.2, "messages": [{
        "role": "user", "content": [{"type": "text", "text": prompt},
                                    {"type": "image_url", "image_url": {"url": data_url}}]}]}
    try:
        reply = llama.reply(local_chat.request("/v1/chat/completions", body, timeout=TIMEOUT_SECONDS))
    except local_chat.LocalError as error:
        raise NotesError(str(error)) from None
    text = reply["content"].strip()
    if not text:
        raise NotesError("The local model gave no notes. Try a sharper picture.")
    first = text.splitlines()[0]
    title = first.lstrip("# ").strip()[:80] or "Lecture notes"
    return {"id": save(title, text), "title": title, "text": text}


def _parts(text):
    parts, current = [], ""
    for block in re.split(r"\n\s*\n", text):
        if current and len(current) + len(block) > PART_CHARS:
            parts.append(current)
            current = ""
        current = f"{current}\n\n{block}".strip()
    return parts + [current] if current else parts


def _vectors(texts, kind):
    """Embeddings, or None when the embedding server is not there (it is then started for next time)."""
    if kb_embed.model_path() is None:
        return None
    if not kb_embed.ready():
        kb_embed.ensure_started()
        deadline = time.monotonic() + 20
        while not kb_embed.ready() and time.monotonic() < deadline:
            time.sleep(0.5)
    return kb_embed.embed(texts, kind, timeout=20)


def _open():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS note (id INTEGER PRIMARY KEY, created REAL, title TEXT, text TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS part (note_id INTEGER, text TEXT, vector TEXT)")
    return conn


def save(title, text):
    parts = _parts(text)
    vectors = _vectors(parts, "document") or [None] * len(parts)
    with closing(_open()) as conn, conn:
        nid = conn.execute("INSERT INTO note (created, title, text) VALUES (?, ?, ?)",
                           (time.time(), title, text)).lastrowid
        conn.executemany("INSERT INTO part VALUES (?, ?, ?)",
                         [(nid, p, json.dumps(v) if v else None) for p, v in zip(parts, vectors)])
    return nid


def search(query, limit=3):
    """The notes closest to the query, by meaning; by word when there are no embeddings."""
    query = (query or "").strip()[:300]
    if not query or not PATH.exists():
        return []
    vector = (_vectors([query], "query") or [None])[0]
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2]
    scores = {}
    with closing(_open()) as conn:
        for nid, text, stored in conn.execute("SELECT note_id, text, vector FROM part"):
            score = 0.0
            if vector and stored:
                score = sum(a * b for a, b in zip(vector, json.loads(stored)))
            if score < MIN_SIMILARITY:
                score = 0.0
            if words and any(w in text.lower() for w in words):
                score += 1.0
            if score > 0:
                scores[nid] = max(score, scores.get(nid, 0.0))
        best = sorted(scores, key=scores.get, reverse=True)[:limit]
        rows = {i: conn.execute("SELECT title, text, created FROM note WHERE id = ?", (i,)).fetchone() for i in best}
    return [{"id": i, "title": rows[i][0], "text": rows[i][1], "created": rows[i][2]} for i in best]
