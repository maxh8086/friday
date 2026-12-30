"""
Turn log for Friday: one JSON line per turn (a wake, a Talk press, a typed request, a talk-over), in
data\\turns\\turns-YYYY-MM-DD.jsonl, kept 90 days. It is separate from the usage log, so the Usage tab's
counts do not change.

A record holds codes, counts and timings only. Request text, reply text, search words, research topics,
paths and audio are never stored: every text field is checked against a list of constants (or a short
code pattern), and anything else is dropped. Unknown field names are ignored.

Writing never raises: a failed write must not break the turn being recorded.
Run `python turnlog.py --days 7` for a short report.
"""

import argparse
import datetime as dt
import json
import math
import re
import statistics
import sys
import threading
import time
import uuid
from pathlib import Path

import usage_log

HERE = Path(__file__).parent
DIR = HERE / "data" / "turns"      # read at call time; tests point it at a temporary folder
KEEP_DAYS = 90


def version_from_changelog(path: Path) -> str:
    """The first '## vX.Y.Z' heading of CHANGELOG.md, or '0.0.0' if it cannot be read or has none."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return "0.0.0"
    m = re.search(r"^## v(\d+\.\d+\.\d+)", text, re.M)
    return m.group(1) if m else "0.0.0"


VERSION = version_from_changelog(HERE.parent / "CHANGELOG.md")
SCHEMA = 1

TRIGGERS = ("wake", "wake_one_breath", "talk", "follow_up", "typed", "barge", "answer")
LISTEN_ENDS = ("silence", "nothing", "limit", "hand", "cancel", "dead_mic")
OUTCOMES = ("ok", "nothing_heard", "noise", "other_voice", "busy", "cancelled", "error")
HEAR_ENGINES = ("gemma", "whisper")
FALLBACKS = ("busy", "down", "timeout", "error", "empty", "rejected")
ROUTES = ("instant", "command", "research", "task", "claude", "local", "chatgpt", "search_question")
SCRIPTS = ("latin", "devanagari", "mixed")
CUTS = ("stop", "talk_over")
TOOLS = ("show_mail", "show_calendar", "daily_summary", "list_reminders", "explain_mail", "set_reminder",
         "none", "skipped")                  # what the picker chose
BARGE_PHASES = ("playing", "quiet")         # the phase a talk-over was heard in (bargein.BargeDetector.trigger_phase)

CODES = {
    "trigger": TRIGGERS,
    "listen_end": LISTEN_ENDS,
    "outcome": OUTCOMES,
    "hear_engine": HEAR_ENGINES,
    "hear_fallback": FALLBACKS,
    "route": ROUTES,
    "script": SCRIPTS,
    "cut": CUTS,
    "tool": TOOLS,
    "barge_phase": BARGE_PHASES,
}
SHORT_TEXT = ("engine", "model", "error")       # short codes or model names only (see _CODE)
COUNTS = ("words_after_name", "searches", "hear_ms", "answer_ms", "tts_first_ms", "first_audio_ms", "speak_ms",
          "since_speech_ms")
SECONDS = ("audio_s", "end_wait_s", "max_pause_s", "peak_rms", "noise_rms")
SHARES = ("reply_echo", "repeat_prev")          # 0..1, three decimals: word shares only, never the words
STAGES = ("hear", "answer", "tts_first", "first_audio", "speak")   # stage name -> the <name>_ms field

_CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,40}$")
_FILE = re.compile(r"^turns-(\d{4}-\d{2}-\d{2})\.jsonl$")
_lock = threading.Lock()
_current = None                   # the open turn: a new turn finishes it first
_pruned_on = None


def today():
    """Local date, used for file names. Tests replace this to fix the date."""
    return dt.date.today()


def _path(day):
    return DIR / ("turns-%s.jsonl" % day.isoformat())


def _append(record):
    """The one place a record reaches the disk. Tests replace it to simulate a failed write."""
    line = json.dumps(record, ensure_ascii=False) + "\n"
    with _lock:
        DIR.mkdir(parents=True, exist_ok=True)
        with _path(today()).open("a", encoding="utf-8") as handle:
            handle.write(line)


def _number(value, whole):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = max(0.0, float(value))
    return int(round(value)) if whole else round(value, 3)


def _share(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return round(min(1.0, max(0.0, float(value))), 3)


class Turn:
    """One turn's record. Created at the trigger, given fields as stages finish, written exactly once."""

    def __init__(self, trigger):
        now = time.time()
        self.id = uuid.uuid4().hex[:8]
        self.done = False
        self._fields = {}
        self._starts = {}
        self._base = {
            "schema": SCHEMA,
            "id": self.id,
            "ts": dt.datetime.fromtimestamp(now).isoformat(timespec="seconds"),
            "version": VERSION,
            "trigger": trigger if trigger in TRIGGERS else "",
        }
        self._lock = threading.Lock()

    def set(self, **fields):
        """Keep the known fields with a valid value. Anything else is dropped, and nothing is kept after finish."""
        with self._lock:
            if self.done:
                return
            for name, value in fields.items():
                kept = self._check(name, value)
                if kept is not None:
                    self._fields[name] = kept

    @staticmethod
    def _check(name, value):
        if name in CODES:
            return value if value in CODES[name] else None
        if name in SHORT_TEXT:
            if name == "error":
                return usage_log.short_error(value)
            return value if isinstance(value, str) and _CODE.match(value) else None
        if name in COUNTS:
            return _number(value, whole=True)
        if name in SECONDS:
            return _number(value, whole=False)
        if name in SHARES:
            return _share(value)
        return None

    def has(self, name):
        with self._lock:
            return name in self._fields

    def stage_start(self, name):
        self._starts[name] = time.monotonic()

    def stage_end(self, name):
        started = self._starts.pop(name, None)
        if started is not None and name in STAGES:
            self.set(**{name + "_ms": int((time.monotonic() - started) * 1000)})

    def finish(self, outcome, error=""):
        """Write the record. Returns True when it was written; a second call does nothing."""
        with self._lock:
            if self.done:
                return False
            self.done = True
            fields = dict(self._fields)
        record = dict(self._base)
        record["outcome"] = outcome if outcome in OUTCOMES else "error"
        record["error"] = usage_log.short_error(error) if error else ""
        record.update(fields)
        try:
            _append(record)
            return True
        except Exception:
            return False            # logging must never break the turn being recorded


def begin(turn, previous_outcome="cancelled"):
    """Make turn the open turn. The previous open turn is finished first, with previous_outcome."""
    global _current
    previous = _current
    _current = turn
    if previous is not None and not previous.done:
        previous.finish(previous_outcome)
    return turn


def current():
    return _current


def _open_turn_id():
    """The open turn's id, for usage rows written while it is open (usage_log.turn_id)."""
    turn = _current
    return turn.id if turn is not None and not turn.done else ""


def finish_current(outcome, error=""):
    """Finish the open turn (if any) and clear it. Returns True when a record was written."""
    global _current
    turn, _current = _current, None
    return turn.finish(outcome, error=error) if turn is not None else False


def _files(days):
    cutoff = today() - dt.timedelta(days=days)
    found = []
    try:
        paths = list(DIR.glob("turns-*.jsonl"))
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


def prune(days=KEEP_DAYS):
    """Delete files whose date is 'days' or more days ago. Returns how many were removed. Never raises."""
    global _pruned_on
    removed = 0
    try:
        cutoff = today() - dt.timedelta(days=days)
        for path in DIR.glob("turns-*.jsonl"):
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
    global _pruned_on
    if _pruned_on == today():
        return 0
    _pruned_on = today()
    return prune()


def _median_p90(values):
    values = sorted(values)
    if not values:
        return None, None
    index = min(len(values) - 1, int(round(0.9 * (len(values) - 1))))
    return statistics.median(values), values[index]


def report(days=7):
    """Plain text: outcomes, timing per stage (median and 90th percentile), hearing fallbacks, likely false wakes."""
    rows = read(days)
    if not rows:
        return "No turns in the last %d days." % days
    lines = ["Turns in the last %d days: %d" % (days, len(rows)), ""]
    outcomes = {}
    for row in rows:
        key = str(row.get("outcome", "?"))
        outcomes[key] = outcomes.get(key, 0) + 1
    lines.append("Outcomes: " + ", ".join("%s %d" % (k, v) for k, v in sorted(outcomes.items())))
    lines.append("")
    lines.append("Timing (ms, median / 90th percentile):")
    for stage in STAGES:
        field = stage + "_ms"
        values = [row[field] for row in rows if isinstance(row.get(field), (int, float))]
        if values:
            median, p90 = _median_p90(values)
            lines.append("  %-12s %s / %s  (n=%d)" % (field, round(median), round(p90), len(values)))
        else:
            lines.append("  %-12s no data" % field)
    fallbacks = {}
    for row in rows:
        code = row.get("hear_fallback")
        if code:
            fallbacks[code] = fallbacks.get(code, 0) + 1
    lines.append("")
    lines.append("Hearing fallbacks: " + (", ".join("%s %d" % (k, v) for k, v in sorted(fallbacks.items()))
                                          or "none"))
    false_wakes = sum(1 for row in rows
                      if str(row.get("trigger", "")).startswith("wake") and row.get("outcome") == "nothing_heard")
    lines.append("Likely false wakes (wake turns ending nothing_heard): %d" % false_wakes)
    return "\n".join(lines)


usage_log.turn_id = _open_turn_id   # usage rows made while a turn is open carry its id


def main(argv=None):
    parser = argparse.ArgumentParser(description="Friday turn log report")
    parser.add_argument("--days", type=int, default=7, help="how many days to report (default 7)")
    args = parser.parse_args(argv)
    print(report(args.days))
    return 0


if __name__ == "__main__":
    sys.exit(main())
