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
