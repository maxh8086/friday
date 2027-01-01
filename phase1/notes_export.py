"""
One-way transfer of personal notes from a work PC to a personal PC.

Stateless: collects exportable notes on a work PC into an indented UTF-8 JSON file (format 1, max 2 MB),
and validates and merges that file additively on a personal PC without replacing existing personal items.
"""

import json
import re
from datetime import date

import hearing
import kb_ontology
import kb_store
import memory
import settings

FORMAT = 1
MAX_BYTES = 2 * 1024 * 1024
MAX_WORDS = 60
JOB_STATUSES = ("found", "applied", "interview", "offer", "rejected")
REQUIRED_KEYS = frozenset({"format", "date", "roadmap", "study_log", "jobs", "words", "settings", "facts"})
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_STUDY_WHEN = re.compile(r"^(\d{4}-\d{2}-\d{2})(?: (\d{2}):(\d{2}))?$")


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


def _clean_settings(raw):
    if not isinstance(raw, dict):
        raise NotesError("The settings section has the wrong shape.")
    cleaned = {}
    for key, value in raw.items():
        spec = _SETTINGS_SPEC.get(key)
        if spec is not None and spec[2](value):
            cleaned[key] = float(value) if key == "speech_speed" else value
    return cleaned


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


def _append_words(new_words):
    path = hearing.WORDS_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    need_nl = path.exists() and path.stat().st_size > 0 and not path.read_bytes().endswith(b"\n")
    with path.open("a", encoding="utf-8") as f:
        if need_nl:
            f.write("\n")
        for word in new_words:
            f.write(word + "\n")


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


def _require_personal_writable():
    if settings.profile() != "personal":
        raise NotesError("Notes import is only available on a personal computer.")
    if kb_store.read_only():
        raise NotesError("This PC has a copy. Make it primary in Settings to import notes.")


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


def _valid_iso_date(value):
    if not isinstance(value, str) or not _ISO_DATE.match(value):
        return False
    try:
        date.fromisoformat(value)
        return True
    except ValueError:
        return False


def _valid_study_when(value):
    if not isinstance(value, str):
        return False
    m = _STUDY_WHEN.match(value)
    if not m or not _valid_iso_date(m.group(1)):
        return False
    if m.group(2) is not None and (int(m.group(2)) > 23 or int(m.group(3)) > 59):
        return False
    return True


def _parse_roadmap(raw):
    if not isinstance(raw, list):
        raise NotesError("The roadmap section has the wrong shape.")
    out = []
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("text"), str) or not isinstance(item.get("done"), bool):
            raise NotesError("A roadmap item has the wrong shape.")
        text = _single_line(item["text"])
        if text:
            out.append({"text": text, "done": item["done"]})
    return out


def _parse_study(raw):
    if not isinstance(raw, list):
        raise NotesError("The study log section has the wrong shape.")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise NotesError("A study log item has the wrong shape.")
        when = item.get("when")
        minutes = item.get("minutes")
        topic = item.get("topic", "")
        if not _valid_study_when(when) or isinstance(minutes, bool) or not isinstance(minutes, int) or minutes < 0:
            raise NotesError("A study log item has the wrong shape.")
        if not isinstance(topic, str):
            raise NotesError("A study log item has the wrong shape.")
        out.append({"when": when, "minutes": minutes, "topic": _single_line(topic)})
    return out


def _parse_jobs(raw):
    if not isinstance(raw, list):
        raise NotesError("The jobs section has the wrong shape.")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise NotesError("A job item has the wrong shape.")
        status = item.get("status")
        company = item.get("company")
        role = item.get("role", "")
        when = item.get("date")
        if (not isinstance(status, str) or status not in JOB_STATUSES
                or not isinstance(company, str) or not isinstance(role, str) or not _valid_iso_date(when)):
            raise NotesError("A job item has the wrong shape.")
        clean_company = _single_line(company)
        if not clean_company:
            raise NotesError("A job item has an empty company name.")
        out.append({"status": status, "company": clean_company, "role": _single_line(role), "date": when})
    return out


def _parse_words(raw):
    if not isinstance(raw, list):
        raise NotesError("The hearing words section has the wrong shape.")
    out = []
    for item in raw:
        if not isinstance(item, str):
            raise NotesError("A hearing word has the wrong shape.")
        clean = _single_line(item)
        if clean:
            out.append(clean)
    return out


def _parse_end(raw):
    if not isinstance(raw, dict):
        raise NotesError("A fact entity has the wrong shape.")
    name = raw.get("name")
    kind = raw.get("type")
    if not isinstance(name, str) or not name.strip() or not isinstance(kind, str):
        raise NotesError("A fact entity has the wrong shape.")
    return {
        "name": name.strip(),
        "type": kind if kind in kb_ontology.TYPES else "Topic",
    }


def _parse_facts(raw):
    if not isinstance(raw, list):
        raise NotesError("The facts section has the wrong shape.")
    out = []
    for item in raw:
        if not isinstance(item, dict):
            raise NotesError("A fact has the wrong shape.")
        note = item.get("note")
        link = item.get("link")
        if not isinstance(note, str) or not note.strip() or not isinstance(link, str):
            raise NotesError("A fact has the wrong shape.")
        out.append({
            "note": note.strip(),
            "subject": _parse_end(item.get("subject")),
            "link": link if link in kb_ontology.LINKS else "note",
            "object": _parse_end(item.get("object")),
        })
    return out


def parse(text):
    """Validate and normalize an exported notes JSON string, or raise NotesError."""
    if not isinstance(text, str):
        raise NotesError("That file could not be read as text.")
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise NotesError("That file is too large (over 2 MB).")
    try:
        data = json.loads(text.lstrip("\ufeff"))
    except ValueError as error:
        raise NotesError("That file is not valid JSON.") from error
    if not isinstance(data, dict) or not REQUIRED_KEYS <= set(data.keys()):
        raise NotesError("That file does not have the expected sections.")
    fmt = data.get("format")
    if isinstance(fmt, bool) or fmt != FORMAT:
        raise NotesError("This notes file format is not supported.")
    if not _valid_iso_date(data.get("date")):
        raise NotesError("The export date in that file is invalid.")
    return {
        "format": FORMAT,
        "date": data["date"],
        "roadmap": _parse_roadmap(data["roadmap"]),
        "study_log": _parse_study(data["study_log"]),
        "jobs": _parse_jobs(data["jobs"]),
        "words": _parse_words(data["words"]),
        "settings": _clean_settings(data["settings"]),
        "facts": _parse_facts(data["facts"]),
    }


def _same_name_warning(fact):
    names = []
    for end in (fact["subject"], fact["object"]):
        name = end["name"].strip()
        if end["type"] == "Person" and name.casefold() != "you" and kb_store.known_name(name):
            if name not in names:
                names.append(name)
    return "; ".join(f"Friday already knows a {name}" for name in names)


def import_preview(text):
    """Check an exported file and return preview items: [{id, section, text, new, warning, ticked}]."""
    _require_personal_writable()
    data = parse(text)
    existing_roadmap = {it["text"]: it["done"] for it in memory.roadmap_items()}
    existing_study = {(e["when"], e["minutes"], e["topic"]) for e in memory.study_entries()}
    existing_jobs = {(j["company"].casefold(), j["role"].casefold()) for j in memory.job_entries()}
    existing_words = set(_read_words())

    items = []
    for i, it in enumerate(data["roadmap"]):
        if it["text"] in existing_roadmap:
            is_new = bool(it["done"] and not existing_roadmap[it["text"]])
        else:
            is_new = True
        items.append({"id": f"roadmap:{i}", "section": "roadmap", "text": _format_roadmap(it),
                      "new": is_new, "warning": "", "ticked": is_new})
    for i, e in enumerate(data["study_log"]):
        is_new = (e["when"], e["minutes"], e["topic"]) not in existing_study
        items.append({"id": f"study:{i}", "section": "study_log", "text": _format_study(e),
                      "new": is_new, "warning": "", "ticked": is_new})
    for i, j in enumerate(data["jobs"]):
        is_new = (j["company"].casefold(), j["role"].casefold()) not in existing_jobs
        items.append({"id": f"jobs:{i}", "section": "jobs", "text": _format_job(j),
                      "new": is_new, "warning": "", "ticked": is_new})
    for i, w in enumerate(data["words"]):
        is_new = w not in existing_words
        items.append({"id": f"words:{i}", "section": "words", "text": w,
                      "new": is_new, "warning": "", "ticked": is_new})
    if data["settings"]:
        current = _collect_settings()
        is_new = any(current[k] != v for k, v in data["settings"].items())
        items.append({"id": "settings:0", "section": "settings", "text": _format_settings_text(data["settings"]),
                      "new": is_new, "warning": "", "ticked": False})
    for i, f in enumerate(data["facts"]):
        is_new = not kb_store.has_sentence(f["note"])
        warning = _same_name_warning(f) if is_new else ""
        items.append({"id": f"fact:{i}", "section": "facts", "text": f["note"],
                      "new": is_new, "warning": warning, "ticked": is_new})
    return items


def _counts_summary(counts):
    labels = (
        ("roadmap", "roadmap topic", "roadmap topics"),
        ("study_log", "study log entry", "study log entries"),
        ("jobs", "job", "jobs"),
        ("words", "hearing word", "hearing words"),
        ("settings", "setting", "settings"),
        ("facts", "fact", "facts"),
    )
    parts = []
    for key, one, many in labels:
        n = counts[key]
        if n:
            parts.append(f"{n} {one if n == 1 else many}")
    return ", ".join(parts)


def apply(text, ids):
    """Validate the full file, then additively merge the chosen ids on a personal PC."""
    _require_personal_writable()
    data = parse(text)
    wanted = set(ids)
    counts = {"roadmap": 0, "study_log": 0, "jobs": 0, "words": 0, "settings": 0, "facts": 0}
    total_words = len(_read_words())

    try:
        for i, it in enumerate(data["roadmap"]):
            if f"roadmap:{i}" in wanted and memory.merge_roadmap_item(it["text"], it["done"]):
                counts["roadmap"] += 1

        existing_study = {(e["when"], e["minutes"], e["topic"]) for e in memory.study_entries()}
        for i, e in enumerate(data["study_log"]):
            key = (e["when"], e["minutes"], e["topic"])
            if f"study:{i}" in wanted and key not in existing_study:
                memory.add_study_line(e["when"], e["minutes"], e["topic"])
                existing_study.add(key)
                counts["study_log"] += 1

        existing_jobs = {(j["company"].casefold(), j["role"].casefold()) for j in memory.job_entries()}
        for i, j in enumerate(data["jobs"]):
            key = (j["company"].casefold(), j["role"].casefold())
            if f"jobs:{i}" in wanted and key not in existing_jobs:
                memory.add_job(j["company"], j["role"], j["status"], today=date.fromisoformat(j["date"]))
                existing_jobs.add(key)
                counts["jobs"] += 1

        existing_words = _read_words()
        existing_set = set(existing_words)
        new_words = []
        for i, w in enumerate(data["words"]):
            if f"words:{i}" in wanted and w not in existing_set:
                existing_set.add(w)
                new_words.append(w)
        if new_words:
            _append_words(new_words)
            counts["words"] = len(new_words)
        total_words = len(existing_words) + len(new_words)

        if "settings:0" in wanted and data["settings"]:
            for key, value in data["settings"].items():
                _SETTINGS_SPEC[key][1](value)
                counts["settings"] += 1

        for i, f in enumerate(data["facts"]):
            if f"fact:{i}" in wanted:
                if kb_store.has_sentence(f["note"]):
                    continue
                parsed_fact = {
                    "subject": {"name": f["subject"]["name"], "type": f["subject"]["type"], "other_names": []},
                    "link": f["link"],
                    "object": {"name": f["object"]["name"], "type": f["object"]["type"], "other_names": []},
                }
                kb_store.remember(parsed_fact, f["note"], source_kind="said", private=True)
                counts["facts"] += 1
    except (OSError, kb_store.KBError) as error:
        done = _counts_summary(counts)
        prefix = f"Import stopped after adding {done}" if done else "Import failed before adding anything"
        raise NotesError(f"{prefix} ({type(error).__name__}).") from error

    summary = _counts_summary(counts)
    message = f"Added {summary}." if summary else "Nothing new was added."
    if counts["words"] > 0 and total_words > MAX_WORDS:
        message += f" Hearing words now has {total_words} words; Friday uses the first {MAX_WORDS}."
    return {"counts": counts, "message": message}
