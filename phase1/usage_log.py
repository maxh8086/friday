"""
Usage log for Friday: one JSON line per model call (Claude, Ollama, Whisper, Kokoro).

Files are data\\usage\\usage-YYYY-MM-DD.jsonl and are kept for 90 days. A record holds counts,
audio length, timing and a short error code only. It never holds prompts, answers, audio or keys.
Writing never raises: a failed write must not break the call that is being logged.
"""

import datetime as dt
import json
import re
import threading
import time
from pathlib import Path

HERE = Path(__file__).parent
DIR = HERE / "data" / "usage"      # read at call time; tests point it at a temporary folder
KEEP_DAYS = 90
KINDS = ("chat", "summary", "speak", "hear", "wake", "task")

_FILE = re.compile(r"^usage-(\d{4}-\d{2}-\d{2})\.jsonl$")
_CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,24}$")
RANGES = (1, 7, 30, 90)        # the Usage tab's ranges: Today, 7, 30, 90 days
LISTENERS = []                 # called with each record written (the Sessions tab counts through this)
_lock = threading.Lock()
_pruned_on = None


def add_listener(fn):
    """Call fn(row) for every record written from now on. A failing listener is ignored."""
    LISTENERS.append(fn)


def today():
    """Local date, used for file names. Tests replace this to fix the date."""
    return dt.date.today()


def _path(day):
    return DIR / ("usage-%s.jsonl" % day.isoformat())


def short_error(error):
    """A class name or a short code such as 503. Anything else (it may hold a key) becomes 'error'."""
    if not error:
        return ""
    if isinstance(error, BaseException):
        return type(error).__name__
    text = str(error)
    return text if _CODE.match(text) else "error"


def _number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def turn_id():
    """The id of the open turn (turnlog.py sets this). Empty when no turn is open."""
    return ""


def record(provider, model, kind, session="main", tokens_in=0, tokens_out=0,
           audio_seconds=0.0, duration_ms=0, ok=True, error="", turn=""):
    """Append one call to today's file. turn is the turn id (turnlog.py), or empty. Never raises."""
    try:
        if not turn and kind != "wake":
            turn = turn_id() or ""
        now = time.time()
        row = {
            "t": round(now, 3),
            "ts": dt.datetime.fromtimestamp(now).isoformat(timespec="seconds"),
            "provider": str(provider)[:24],
            "model": str(model)[:80],
            "kind": str(kind)[:12],
            "session": str(session)[:60],
            "tokens_in": int(_number(tokens_in)),
            "tokens_out": int(_number(tokens_out)),
            "audio_seconds": round(float(_number(audio_seconds)), 3),
            "duration_ms": int(_number(duration_ms)),
            "ok": bool(ok),
            "error": short_error(error),
            "turn": str(turn)[:12],
        }
        line = json.dumps(row, ensure_ascii=False) + "\n"
        with _lock:
            DIR.mkdir(parents=True, exist_ok=True)
            with _path(today()).open("a", encoding="utf-8") as handle:
                handle.write(line)
    except Exception:
        return   # logging must never break the call being logged
    for fn in list(LISTENERS):
        try:
            fn(row)
        except Exception:
            pass


def prune(days=KEEP_DAYS):
    """Delete files whose date is 'days' or more days ago. Returns how many were removed."""
    global _pruned_on
    removed = 0
    try:
        cutoff = today() - dt.timedelta(days=days)
        for path in DIR.glob("usage-*.jsonl"):
            match = _FILE.match(path.name)
            if not match:
                continue
            try:
                day = dt.date.fromisoformat(match.group(1))
            except ValueError:
                continue
            if day <= cutoff:
                path.unlink(missing_ok=True)
                removed += 1
    except OSError:
        pass
    _pruned_on = today()
    return removed


def maybe_prune():
    """Prune once per calendar day. Call at startup and from a daily timer."""
    if _pruned_on != today():
        return prune()
    return 0


def _files(days):
    cutoff = today() - dt.timedelta(days=days)
    found = []
    try:
        paths = list(DIR.glob("usage-*.jsonl"))
    except OSError:
        return found
    for path in paths:
        match = _FILE.match(path.name)
        if not match:
            continue
        try:
            day = dt.date.fromisoformat(match.group(1))
        except ValueError:
            continue
        if day > cutoff:
            found.append((day, path))
    return sorted(found)


def read(days=KEEP_DAYS):
    """Every record from the last 'days' days, oldest first. Damaged lines are skipped."""
    rows = []
    for _day, path in _files(days):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for line in text.splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict):
                rows.append(row)
    return rows


def summary(days=KEEP_DAYS):
    """Totals per provider, model and kind, and per day, for the Usage tab.
    Wake checks (kind 'wake') are left out of the totals and counted apart in wake_calls."""
    totals = {}
    by_day = {}
    wake_calls = 0
    for row in read(days):
        if row.get("kind") == "wake":
            wake_calls += 1
            continue
        provider = str(row.get("provider", "?"))
        model = str(row.get("model", "?"))
        kind = str(row.get("kind", "?"))
        failed = 0 if row.get("ok", True) else 1
        tokens_in = _number(row.get("tokens_in"))
        tokens_out = _number(row.get("tokens_out"))
        audio = _number(row.get("audio_seconds"))
        total = totals.setdefault((provider, model, kind), {
            "provider": provider, "model": model, "kind": kind, "calls": 0,
            "tokens_in": 0, "tokens_out": 0, "errors": 0, "audio_seconds": 0.0,
        })
        total["calls"] += 1
        total["tokens_in"] += tokens_in
        total["tokens_out"] += tokens_out
        total["errors"] += failed
        total["audio_seconds"] = round(total["audio_seconds"] + audio, 3)
        day = str(row.get("ts", ""))[:10]
        bucket = by_day.setdefault(day, {"day": day, "calls": 0, "tokens_in": 0,
                                         "tokens_out": 0, "errors": 0})
        bucket["calls"] += 1
        bucket["tokens_in"] += tokens_in
        bucket["tokens_out"] += tokens_out
        bucket["errors"] += failed
    return {
        "days": days,
        "totals": sorted(totals.values(), key=lambda t: (-t["calls"], t["model"])),
        "by_day": [by_day[day] for day in sorted(by_day)],
        "wake_calls": wake_calls,
    }


def recent(days=KEEP_DAYS, limit=30):
    """The last 'limit' calls, newest first. Wake checks are left out (they are counted apart)."""
    rows = [row for row in read(days) if row.get("kind") != "wake"]
    return list(reversed(rows))[:limit]


def usage_message(days=7):
    """The server's reply to {"type": "usage", "days": N}. Unknown ranges become 7 days."""
    if isinstance(days, bool) or not isinstance(days, int) or days not in RANGES:
        days = 7
    data = summary(days)
    totals = {"calls": 0, "tokens_in": 0, "tokens_out": 0, "errors": 0, "audio_seconds": 0.0}
    for item in data["totals"]:
        totals["calls"] += item["calls"]
        totals["tokens_in"] += item["tokens_in"]
        totals["tokens_out"] += item["tokens_out"]
        totals["errors"] += item["errors"]
        totals["audio_seconds"] = round(totals["audio_seconds"] + item["audio_seconds"], 3)
    counted = {d["day"]: d for d in data["by_day"]}
    rows = [row for row in read(days) if row.get("kind") != "wake"]
    totals["groups"] = empty_groups()
    day_groups = {}
    for row in rows:
        add_to_groups(totals["groups"], row)
        add_to_groups(day_groups.setdefault(str(row.get("ts", ""))[:10], empty_groups()), row)
    every_day = []
    for back in range(days - 1, -1, -1):                 # every day of the range, oldest first, zeros included
        day = (today() - dt.timedelta(days=back)).isoformat()
        found = counted.get(day, {})
        every_day.append({"date": day, "calls": found.get("calls", 0), "tokens_in": found.get("tokens_in", 0),
                          "tokens_out": found.get("tokens_out", 0), "errors": found.get("errors", 0),
                          "groups": day_groups.get(day) or empty_groups()})
    return {
        "type": "usage",
        "days": days,
        "totals": totals,
        "by_model": data["totals"],
        "by_day": every_day,
        "by_hour": by_hour(read(1), today()),
        "recent": recent(days),
        "wake_calls": data["wake_calls"],
    }


GROUPS = ("claude", "local", "speech", "other")
_GROUP_OF = {"claude": "claude", "ollama": "local", "whisper": "speech", "kokoro": "speech"}


def group_of(provider):
    """claude; local (Ollama, research); speech (Whisper, Kokoro); anything else is other."""
    return _GROUP_OF.get(str(provider), "other")


def empty_groups():
    return {group: {"calls": 0, "tokens_in": 0, "tokens_out": 0} for group in GROUPS}


def add_to_groups(groups, row):
    bucket = groups[group_of(row.get("provider"))]
    bucket["calls"] += 1
    bucket["tokens_in"] += _number(row.get("tokens_in"))
    bucket["tokens_out"] += _number(row.get("tokens_out"))


def by_hour(rows, day):
    """24 buckets for one local day, hour 0 to 23, zeros included. Wake checks are left out."""
    hours = [{"hour": h, "calls": 0, "tokens_in": 0, "tokens_out": 0, "errors": 0, "groups": empty_groups()}
             for h in range(24)]
    prefix = day.isoformat()
    for row in rows:
        if row.get("kind") == "wake":
            continue
        ts = str(row.get("ts", ""))
        if ts[:10] != prefix or not ts[11:13].isdigit():
            continue
        bucket = hours[min(int(ts[11:13]), 23)]
        bucket["calls"] += 1
        bucket["tokens_in"] += _number(row.get("tokens_in"))
        bucket["tokens_out"] += _number(row.get("tokens_out"))
        bucket["errors"] += 0 if row.get("ok", True) else 1
        add_to_groups(bucket["groups"], row)
    return hours
