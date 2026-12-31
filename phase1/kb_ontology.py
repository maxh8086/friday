"""
The memory's vocabulary: the core types and links, the request that turns a sentence into one fact, and the
check of the model's answer. The model fills blanks only; code decides what is allowed.
"""

import json

TYPES = ("Person", "Organisation", "Project", "Topic", "Task", "Preference", "Correction", "Event")

# link -> (types it may start from, types it may point to)
LINKS = {
    "works_on": (("Person",), ("Project",)),
    "helps_with": (("Person",), ("Project", "Task", "Topic")),
    "member_of": (("Person",), ("Organisation",)),
    "likes": (("Person",), ("Topic", "Person", "Organisation", "Project")),
    "dislikes": (("Person",), ("Topic", "Person", "Organisation", "Project")),
    "about": (("Project", "Task", "Event", "Preference"), ("Topic", "Project")),
    "attends": (("Person",), ("Event",)),
    "corrects": (("Correction",), TYPES),
    "note": (TYPES, TYPES),   # anything that is not clearly one of the links above
}

PROMPT = (
    'Turn the sentence into one fact: a subject, a link and an object. Keep names as they were said. '
    'When the speaker means themselves the subject is the Person named "You". other_names: the same name '
    'written in the other script (Latin or Devanagari).\n'
    'Links: works_on (person to project), helps_with (person to project, task or topic), member_of '
    '(person to organisation), likes, dislikes, about, attends (person to event).\n'
    'Use note for anything that is not clearly one of these links: dates, birthdays, places, favourites, '
    'plans and other details. For note, the subject is who or what it is about and the object repeats the detail. '
    # Without the example Gemma never suggested anything (tried on the real model, 31 December 2026).
    'When the sentence says how two people or things are related and none of the links says it, use note and '
    'also fill new_type_suggestion with kind link, a short lower-case name and a one-line description. For '
    'example "Asha coaches Ben" gives {"kind": "link", "name": "coaches", "description": "one person coaches '
    'another"}. For dates, places, favourites and plans new_type_suggestion stays null.'
)

MAX_NAME = 80
MAX_OTHER_NAMES = 3
MIN_SUGGESTED_NAME = 2
MAX_SUGGESTED_NAME = 30
MAX_DESCRIPTION = 120
CHAT_PATH = "/v1/chat/completions"
TIMEOUT_SECONDS = 60


def _allowed(grown):
    """(types, links) allowed for one answer: the core ones, plus the accepted (confirmed) types and links in grown.
    note may point to any allowed type. The core LINKS are never changed."""
    if not grown:
        return TYPES, LINKS
    types = TYPES + tuple(t for t in grown.get("types", []) if t not in TYPES)
    links = dict(LINKS)
    for name, (from_types, to_types) in grown.get("links", {}).items():
        if name not in LINKS:
            links[name] = (tuple(from_types), tuple(to_types))
    links["note"] = (types, types)
    return types, links


def _schema(types, links):
    entity = {
        "type": "object",
        "properties": {
            "name": {"type": "string"},
            "type": {"type": "string", "enum": list(types)},
            "other_names": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
        },
        "required": ["name", "type", "other_names"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "subject": entity,
            "link": {"type": "string", "enum": list(links)},
            "object": entity,
            "new_type_suggestion": {
                "anyOf": [
                    {"type": "null"},
                    {
                        "type": "object",
                        "properties": {
                            "kind": {"type": "string", "enum": ["type", "link"]},
                            "name": {"type": "string"},
                            "description": {"type": "string"},
                        },
                        "required": ["kind", "name", "description"],
                        "additionalProperties": False,
                    },
                ],
            },
        },
        "required": ["subject", "link", "object", "new_type_suggestion"],
        "additionalProperties": False,
    }


SCHEMA = _schema(TYPES, LINKS)


def request_body(sentence, model, grown=None):
    """The OpenAI-style chat request for llama-server, asking for exactly one fact in the schema's shape.
    grown: the accepted types and links (kb_store.grown()); they are offered to the model too."""
    types, links = _allowed(grown)
    system = PROMPT
    extra_types = [t for t in types if t not in TYPES]
    extra_links = [name for name in links if name not in LINKS]
    if extra_types or extra_links:
        system += (f" Also allowed: types {', '.join(extra_types) or 'none'}; "
                   f"links {', '.join(extra_links) or 'none'}.")
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": sentence},
        ],
        "temperature": 0,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "fact", "strict": True, "schema": _schema(types, links)},
        },
    }


def extract(sentence, model, ask, grown=None):
    """Turn one sentence into a fact dict, or None when the answer does not fit. ask(path, body, timeout=...) is
    like local_chat.request; its own errors are not caught here. The fact's "suggestion" is a checked new type or
    link ({kind, name, description}) or None; a bad suggestion is dropped and the fact is kept."""
    reply = ask(CHAT_PATH, request_body(sentence, model, grown), timeout=TIMEOUT_SECONDS)
    try:
        fact = json.loads(reply["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    if not isinstance(fact, dict):
        return None
    types, links = _allowed(grown)
    subject = _entity(fact.get("subject"), types)
    obj = _entity(fact.get("object"), types)
    link = fact.get("link")
    if subject is None or obj is None or link not in links:
        return None
    from_types, to_types = links[link]
    if subject["type"] not in from_types or obj["type"] not in to_types:
        link = "note"
    return {"subject": subject, "link": link, "object": obj,
            "suggestion": _suggestion(fact.get("new_type_suggestion"))}


def _suggestion(value):
    """{kind, name, description} when the suggestion is valid, else None. The name is 2 to 30 letters, spaces or
    underscores; the description is 1 to 120 characters."""
    if not isinstance(value, dict):
        return None
    kind, name, description = value.get("kind"), value.get("name"), value.get("description")
    if kind not in ("type", "link") or not isinstance(name, str) or not isinstance(description, str):
        return None
    name = " ".join(name.split())
    description = " ".join(description.split())
    if not MIN_SUGGESTED_NAME <= len(name) <= MAX_SUGGESTED_NAME:
        return None
    if not all(ch.isalpha() or ch in " _" for ch in name):
        return None
    if not 0 < len(description) <= MAX_DESCRIPTION:
        return None
    return {"kind": kind, "name": name, "description": description}


def _entity(value, types=TYPES):
    if not isinstance(value, dict):
        return None
    name = value.get("name")
    kind = value.get("type")
    others = value.get("other_names", [])
    if not isinstance(name, str) or not 0 < len(name.strip()) <= MAX_NAME:
        return None
    if kind not in types or not isinstance(others, list) or not all(isinstance(o, str) for o in others):
        return None
    name = name.strip()
    kept = []
    for other in others:
        other = other.strip()
        if other and other.casefold() != name.casefold() and other not in kept:
            kept.append(other)
    return {"name": name, "type": kind, "other_names": kept[:MAX_OTHER_NAMES]}
