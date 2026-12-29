"""
Bench report for Friday's turn log: how often a turn is answered, the felt delay, and how often a turn looks like
Friday hearing its own voice, or a repeated request. It reads turnlog.read() and prints text only.

Run from phase1 (standard library, plus turnlog.py beside it):
    python bench.py --days 7

Definitions:
  answered        outcome "ok" (the request was answered)
  felt delay      end_wait_s + first_audio_ms / 1000, for turns that have both
  self-hearing    reply_echo >= 0.6, or a talk-over (barge_phase present) started within 1 s of Friday's audio
                  stopping and the capture lasted under 4 s
  repeat          repeat_prev >= 0.6 (the request repeats the previous one)
"""

import argparse
import sys

import turnlog

ECHO_LIMIT = 0.6
REPEAT_LIMIT = 0.6
SELF_HEARING_GAP_MS = 1000
SELF_HEARING_AUDIO_S = 4.0
UNDER_SECONDS = 3.0


def _num(row, name):
    value = row.get(name)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _is_self_hearing(row):
    echo = _num(row, "reply_echo")
    if echo is not None and echo >= ECHO_LIMIT:
        return True
    gap, audio = _num(row, "since_speech_ms"), _num(row, "audio_s")
    return ("barge_phase" in row and gap is not None and audio is not None
            and gap < SELF_HEARING_GAP_MS and audio < SELF_HEARING_AUDIO_S)


def _is_repeat(row):
    repeat = _num(row, "repeat_prev")
    return repeat is not None and repeat >= REPEAT_LIMIT


def _felt_delay(row):
    wait, first = _num(row, "end_wait_s"), _num(row, "first_audio_ms")
    if wait is None or first is None:
        return None
    return wait + first / 1000.0


def summarize(rows):
    """The numbers for the report. Pure: takes the records, returns a dict."""
    per_trigger = {}
    for row in rows:
        key = str(row.get("trigger") or "?")
        entry = per_trigger.setdefault(key, {"turns": 0, "answered": 0})
        entry["turns"] += 1
        if row.get("outcome") == "ok":
            entry["answered"] += 1
    for entry in per_trigger.values():
        entry["share_answered"] = round(entry["answered"] / entry["turns"], 3)

    delays = [d for d in (_felt_delay(row) for row in rows) if d is not None]
    median, p90 = turnlog._median_p90(delays)
    under = sum(1 for d in delays if d < UNDER_SECONDS)
    return {
        "turns": len(rows),
        "per_trigger": per_trigger,
        "delay": {
            "n": len(delays),
            "median": None if median is None else round(median, 2),
            "p90": None if p90 is None else round(p90, 2),
            "under_3s": round(under / len(delays), 3) if delays else None,
        },
        "self_hearing": sum(1 for row in rows if _is_self_hearing(row)),
        "repeats": sum(1 for row in rows if _is_repeat(row)),
    }


def format_summary(summary):
    lines = ["Turns: %d" % summary["turns"], "", "Turns per trigger (answered = outcome ok):"]
    if not summary["per_trigger"]:
        lines.append("  none")
    for name, entry in sorted(summary["per_trigger"].items()):
        lines.append("  %-14s %4d turns, answered %d (%.0f%%)"
                     % (name, entry["turns"], entry["answered"], 100 * entry["share_answered"]))
    delay = summary["delay"]
    lines.append("")
    if delay["n"]:
        lines.append("Felt delay (end wait + first audio), n=%d: median %.2f s, 90th percentile %.2f s"
                     % (delay["n"], delay["median"], delay["p90"]))
        lines.append("  under 3 s: %.0f%%" % (100 * delay["under_3s"]))
    else:
        lines.append("Felt delay: no data")
    lines.append("")
    lines.append("Self-hearing (likely Friday's own voice): %d" % summary["self_hearing"])
    lines.append("Repeats (request repeats the previous one): %d" % summary["repeats"])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Friday bench report from the turn log")
    parser.add_argument("--days", type=int, default=7, help="how many days to report (default 7)")
    args = parser.parse_args(argv)
    print(format_summary(summarize(turnlog.read(args.days))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
