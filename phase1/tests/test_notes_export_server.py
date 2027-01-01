"""Server WebSocket messages for work notes export and personal import (server.py, notes_export.py).

Made-up data only; no phase1/data, no network, no model.
"""

import json
import logging
import threading
from datetime import date, datetime
from pathlib import Path

import pytest

import conversations
import hearing
import kb_store
import memory
import notes_export
import server
import settings
from test_listening import env, run  # noqa: F401

T0 = 1_767_000_000.0
SECRET_FACT = "Priya prefers green tea in the afternoon."
SECRET_JOB = "Northwind Secret Labs"
SECRET_TOPIC = "Secret Decorators Study"
SECRET_WORD = "FastAPISecret"
SECRET_ROADMAP = "Secret Asyncio Module"


class FakeWS:
    """The asking page's socket: records what is sent to it and nothing else."""

    def __init__(self):
        self.sent = []

    async def send_json(self, message):
        self.sent.append(message)


@pytest.fixture(autouse=True)
def isolated_words_and_kb(tmp_path, monkeypatch):
    monkeypatch.setattr(hearing, "WORDS_FILE", tmp_path / "hearing_words.txt")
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


def _seed_work_notes():
    _set_profile("work")
    memory.setup()
    memory.merge_roadmap_item(SECRET_ROADMAP, False)
    memory.log_study(45, SECRET_TOPIC, when=datetime(2027, 1, 1, 9, 30))
    memory.add_job(SECRET_JOB, "Python Developer", status="applied", today=date(2027, 1, 1))
    hearing.WORDS_FILE.write_text(f"{SECRET_WORD}\n", encoding="utf-8")
    settings.save_local_voice("bm_george")
    kb_store.remember(_fact("Priya", "likes", "green tea"), SECRET_FACT, now=T0)


def test_export_preview_and_build_answer_asking_page_only(env, monkeypatch):
    _seed_work_notes()
    worker_threads = []
    real_preview = notes_export.preview

    def tracked_preview():
        worker_threads.append(threading.get_ident())
        return real_preview()

    monkeypatch.setattr(notes_export, "preview", tracked_preview)
    main_thread = threading.get_ident()
    ws = FakeWS()

    run(env, lambda: env.j.notes_export_message(ws, "export_preview", {}))
    assert worker_threads and worker_threads[0] != main_thread
    assert len(ws.sent) == 1
    assert ws.sent[0]["type"] == "export_items"
    items = ws.sent[0]["items"]
    fact_items = [it for it in items if it["section"] == "facts"]
    assert any(it["text"] == SECRET_FACT and it["ticked"] is False for it in fact_items)
    chosen = [it["id"] for it in items if it["ticked"]] + [fact_items[0]["id"]]

    run(env, lambda: env.j.notes_export_message(ws, "export_build", {"ids": chosen}))
    assert len(ws.sent) == 2
    reply = ws.sent[1]
    assert reply["type"] == "export_file"
    assert reply["name"] == f"friday-notes-{date.today().isoformat()}.json"
    data = json.loads(reply["text"])
    assert data["date"] == date.today().isoformat()
    assert [f["note"] for f in data["facts"]] == [SECRET_FACT]
    assert env.sent == []


def test_import_preview_and_apply_answer_asking_page_only(env, monkeypatch):
    _seed_work_notes()
    all_ids = [it["id"] for it in notes_export.preview()]
    export_text = notes_export.build(all_ids, date(2027, 1, 1))

    # Switch to a clean personal PC
    _set_profile("personal")
    memory.ROADMAP.unlink(missing_ok=True)
    memory.STUDY_LOG.unlink(missing_ok=True)
    memory.JOBS.unlink(missing_ok=True)
    hearing.WORDS_FILE.unlink(missing_ok=True)
    kb_store.PATH.unlink(missing_ok=True)
    memory.setup()

    worker_threads = []
    real_apply = notes_export.apply

    def tracked_apply(text, ids):
        worker_threads.append(threading.get_ident())
        return real_apply(text, ids)

    monkeypatch.setattr(notes_export, "apply", tracked_apply)
    main_thread = threading.get_ident()
    ws = FakeWS()

    run(env, lambda: env.j.notes_export_message(ws, "import_preview", {"text": export_text}))
    assert len(ws.sent) == 1
    assert ws.sent[0]["type"] == "import_items"
    items = ws.sent[0]["items"]
    assert any(it["text"] == SECRET_ROADMAP and it["new"] is True and it["ticked"] is True for it in items)
    assert any(it["text"] == SECRET_FACT and it["new"] is True and it["ticked"] is True for it in items)

    chosen = [it["id"] for it in items if it["ticked"]]
    run(env, lambda: env.j.notes_export_message(ws, "import_apply", {"text": export_text, "ids": chosen}))
    assert worker_threads and worker_threads[0] != main_thread
    assert len(ws.sent) == 2
    done = ws.sent[1]
    assert done["type"] == "import_done"
    assert done["counts"]["facts"] == 1
    assert done["counts"]["jobs"] == 1
    assert "Added" in done["message"]
    assert kb_store.has_sentence(SECRET_FACT)
    assert env.sent == []


def test_wrong_profile_and_bad_input_refusals(env):
    ws = FakeWS()
    _set_profile("personal")
    run(env, lambda: env.j.notes_export_message(ws, "export_preview", {}))
    run(env, lambda: env.j.notes_export_message(ws, "export_build", {"ids": []}))
    assert [m["type"] for m in ws.sent] == ["error", "error"]
    assert all("work computer" in m["message"] for m in ws.sent)

    ws.sent.clear()
    _set_profile("work")
    run(env, lambda: env.j.notes_export_message(ws, "import_preview", {"text": "{}"}))
    run(env, lambda: env.j.notes_export_message(ws, "import_apply", {"text": "{}", "ids": []}))
    assert [m["type"] for m in ws.sent] == ["error", "error"]
    assert all("personal computer" in m["message"] for m in ws.sent)

    ws.sent.clear()
    _set_profile("personal")
    run(env, lambda: env.j.notes_export_message(ws, "import_preview", {"text": "not json"}))
    kb_store.set_read_only(True)
    run(env, lambda: env.j.notes_export_message(ws, "import_apply", {"text": "{}", "ids": []}))
    assert [m["type"] for m in ws.sent] == ["error", "error"]
    assert "valid JSON" in ws.sent[0]["message"]
    assert "copy" in ws.sent[1]["message"]
    assert env.sent == []


def test_no_content_in_log_or_store(env, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    stored = []
    monkeypatch.setattr(conversations, "append", lambda turn, *a, **k: stored.append(turn))

    _seed_work_notes()
    ws = FakeWS()
    run(env, lambda: env.j.notes_export_message(ws, "export_preview", {}))
    all_ids = [it["id"] for it in ws.sent[-1]["items"]]
    run(env, lambda: env.j.notes_export_message(ws, "export_build", {"ids": all_ids}))
    export_text = ws.sent[-1]["text"]

    _set_profile("personal")
    run(env, lambda: env.j.notes_export_message(ws, "import_preview", {"text": export_text}))
    apply_ids = [it["id"] for it in ws.sent[-1]["items"]]
    run(env, lambda: env.j.notes_export_message(ws, "import_apply", {"text": export_text, "ids": apply_ids}))

    # Also force an unexpected exception containing note content: only its type may be logged.
    monkeypatch.setattr(notes_export, "preview", lambda: (_ for _ in ()).throw(RuntimeError(SECRET_FACT)))
    _set_profile("work")
    run(env, lambda: env.j.notes_export_message(ws, "export_preview", {}))

    assert ws.sent[-1] == {"type": "error", "message": server.NOTES_EXPORT_FAILED}
    assert "RuntimeError" in caplog.text
    for secret in (SECRET_FACT, SECRET_JOB, SECRET_TOPIC, SECRET_WORD, SECRET_ROADMAP):
        assert secret not in caplog.text
    assert stored == []
    assert env.sent == []


def test_server_wires_notes_export_messages():
    src = (Path(__file__).parent.parent / "server.py").read_text(encoding="utf-8")
    for name in ("export_preview", "export_build", "import_preview", "import_apply"):
        assert f'"{name}"' in src
    assert "notes_export_message" in src
