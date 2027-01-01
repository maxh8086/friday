"""
Settings blocks "Export my notes" and "Import my notes" on both HUD pages (hud\\next.html and hud\\index.html).

- Both pages have the required element IDs, buttons, file chooser, and notes.
- Export is shown only on a work computer; import is shown only on a personal computer.
- Both pages send the 4 export/import messages and handle all replies including error.
- Note content is rendered with textContent only (never innerHTML / insertAdjacentHTML),
  and never stored in localStorage/sessionStorage or logged to console/transcript.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hud_notes_export.py -q -p no:cacheprovider
"""

from pathlib import Path

HUD = Path(__file__).parent.parent / "hud"
PAGES = {"next": HUD / "next.html", "classic": HUD / "index.html"}

IDS = [
    "notes-export-block",
    "notes-export-status",
    "notes-export-list",
    "notes-export-show",
    "notes-export-save",
    "notes-import-block",
    "notes-import-file",
    "notes-import-status",
    "notes-import-note",
    "notes-import-list",
    "notes-import-apply",
]
SEND_MESSAGES = ["export_preview", "export_build", "import_preview", "import_apply"]
RECV_MESSAGES = ["export_items", "export_file", "import_items", "import_done", "error"]

EXPORT_NOTE = "Check your company allows this before you take the file away."
IMPORT_DELETE_NOTE = "Delete the file on both PCs."


def read(name):
    return PAGES[name].read_text(encoding="utf-8")


def notes_script(text):
    start = text.index("/* ---------- notes export and import ---------- */")
    end = text.index("/* ---------- end of notes export and import ---------- */", start)
    return text[start:end]


def test_both_pages_have_notes_export_and_import_ids():
    for name in PAGES:
        text = read(name)
        for element in IDS:
            assert f'id="{element}"' in text, f"{name} page lacks #{element}"


def test_both_pages_have_headings_buttons_and_required_notes():
    for name in PAGES:
        text = read(name)
        assert "Export my notes" in text, name
        assert "Import my notes" in text, name
        assert EXPORT_NOTE in text, name
        assert IMPORT_DELETE_NOTE in text, name
        assert 'type="file"' in text and ".json" in text, name
        assert ">Show</button>" in text, name
        assert ">Save file</button>" in text, name
        assert ">Import</button>" in text, name


def test_both_pages_send_and_handle_all_export_import_messages():
    for name in PAGES:
        text = read(name)
        for message in SEND_MESSAGES + RECV_MESSAGES:
            assert f"'{message}'" in text, f"{name} lacks message {message!r}"


def test_export_is_work_only_and_import_is_personal_only():
    next_text = read("next")
    classic_text = read("classic")

    assert "notesExportVisible(profileKind === 'work')" in next_text
    assert "notesImportVisible(profileKind === 'personal')" in next_text
    assert "notesExportVisible(false);" in next_text
    assert "notesImportVisible(false);" in next_text

    assert "$('notes-export-block').style.display = profileKind === 'work' ? '' : 'none'" in classic_text
    assert "$('notes-import-block').style.display = profileKind === 'personal' ? '' : 'none'" in classic_text
    assert 'id="notes-export-block" style="display:none"' in classic_text
    assert 'id="notes-import-block" style="display:none"' in classic_text


def test_notes_script_uses_textcontent_only_and_never_logs_or_stores():
    for name in PAGES:
        script = notes_script(read(name))
        assert "innerHTML" not in script and "insertAdjacentHTML" not in script, name
        assert "textContent" in script, name
        assert "localStorage" not in script, name
        assert "sessionStorage" not in script, name
        assert "console." not in script, name
        assert "addLine" not in script, name
        assert "Blob" in script and "createObjectURL" in script, name
