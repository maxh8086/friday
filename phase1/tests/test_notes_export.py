"""Work notes export and import (notes_export.py): Task 1 and Task 2 tests. Made-up data only; no phase1/data."""

import json
from datetime import date, datetime

import pytest

import hearing
import kb_store
import memory
import notes_export
import settings

T0 = 1_767_000_000.0


@pytest.fixture(autouse=True)
def isolated_words_file(tmp_path, monkeypatch):
    monkeypatch.setattr(hearing, "WORDS_FILE", tmp_path / "hearing_words.txt")
    yield


@pytest.fixture(autouse=True)
def writable_kb():
    kb_store.set_read_only(False)
    yield
    kb_store.set_read_only(False)


def _set_profile(profile):
    settings.PREFERENCES_FILE.write_text(json.dumps({"profile": profile}), encoding="utf-8")


def _fact(subject, link, obj, s_type="Person", o_type="Topic"):
    return {
        "subject": {"name": subject, "type": s_type, "other_names": []},
        "link": link,
        "object": {"name": obj, "type": o_type, "other_names": []},
    }


def _seed_work_pc():
    _set_profile("work")
    memory.setup()
    memory.complete_topic()
    memory.log_study(45, "Lists and dicts", when=datetime(2027, 1, 1, 9, 30))
    memory.add_job("Northwind Labs", "Python Developer", status="applied", today=date(2027, 1, 1))
    hearing.WORDS_FILE.write_text("FastAPI\nPydantic\n", encoding="utf-8")
    settings.save_local_voice("bm_george")
    settings.save_speech_speed(1.5)
    f = kb_store.remember(_fact("Priya", "likes", "tea"), "Priya likes tea.", now=T0)
    return f


# ---------------------------------------------------------------------------
# Task 1: Collect and build (work PC)
# ---------------------------------------------------------------------------
def test_preview_ticks_all_but_facts():
    _seed_work_pc()
    items = notes_export.preview()
    by_section = {}
    for item in items:
        assert set(item) == {"id", "section", "text", "ticked"}
        by_section.setdefault(item["section"], []).append(item)

    assert len(by_section["roadmap"]) == 12
    assert len(by_section["study_log"]) == 1
    assert len(by_section["jobs"]) == 1
    assert len(by_section["words"]) == 2
    assert len(by_section["settings"]) == 1
    assert len(by_section["facts"]) == 1

    for section in ("roadmap", "study_log", "jobs", "words", "settings"):
        assert all(it["ticked"] is True for it in by_section[section])
    assert all(it["ticked"] is False for it in by_section["facts"])
    assert by_section["settings"][0]["id"] == "settings:0"
    assert by_section["facts"][0]["id"].startswith("fact:")


def test_mail_calendar_private_project_and_org_facts_never_offered():
    _set_profile("work")
    open_person_topic = kb_store.remember(_fact("Priya", "likes", "tea"), "Priya likes tea.", now=T0)
    open_pref = kb_store.remember(
        _fact("Brief replies", "about", "meetings", s_type="Preference", o_type="Topic"),
        "You prefer brief replies about meetings.",
        now=T0 + 1,
    )
    open_corr = kb_store.remember(
        _fact("Name fix", "corrects", "Priya", s_type="Correction", o_type="Person"),
        "Priya is spelled with one y.",
        now=T0 + 2,
    )
    # Never offered:
    kb_store.remember(_fact("Asha", "likes", "coffee"), "Asha likes coffee.", source_kind="mail", now=T0 + 3)
    kb_store.remember(_fact("Asha", "attends", "Standup", o_type="Event"), "Asha attends Standup.",
                      source_kind="calendar", now=T0 + 4)
    kb_store.remember(_fact("Ravi", "likes", "chess"), "Ravi likes chess.", private=True, now=T0 + 5)
    kb_store.remember(_fact("Priya", "works_on", "Apollo", o_type="Project"),
                      "Priya works on Apollo.", now=T0 + 6)
    kb_store.remember(_fact("Priya", "member_of", "Contoso", o_type="Organisation"),
                      "Priya is a member of Contoso.", now=T0 + 7)
    kb_store.remember(_fact("Priya", "helps_with", "Release", o_type="Task"),
                      "Priya helps with Release.", now=T0 + 8)
    kb_store.remember(_fact("Priya", "attends", "Demo", o_type="Event"),
                      "Priya attends Demo.", now=T0 + 9)

    offered = kb_store.exportable_facts()
    assert [f["id"] for f in offered] == [open_person_topic.id, open_pref.id, open_corr.id]
    preview_facts = [it for it in notes_export.preview() if it["section"] == "facts"]
    assert len(preview_facts) == 3


def test_build_ignores_a_forbidden_id():
    _set_profile("work")
    allowed = kb_store.remember(_fact("Priya", "likes", "tea"), "Priya likes tea.", now=T0)
    private = kb_store.remember(_fact("Ravi", "likes", "chess"), "Ravi likes chess.", private=True, now=T0 + 1)
    project = kb_store.remember(_fact("Priya", "works_on", "Apollo", o_type="Project"),
                                "Priya works on Apollo.", now=T0 + 2)

    text = notes_export.build(
        [f"fact:{allowed.id}", f"fact:{private.id}", f"fact:{project.id}", "fact:99999"],
        date(2027, 1, 1),
    )
    data = json.loads(text)
    assert [f["note"] for f in data["facts"]] == ["Priya likes tea."]


def test_unticked_items_are_absent():
    f = _seed_work_pc()
    items = notes_export.preview()
    # Keep only roadmap:0 and words:1; leave study, jobs, settings, facts, and other items unticked
    selected = ["roadmap:0", "words:1"]
    text = notes_export.build(selected, date(2027, 1, 1))
    data = json.loads(text)

    assert data["format"] == 1
    assert data["date"] == "2027-01-01"
    assert len(data["roadmap"]) == 1
    assert data["roadmap"][0]["text"] == items[0]["text"].replace("[x] ", "")
    assert data["study_log"] == []
    assert data["jobs"] == []
    assert data["words"] == ["Pydantic"]
    assert data["settings"] == {}
    assert data["facts"] == []
    assert f.note not in text


def test_todos_shift_and_daily_log_absent():
    _seed_work_pc()
    memory.add_directive("SECRET-TODO-99")
    memory.set_shift("Evening shift SECRET-SHIFT", today=date(2027, 1, 1))
    memory.log_request("SECRET-DAILY-REQ", "SECRET-DAILY-REPLY", 1, 0.2, when=datetime(2027, 1, 1, 10, 0))

    items = notes_export.preview()
    text = notes_export.build([it["id"] for it in items], date(2027, 1, 1))
    data = json.loads(text)

    assert set(data.keys()) == {"format", "date", "roadmap", "study_log", "jobs", "words", "settings", "facts"}
    assert "SECRET-TODO-99" not in text
    assert "SECRET-SHIFT" not in text
    assert "SECRET-DAILY-REQ" not in text
    assert "SECRET-DAILY-REPLY" not in text


def test_export_refused_on_personal_pc():
    _set_profile("personal")
    with pytest.raises(notes_export.NotesError):
        notes_export.preview()
    with pytest.raises(notes_export.NotesError):
        notes_export.build([], date(2027, 1, 1))


# ---------------------------------------------------------------------------
# Task 2: Check and merge (personal PC)
# ---------------------------------------------------------------------------
def _make_export_json(
    *,
    fmt=1,
    when="2027-01-01",
    roadmap=(),
    study_log=(),
    jobs=(),
    words=(),
    cfg=None,
    facts=(),
):
    return json.dumps({
        "format": fmt,
        "date": when,
        "roadmap": list(roadmap),
        "study_log": list(study_log),
        "jobs": list(jobs),
        "words": list(words),
        "settings": {} if cfg is None else dict(cfg),
        "facts": list(facts),
    }, indent=2, ensure_ascii=False)


def test_import_adds_and_keeps_personal_items():
    _set_profile("personal")
    memory.setup()
    memory.log_study(20, "Personal topic", when=datetime(2027, 1, 1, 8, 0))
    memory.add_job("Contoso", "Data Analyst", status="interview", today=date(2027, 1, 1))
    hearing.WORDS_FILE.write_text("SQLite\n", encoding="utf-8")
    existing_fact = kb_store.remember(_fact("Dev", "likes", "coffee"), "Dev likes coffee.", now=T0)

    text = _make_export_json(
        roadmap=[{"text": "New Work Topic", "done": False}],
        study_log=[{"when": "2027-01-01 09:30", "minutes": 45, "topic": "Lists and dicts"}],
        jobs=[{"status": "applied", "company": "Northwind Labs", "role": "Python Developer", "date": "2027-01-01"}],
        words=["FastAPI"],
        facts=[{
            "note": "Priya likes tea.",
            "subject": {"type": "Person", "name": "Priya"},
            "link": "likes",
            "object": {"type": "Topic", "name": "tea"},
        }],
    )
    preview = notes_export.import_preview(text)
    assert all(it["new"] is True and it["ticked"] is True for it in preview)

    result = notes_export.apply(text, [it["id"] for it in preview if it["ticked"]])
    assert result["counts"] == {"roadmap": 1, "study_log": 1, "jobs": 1, "words": 1, "settings": 0, "facts": 1}
    assert result["message"]

    assert [e["topic"] for e in memory.study_entries()] == ["Personal topic", "Lists and dicts"]
    assert [(j["company"], j["status"]) for j in memory.job_entries()] == [
        ("Contoso", "interview"),
        ("Northwind Labs", "applied"),
    ]
    assert hearing._owner_words() == ["SQLite", "FastAPI"]
    assert any(it["text"] == "New Work Topic" for it in memory.roadmap_items())
    assert kb_store.get(existing_fact.id) is not None
    assert kb_store.has_sentence("Priya likes tea.")


def test_twice_adds_nothing():
    _set_profile("personal")
    memory.setup()
    text = _make_export_json(
        roadmap=[{"text": "Variables, types and f-strings", "done": True}, {"text": "Extra Topic", "done": False}],
        study_log=[{"when": "2027-01-01 09:30", "minutes": 45, "topic": "Lists"}],
        jobs=[{"status": "applied", "company": "Northwind", "role": "Dev", "date": "2027-01-01"}],
        words=["FastAPI"],
        facts=[{
            "note": "Priya likes tea.",
            "subject": {"type": "Person", "name": "Priya"},
            "link": "likes",
            "object": {"type": "Topic", "name": "tea"},
        }],
    )
    first_preview = notes_export.import_preview(text)
    first_ids = [it["id"] for it in first_preview if it["ticked"]]
    first = notes_export.apply(text, first_ids)
    assert first["counts"]["roadmap"] == 2
    assert first["counts"]["study_log"] == 1
    assert first["counts"]["jobs"] == 1
    assert first["counts"]["words"] == 1
    assert first["counts"]["facts"] == 1

    second_preview = notes_export.import_preview(text)
    assert all(it["new"] is False and it["ticked"] is False for it in second_preview)
    second = notes_export.apply(text, [it["id"] for it in second_preview])
    assert second["counts"] == {"roadmap": 0, "study_log": 0, "jobs": 0, "words": 0, "settings": 0, "facts": 0}


def test_existing_open_fact_stays_open():
    _set_profile("personal")
    existing = kb_store.remember(_fact("Priya", "likes", "tea"), "Priya likes tea.", now=T0)
    assert existing.private is False

    text = _make_export_json(facts=[{
        "note": "Priya likes tea.",
        "subject": {"type": "Person", "name": "Priya"},
        "link": "likes",
        "object": {"type": "Topic", "name": "tea"},
    }])
    preview = notes_export.import_preview(text)
    assert preview[0]["new"] is False
    assert preview[0]["ticked"] is False

    # Even if forced in ids, apply skips existing sentence and never flips it private
    result = notes_export.apply(text, ["fact:0"])
    assert result["counts"]["facts"] == 0
    assert kb_store.get(existing.id).private is False
    assert [f.id for f in kb_store.search("tea", open_only=True)] == [existing.id]


def test_imported_fact_is_private_and_not_in_open_search():
    _set_profile("personal")
    text = _make_export_json(facts=[{
        "note": "Priya enjoys matcha.",
        "subject": {"type": "AlienType", "name": "Priya"},
        "link": "invented_link",
        "object": {"type": "Topic", "name": "matcha"},
    }])
    parsed = notes_export.parse(text)
    assert parsed["facts"][0]["subject"]["type"] == "Topic"
    assert parsed["facts"][0]["link"] == "note"

    result = notes_export.apply(text, ["fact:0"])
    assert result["counts"]["facts"] == 1
    assert kb_store.search("matcha", open_only=True) == []
    found = kb_store.search("matcha", open_only=False)
    assert len(found) == 1
    assert found[0].private is True
    assert found[0].source_kind == "said"
    assert kb_store.panel_facts(include_private=False) == ([], 1)


def test_job_keeps_personal_status():
    _set_profile("personal")
    memory.setup()
    memory.add_job("Northwind Labs", "Python Developer", status="interview", today=date(2027, 1, 1))

    text = _make_export_json(jobs=[{
        "status": "applied",
        "company": "Northwind Labs",
        "role": "Python Developer",
        "date": "2027-01-02",
    }])
    preview = notes_export.import_preview(text)
    assert preview[0]["new"] is False
    assert preview[0]["ticked"] is False

    result = notes_export.apply(text, ["jobs:0"])
    assert result["counts"]["jobs"] == 0
    assert memory.job_entries() == [{
        "status": "interview",
        "company": "Northwind Labs",
        "role": "Python Developer",
        "date": "2027-01-01",
    }]


def test_roadmap_tick_from_either_side():
    _set_profile("personal")
    memory.setup()
    # Topic 0 ticked on personal, unticked in file -> stays ticked
    memory.complete_topic("Variables, types and f-strings")
    # Topic 1 unticked on personal, ticked in file -> gets ticked
    text = _make_export_json(roadmap=[
        {"text": "Variables, types and f-strings", "done": False},
        {"text": "Lists, dictionaries and loops", "done": True},
    ])
    preview = notes_export.import_preview(text)
    assert preview[0]["new"] is False and preview[0]["ticked"] is False
    assert preview[1]["new"] is True and preview[1]["ticked"] is True

    result = notes_export.apply(text, [it["id"] for it in preview if it["ticked"]])
    assert result["counts"]["roadmap"] == 1
    items = {it["text"]: it["done"] for it in memory.roadmap_items()}
    assert items["Variables, types and f-strings"] is True
    assert items["Lists, dictionaries and loops"] is True


def test_newlines_and_pipes_removed():
    _set_profile("personal")
    memory.setup()
    text = _make_export_json(
        roadmap=[{"text": "Topic one\n- [ ] Injected | pipe", "done": False}],
        study_log=[{"when": "2027-01-01 09:30", "minutes": 30, "topic": "Lists\n- 2027-01-02 | 99 min | Evil | pipe"}],
        jobs=[{"status": "applied", "company": "Acme\n| Corp", "role": "Dev\r\n| Lead", "date": "2027-01-01"}],
        words=["word1\nword2 | word3"],
    )
    preview = notes_export.import_preview(text)
    notes_export.apply(text, [it["id"] for it in preview if it["ticked"]])

    assert len(memory.study_entries()) == 1
    assert "\n" not in memory.study_entries()[0]["topic"]
    assert "|" not in memory.study_entries()[0]["topic"]
    assert len(memory.job_entries()) == 1
    assert memory.job_entries()[0]["company"] == "Acme Corp"
    assert memory.job_entries()[0]["role"] == "Dev Lead"
    roadmap_texts = [it["text"] for it in memory.roadmap_items()]
    assert "Injected" in roadmap_texts[-1]
    assert len(roadmap_texts) == 13
    assert hearing._owner_words() == ["word1 word2 word3"]


def test_bad_files_change_nothing():
    _set_profile("personal")
    memory.setup()
    bad_files = [
        "not json at all",
        json.dumps([1, 2, 3]),
        _make_export_json(fmt=2),
        _make_export_json(fmt=True),
        _make_export_json(when="01-01-2027"),
        json.dumps({"format": 1, "date": "2027-01-01"}),  # missing sections
        json.dumps({
            "format": 1, "date": "2027-01-01", "roadmap": "wrong",
            "study_log": [], "jobs": [], "words": [], "settings": {}, "facts": [],
        }),
        _make_export_json(facts=["not a dict"]),
        _make_export_json(jobs=[{"status": "hired", "company": "Acme", "role": "Dev", "date": "2027-01-01"}]),
        _make_export_json(words=["x" * (3 * 1024 * 1024)]),  # > 2 MB
    ]
    for bad in bad_files:
        with pytest.raises(notes_export.NotesError):
            notes_export.parse(bad)
        with pytest.raises(notes_export.NotesError):
            notes_export.apply(bad, ["roadmap:0", "fact:0"])

    assert memory.study_entries() == []
    assert memory.job_entries() == []
    assert hearing._owner_words() == []
    assert not kb_store.has_facts()


def test_same_name_warns():
    _set_profile("personal")
    kb_store.remember(_fact("Priya", "likes", "coffee"), "Priya likes coffee.", now=T0)
    kb_store.remember(_fact("You", "likes", "Python"), "I like Python.", now=T0 + 1)

    text = _make_export_json(facts=[
        {
            "note": "Priya likes tea.",
            "subject": {"type": "Person", "name": "Priya"},
            "link": "likes",
            "object": {"type": "Topic", "name": "tea"},
        },
        {
            "note": "You like cycling.",
            "subject": {"type": "Person", "name": "You"},
            "link": "likes",
            "object": {"type": "Topic", "name": "cycling"},
        },
        {
            "note": "Rohan likes music.",
            "subject": {"type": "Person", "name": "Rohan"},
            "link": "likes",
            "object": {"type": "Topic", "name": "music"},
        },
    ])
    preview = notes_export.import_preview(text)
    assert preview[0]["warning"] == "Friday already knows a Priya"
    assert preview[1]["warning"] == ""
    assert preview[2]["warning"] == ""


def test_over_60_words_is_said():
    _set_profile("personal")
    existing = [f"baseword{i}" for i in range(55)]
    hearing.WORDS_FILE.write_text("\n".join(existing) + "\n", encoding="utf-8")

    text = _make_export_json(words=[f"newword{i}" for i in range(10)])
    preview = notes_export.import_preview(text)
    result = notes_export.apply(text, [it["id"] for it in preview if it["ticked"]])

    assert result["counts"]["words"] == 10
    assert "60" in result["message"]
    assert len(hearing._owner_words()) == 60


def test_settings_only_when_ticked_and_bad_values_ignored():
    _set_profile("personal")
    settings.save_local_voice("hf_alpha")
    settings.save_speech_speed(1.25)
    settings.save_sounds(True)

    text = _make_export_json(cfg={
        "local_voice": "bm_george",
        "voice_effect": "robot",       # invalid -> ignored
        "speech_speed": 99,            # invalid -> ignored
        "listen_language": "fr",       # invalid -> ignored
        "sounds": "yes",               # invalid (not bool) -> ignored
        "daily_summary": False,        # valid
    })
    preview = notes_export.import_preview(text)
    cfg_item = next(it for it in preview if it["section"] == "settings")
    assert cfg_item["id"] == "settings:0"
    assert cfg_item["ticked"] is False

    # Unticked: nothing applied
    res_unticked = notes_export.apply(text, [])
    assert res_unticked["counts"]["settings"] == 0
    assert settings.local_voice() == "hf_alpha"
    assert settings.daily_summary() is True

    # Ticked: valid settings applied, invalid values ignored
    res_ticked = notes_export.apply(text, ["settings:0"])
    assert res_ticked["counts"]["settings"] == 2
    assert settings.local_voice() == "bm_george"
    assert settings.daily_summary() is False
    assert settings.voice_effect() == "off"
    assert settings.speech_speed() == 1.25
    assert settings.listen_language() == "en+hi"
    assert settings.sounds() is True


def test_import_refused_on_work_pc_and_on_read_only_copy():
    text = _make_export_json(words=["FastAPI"])

    _set_profile("work")
    with pytest.raises(notes_export.NotesError):
        notes_export.import_preview(text)
    with pytest.raises(notes_export.NotesError):
        notes_export.apply(text, ["words:0"])

    _set_profile("personal")
    kb_store.set_read_only(True)
    with pytest.raises(notes_export.NotesError):
        notes_export.import_preview(text)
    with pytest.raises(notes_export.NotesError):
        notes_export.apply(text, ["words:0"])
    assert hearing._owner_words() == []
