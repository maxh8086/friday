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


def test_core_types_and_links_are_unchanged():
    assert TYPES == ("Person", "Organisation", "Project", "Topic", "Task", "Preference", "Correction", "Event")
    assert LINKS == {
        "works_on": (("Person",), ("Project",)),
        "helps_with": (("Person",), ("Project", "Task", "Topic")),
        "member_of": (("Person",), ("Organisation",)),
        "likes": (("Person",), ("Topic", "Person", "Organisation", "Project")),
        "dislikes": (("Person",), ("Topic", "Person", "Organisation", "Project")),
        "about": (("Project", "Task", "Event", "Preference"), ("Topic", "Project")),
        "attends": (("Person",), ("Event",)),
        "corrects": (("Correction",), TYPES),
        "note": (TYPES, TYPES),
    }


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
        'plans and other details. For note, the subject is who or what it is about and the object repeats the detail. '
        'When the sentence says how two people or things are related and none of the links says it, use note and '
        'also fill new_type_suggestion with kind link, a short lower-case name and a one-line description. For '
        'example "Asha coaches Ben" gives {"kind": "link", "name": "coaches", "description": "one person coaches '
        'another"}. For dates, places, favourites and plans new_type_suggestion stays null.'
    )
    assert PROMPT == expected


def test_schema_is_strict_and_limits_names_types_and_links():
    assert SCHEMA["type"] == "object"
    assert SCHEMA["required"] == ["subject", "link", "object", "new_type_suggestion"]
    suggestion = SCHEMA["properties"]["new_type_suggestion"]["anyOf"]
    assert suggestion[0] == {"type": "null"}
    assert suggestion[1]["properties"]["kind"]["enum"] == ["type", "link"]
    assert suggestion[1]["required"] == ["kind", "name", "description"]
    assert suggestion[1]["additionalProperties"] is False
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
    assert got == {**answer("Ravi", "helps_with", "SVM project", o_alt=["एसवीएम प्रोजेक्ट"], s_alt=["रवि"]),
                   "suggestion": None}
    path, body, timeout = ask.calls[0]
    assert body["messages"][1]["content"] == "Ravi helps with the SVM project"
    assert body["response_format"]["json_schema"]["strict"] is True
    assert timeout


def with_suggestion(content, suggestion):
    return {**content, "new_type_suggestion": suggestion}


def test_a_valid_type_suggestion_is_returned():
    suggestion = {"kind": "type", "name": "Hobby Class", "description": "A regular activity done for fun."}
    ask = fake_ask(with_suggestion(answer("You", "note", "plays chess", s_type="Person", o_type="Event"),
                                   suggestion))
    got = kb_ontology.extract("I play chess on Sundays", "m", ask)
    assert got["suggestion"] == suggestion
    assert got["link"] == "note"


def test_a_valid_link_suggestion_is_returned():
    suggestion = {"kind": "link", "name": "mentors", "description": "Teaches or guides the other person."}
    ask = fake_ask(with_suggestion(answer("Ravi", "note", "Priya", s_type="Person", o_type="Person"), suggestion))
    assert kb_ontology.extract("Ravi mentors Priya", "m", ask)["suggestion"] == suggestion


@pytest.mark.parametrize("bad", [
    {"kind": "colour", "name": "Colour", "description": "A shade."},          # kind not type or link
    {"kind": "type", "name": "H0bby", "description": "A regular activity."},   # digit in the name
    {"kind": "type", "name": "A", "description": "A regular activity."},       # one letter
    {"kind": "type", "name": "x" * 31, "description": "A regular activity."},  # 31 characters
    {"kind": "type", "name": "Hobby", "description": "d" * 121},               # description over 120
    {"kind": "type", "name": "Hobby", "description": ""},                      # empty description
])
def test_a_bad_suggestion_is_dropped_and_the_fact_is_kept(bad):
    ask = fake_ask(with_suggestion(answer("You", "note", "plays chess", s_type="Person", o_type="Event"), bad))
    got = kb_ontology.extract("I play chess", "m", ask)
    assert got is not None
    assert got["suggestion"] is None
    assert got["object"]["name"] == "plays chess"


def test_no_suggestion_is_none():
    ask = fake_ask(with_suggestion(answer("Ravi", "helps_with", "SVM project"), None))
    assert kb_ontology.extract("Ravi helps with SVM", "m", ask)["suggestion"] is None


def test_request_body_offers_accepted_types_and_links_in_the_schema():
    grown = {"types": ["Hobby"], "links": {"practises": (("Person",), ("Hobby",))}}
    body = kb_ontology.request_body("Ravi practises chess", "m", grown)
    schema = body["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["subject"]["properties"]["type"]["enum"] == list(TYPES) + ["Hobby"]
    assert schema["properties"]["link"]["enum"] == list(LINKS) + ["practises"]
    assert "Hobby" in body["messages"][0]["content"]
    assert kb_ontology.request_body("Ravi practises chess", "m")["response_format"]["json_schema"]["schema"] == SCHEMA


def test_accepted_type_and_link_pass_the_check_when_given_as_grown():
    grown = {"types": ["Hobby"], "links": {"practises": (("Person",), ("Hobby",))}}
    ask = fake_ask(answer("Ravi", "practises", "chess", s_type="Person", o_type="Hobby"))
    got = kb_ontology.extract("Ravi practises chess", "m", ask, grown=grown)
    assert got["link"] == "practises" and got["object"]["type"] == "Hobby"


def test_a_type_that_is_not_accepted_gives_none():
    ask = fake_ask(answer("Ravi", "note", "chess", s_type="Person", o_type="Hobby"))
    assert kb_ontology.extract("Ravi plays chess", "m", ask) is None
    grown = {"types": ["Hobby"], "links": {}}
    assert kb_ontology.extract("Ravi plays chess", "m", ask, grown=grown)["object"]["type"] == "Hobby"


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
