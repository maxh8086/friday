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
    'plans and other details. For note, the subject is who or what it is about and the object repeats the detail.'
)

_ENTITY = {
    "type": "object",
    "properties": {
        "name": {"type": "string"},
        "type": {"type": "string", "enum": list(TYPES)},
        "other_names": {"type": "array", "items": {"type": "string"}, "maxItems": 3},
    },
    "required": ["name", "type", "other_names"],
    "additionalProperties": False,
}

SCHEMA = {
    "type": "object",
    "properties": {
        "subject": _ENTITY,
        "link": {"type": "string", "enum": list(LINKS)},
        "object": _ENTITY,
    },
    "required": ["subject", "link", "object"],
    "additionalProperties": False,
}

MAX_NAME = 80
MAX_OTHER_NAMES = 3
CHAT_PATH = "/v1/chat/completions"
TIMEOUT_SECONDS = 60


def request_body(sentence, model):
    """The OpenAI-style chat request for llama-server, asking for exactly one fact in the schema's shape."""
    return {
        "model": model,
        "messages": [
            {"role": "system", "content": PROMPT},
            {"role": "user", "content": sentence},
        ],
        "temperature": 0,
        "stream": False,
        "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "fact", "strict": True, "schema": SCHEMA},
        },
    }


def extract(sentence, model, ask):
    """Turn one sentence into a fact dict, or None when the answer does not fit. ask(path, body, timeout=...) is
    like local_chat.request; its own errors are not caught here."""
    reply = ask(CHAT_PATH, request_body(sentence, model), timeout=TIMEOUT_SECONDS)
    try:
        fact = json.loads(reply["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    if not isinstance(fact, dict):
        return None
    subject = _entity(fact.get("subject"))
    obj = _entity(fact.get("object"))
    link = fact.get("link")
    if subject is None or obj is None or link not in LINKS:
        return None
    from_types, to_types = LINKS[link]
    if subject["type"] not in from_types or obj["type"] not in to_types:
        link = "note"
    return {"subject": subject, "link": link, "object": obj}


def _entity(value):
    if not isinstance(value, dict):
        return None
    name = value.get("name")
    kind = value.get("type")
    others = value.get("other_names", [])
    if not isinstance(name, str) or not 0 < len(name.strip()) <= MAX_NAME:
        return None
    if kind not in TYPES or not isinstance(others, list) or not all(isinstance(o, str) for o in others):
        return None
    name = name.strip()
    kept = []
    for other in others:
        other = other.strip()
        if other and other.casefold() != name.casefold() and other not in kept:
            kept.append(other)
    return {"name": name, "type": kind, "other_names": kept[:MAX_OTHER_NAMES]}
