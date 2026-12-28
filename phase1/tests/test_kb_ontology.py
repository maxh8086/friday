"""kb_ontology: the allowed types and links, the request sent to the model, and checking its answer. No real model."""

import json

import pytest

import kb_ontology
from kb_ontology import LINKS, PROMPT, SCHEMA, TYPES


def fake_ask(content=None, raw=None):
    """Stands in for local_chat.request: returns the llama-server shape with the given message content."""
    calls = []

    def ask(path, body=None, timeout=10):
        calls.append((path, body, timeout))
        text = raw if raw is not None else json.dumps(content, ensure_ascii=False)
        return {"choices": [{"message": {"content": text}}]}
    ask.calls = calls
    return ask


def answer(subject, link, obj, s_type="Person", o_type="Project", s_alt=None, o_alt=None):
    return {
        "subject": {"name": subject, "type": s_type, "other_names": s_alt or []},
        "link": link,
        "object": {"name": obj, "type": o_type, "other_names": o_alt or []},
    }


def test_types_are_the_eight_core_types():
    assert TYPES == ("Person", "Organisation", "Project", "Topic", "Task", "Preference", "Correction", "Event")


def test_links_are_the_core_links_with_their_allowed_types():
    assert set(LINKS) == {"works_on", "helps_with", "member_of", "likes", "dislikes", "about",
                          "attends", "corrects", "note"}
    assert LINKS["works_on"] == (("Person",), ("Project",))
    assert LINKS["helps_with"] == (("Person",), ("Project", "Task", "Topic"))
    assert LINKS["member_of"] == (("Person",), ("Organisation",))
    assert LINKS["attends"] == (("Person",), ("Event",))
    assert LINKS["corrects"][0] == ("Correction",)
    assert set(LINKS["note"][0]) == set(TYPES) and set(LINKS["note"][1]) == set(TYPES)


def test_prompt_is_the_text_tried_on_the_real_model():
    expected = (
        'Turn the sentence into one fact: a subject, a link and an object. Keep names as they were said. '
        'When the speaker means themselves the subject is the Person named "You". other_names: the same name '
        'written in the other script (Latin or Devanagari).\n'
        'Links: works_on (person to project), helps_with (person to project, task or topic), member_of '
        '(person to organisation), likes, dislikes, about, attends (person to event).\n'
        'Use note for anything that is not clearly one of these links: dates, birthdays, places, favourites, '
        'plans and other details. For note, the subject is who or what it is about and the object repeats the detail.'
    )
    assert PROMPT == expected


def test_schema_is_strict_and_limits_names_types_and_links():
    assert SCHEMA["type"] == "object"
    assert SCHEMA["required"] == ["subject", "link", "object"]
    assert SCHEMA["additionalProperties"] is False
    assert SCHEMA["properties"]["link"]["enum"] == list(LINKS)
    for side in ("subject", "object"):
        entity = SCHEMA["properties"][side]
        assert entity["properties"]["type"]["enum"] == list(TYPES)
        assert entity["properties"]["other_names"]["maxItems"] == 3
        assert entity["properties"]["other_names"]["items"] == {"type": "string"}
        assert entity["additionalProperties"] is False


def test_request_body_is_the_openai_shape_llama_server_takes():
    body = kb_ontology.request_body("Ravi helps with the SVM project", "gemma-test")
    assert body["model"] == "gemma-test"
    assert body["messages"] == [{"role": "system", "content": PROMPT},
                                {"role": "user", "content": "Ravi helps with the SVM project"}]
    assert body["temperature"] == 0
    assert body["stream"] is False
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    rf = body["response_format"]
    assert rf["type"] == "json_schema"
    assert rf["json_schema"] == {"name": "fact", "strict": True, "schema": SCHEMA}


def test_extract_returns_the_checked_fact():
    ask = fake_ask(answer("Ravi", "helps_with", "SVM project", o_alt=["एसवीएम प्रोजेक्ट"], o_type="Project",
                          s_alt=["रवि"]))
    got = kb_ontology.extract("Ravi helps with the SVM project", "gemma-test", ask)
    assert got == answer("Ravi", "helps_with", "SVM project", o_alt=["एसवीएम प्रोजेक्ट"], s_alt=["रवि"])
    path, body, timeout = ask.calls[0]
    assert body["messages"][1]["content"] == "Ravi helps with the SVM project"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert timeout


def test_a_link_whose_types_are_not_allowed_becomes_note():
    ask = fake_ask(answer("Ravi", "works_on", "tea", s_type="Person", o_type="Topic"))
    got = kb_ontology.extract("Ravi works on tea", "m", ask)
    assert got["link"] == "note"
    assert got["object"]["name"] == "tea"


def test_a_plain_detail_is_kept_as_note():
    ask = fake_ask(answer("You", "note", "birthday 14 March", s_type="Person", o_type="Event"))
    assert kb_ontology.extract("My birthday is on 14 March", "m", ask)["link"] == "note"


def test_other_names_equal_to_the_name_are_dropped():
    ask = fake_ask(answer("Ravi", "likes", "Cricket", s_type="Person", o_type="Topic",
                          s_alt=["ravi", "रवि"], o_alt=["cricket"]))
    got = kb_ontology.extract("Ravi likes cricket", "m", ask)
    assert got["subject"]["other_names"] == ["रवि"]
    assert got["object"]["other_names"] == []


@pytest.mark.parametrize("bad", [
    answer("", "helps_with", "SVM project"),                         # empty name
    answer("   ", "helps_with", "SVM project"),                       # blank name
    answer("x" * 81, "helps_with", "SVM project"),                     # too long
    answer("Ravi", "helps_with", "SVM project", s_type="Robot"),       # type not in the list
    answer("Ravi", "marries", "SVM project"),                          # link not in the list
    answer("Ravi", "helps_with", "SVM project", s_alt=[3]),            # other name not a string
])
def test_anything_wrong_in_the_answer_gives_none(bad):
    assert kb_ontology.extract("some sentence", "m", fake_ask(bad)) is None


def test_a_name_of_eighty_characters_is_allowed():
    ask = fake_ask(answer("R" * 80, "helps_with", "SVM project"))
    assert kb_ontology.extract("sentence", "m", ask)["subject"]["name"] == "R" * 80


def test_text_that_is_not_json_gives_none():
    assert kb_ontology.extract("sentence", "m", fake_ask(raw="not json at all")) is None


def test_a_reply_without_choices_gives_none():
    def ask(path, body=None, timeout=10):
        return {"error": "no choices"}
    assert kb_ontology.extract("sentence", "m", ask) is None


def test_errors_from_ask_are_not_caught():
    def ask(path, body=None, timeout=10):
        raise RuntimeError("llama-server is down")
    with pytest.raises(RuntimeError):
        kb_ontology.extract("sentence", "m", ask)
