"""
One-way transfer of personal notes from a work PC to a personal PC.

Stateless: collects exportable notes on a work PC into an indented UTF-8 JSON file (format 1, max 2 MB),
and validates and merges that file additively on a personal PC without replacing existing personal items.
"""

import json
import re
from datetime import date

import hearing
import kb_store
import memory
import settings

FORMAT = 1
MAX_BYTES = 2 * 1024 * 1024
MAX_WORDS = 60
JOB_STATUSES = ("found", "applied", "interview", "offer", "rejected")


class NotesError(Exception):
    """Plain sentence explaining why the export or import was refused."""


def _single_line(text):
    """Remove newlines and pipes so single-line markdown items cannot inject extra lines or columns."""
    return " ".join(re.sub(r"[\r\n|]+", " ", str(text or "")).split())


def _valid_speed(value):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and float(value) in settings.SPEECH_SPEEDS


_SETTINGS_SPEC = {
    "local_voice": (settings.local_voice, settings.save_local_voice,
                    lambda v: isinstance(v, str) and v in settings.LOCAL_VOICES),
    "voice_effect": (settings.voice_effect, settings.save_voice_effect,
                     lambda v: isinstance(v, str) and v in settings.EFFECTS),
    "speech_speed": (settings.speech_speed, settings.save_speech_speed, _valid_speed),
    "listen_language": (settings.listen_language, settings.save_listen_language,
                        lambda v: isinstance(v, str) and v in settings.LISTEN_LANGUAGES),
    "sounds": (settings.sounds, settings.save_sounds, lambda v: isinstance(v, bool)),
    "daily_summary": (settings.daily_summary, settings.save_daily_summary, lambda v: isinstance(v, bool)),
}


def _collect_settings():
    return {key: reader() for key, (reader, _, _) in _SETTINGS_SPEC.items()}


def _format_settings_text(cfg):
    parts = []
    if "local_voice" in cfg:
        parts.append(f"voice: {cfg['local_voice']}")
    if "voice_effect" in cfg:
        parts.append(f"effect: {cfg['voice_effect']}")
    if "speech_speed" in cfg:
        parts.append(f"speed: {cfg['speech_speed']}x")
    if "listen_language" in cfg:
        parts.append(f"listen: {cfg['listen_language']}")
    if "sounds" in cfg:
        parts.append(f"sounds: {'on' if cfg['sounds'] else 'off'}")
    if "daily_summary" in cfg:
        parts.append(f"daily summary: {'on' if cfg['daily_summary'] else 'off'}")
    return ", ".join(parts)


def _read_words():
    """All non-comment, non-empty lines from hearing.WORDS_FILE."""
    try:
        lines = hearing.WORDS_FILE.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return []
    return [w.strip() for w in lines if w.strip() and not w.lstrip().startswith("#")]


def _format_study(entry):
    base = f"{entry['when']} | {entry['minutes']} min"
    return f"{base} | {entry['topic']}" if entry.get("topic") else base


def _format_job(entry):
    return f"{entry['status']} | {entry['company']} | {entry['role']} | {entry['date']}"


def _format_roadmap(item):
    return f"[x] {item['text']}" if item["done"] else item["text"]


def _require_work():
    if settings.profile() != "work":
        raise NotesError("Notes export is only available on a work computer.")


def _collect_all():
    roadmap = [{"text": _single_line(it["text"]), "done": bool(it["done"])}
               for it in memory.roadmap_items() if _single_line(it["text"])]
    study = [{"when": e["when"], "minutes": int(e["minutes"]), "topic": _single_line(e["topic"])}
             for e in memory.study_entries()]
    jobs = [{"status": j["status"], "company": _single_line(j["company"]),
             "role": _single_line(j["role"]), "date": j["date"]}
            for j in memory.job_entries() if _single_line(j["company"])]
    words = [_single_line(w) for w in _read_words() if _single_line(w)]
    cfg = _collect_settings()
    facts = kb_store.exportable_facts()
    return roadmap, study, jobs, words, cfg, facts


def preview():
    """Return export preview items on a work PC: [{id, section, text, ticked}]."""
    _require_work()
    roadmap, study, jobs, words, cfg, facts = _collect_all()
    items = []
    for i, it in enumerate(roadmap):
        items.append({"id": f"roadmap:{i}", "section": "roadmap", "text": _format_roadmap(it), "ticked": True})
    for i, e in enumerate(study):
        items.append({"id": f"study:{i}", "section": "study_log", "text": _format_study(e), "ticked": True})
    for i, j in enumerate(jobs):
        items.append({"id": f"jobs:{i}", "section": "jobs", "text": _format_job(j), "ticked": True})
    for i, w in enumerate(words):
        items.append({"id": f"words:{i}", "section": "words", "text": w, "ticked": True})
    items.append({"id": "settings:0", "section": "settings", "text": _format_settings_text(cfg), "ticked": True})
    for f in facts:
        items.append({"id": f"fact:{f['id']}", "section": "facts", "text": f["note"], "ticked": False})
    return items


def build(ids, today=None):
    """Build the indented UTF-8 JSON export from a fresh collection, keeping only allowed ticked ids."""
    _require_work()
    today = today or date.today()
    wanted = set(ids)
    roadmap, study, jobs, words, cfg, facts = _collect_all()
    payload = {
        "format": FORMAT,
        "date": today.isoformat(),
        "roadmap": [it for i, it in enumerate(roadmap) if f"roadmap:{i}" in wanted],
        "study_log": [e for i, e in enumerate(study) if f"study:{i}" in wanted],
        "jobs": [j for i, j in enumerate(jobs) if f"jobs:{i}" in wanted],
        "words": [w for i, w in enumerate(words) if f"words:{i}" in wanted],
        "settings": cfg if "settings:0" in wanted else {},
        "facts": [
            {
                "note": f["note"],
                "subject": dict(f["subject"]),
                "link": f["link"],
                "object": dict(f["object"]),
            }
            for f in facts
            if f"fact:{f['id']}" in wanted
        ],
    }
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise NotesError("The selected notes exceed the 2 MB file limit.")
    return text
