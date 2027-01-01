"""
Settings block "Memory on another PC" on both HUD pages (hud\\next.html and hud\\index.html), read as text.

- The block has the ids the script needs, two password inputs with autocomplete="new-password" (passphrase and repeat),
  and the four buttons: Turn on sync, Make this PC primary, Set a new passphrase, Turn off.
- It sends the five sync messages, asks for sync_status when Settings opens, and handles the "sync" reply.
- It is shown only once the kind of computer is chosen. Server text is written with textContent only.
- The passphrase never goes to localStorage, the console or the transcript.
- The note under it says what is copied, where, and that the passphrase is needed.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hud_sync.py
"""

import re
from pathlib import Path

HUD = Path(__file__).parent.parent / "hud"
PAGES = {"next": HUD / "next.html", "classic": HUD / "index.html"}

IDS = ["sync-block", "sync-state", "sync-last", "sync-error", "sync-name", "sync-passphrase", "sync-repeat",
       "sync-on", "sync-primary", "sync-new-passphrase", "sync-off"]
MESSAGES = ["sync_status", "sync_on", "sync_primary", "sync_passphrase", "sync_off"]
NOTE = ("Friday saves an encrypted copy of its memory and a few settings in your OneDrive (your work OneDrive on a "
        "work computer). Without the passphrase it cannot be opened. On another PC, wait for the Friday sync folder "
        "to appear before turning sync on.")


def read(name):
    return PAGES[name].read_text(encoding="utf-8")


def sync_block(text):
    start = text.index('id="sync-block"')
    start = text.rindex("<", 0, start)
    end = text.index("</div>", text.index('id="sync-off"', start))
    return text[start:end + len("</div>")]


def sync_script(text):
    start = text.index("memory on another PC (sync)")
    end = text.index("/* ----------", start + 10)
    return text[start:end]


def test_both_pages_have_the_sync_block_ids():
    for name in PAGES:
        text = read(name)
        for element in IDS:
            assert f'id="{element}"' in text, f"{name} page lacks #{element}"


def test_two_password_inputs_with_new_password_autocomplete():
    for name in PAGES:
        block = sync_block(read(name))
        inputs = re.findall(r"<input[^>]*>", block)
        passwords = [tag for tag in inputs if 'type="password"' in tag]
        assert len(passwords) == 2, f"{name}: passphrase and repeat"
        assert all('autocomplete="new-password"' in tag for tag in passwords), name


def test_the_four_buttons_have_their_labels():
    for name in PAGES:
        block = sync_block(read(name))
        for label in ("Turn on sync", "Make this PC primary", "Set a new passphrase", "Turn off"):
            assert label in block, f"{name} lacks the button {label!r}"


def test_the_note_is_shown_under_the_block():
    for name in PAGES:
        assert NOTE in sync_block(read(name)), name


def test_both_pages_send_the_five_messages_and_handle_the_reply():
    for name in PAGES:
        text = read(name)
        for message in MESSAGES:
            assert f"'{message}'" in text, f"{name} never sends {message}"
        assert "'sync'" in text, f"{name} does not handle the sync reply"


def test_settings_asks_for_sync_status_when_it_opens():
    for name in PAGES:
        text = read(name)
        opener = re.search(r"function openSettings\(\)[^\n]*", text).group(0)
        assert "'sync_status'" in opener, name


def test_the_passphrase_inputs_are_cleared_after_sending():
    for name in PAGES:
        script = sync_script(read(name))
        assert "$('sync-passphrase').value = ''" in script, name
        assert "$('sync-repeat').value = ''" in script, name


def test_the_script_never_stores_logs_or_prints_a_passphrase():
    for name in PAGES:
        script = sync_script(read(name))
        assert "localStorage" not in script, name
        assert "sessionStorage" not in script, name
        assert "console." not in script, name
        assert "addLine" not in script, name


def test_server_text_is_written_with_textcontent_only():
    for name in PAGES:
        script = sync_script(read(name))
        assert "innerHTML" not in script and "insertAdjacentHTML" not in script, name
        assert "textContent" in script, name


def test_set_a_new_passphrase_asks_first_and_says_what_follows():
    for name in PAGES:
        script = sync_script(read(name))
        confirm = re.search(r"confirm\((['\"`])(.*?)\1\)", script, re.S)
        assert confirm, f"{name}: the new passphrase needs a confirm()"
        words = confirm.group(2)
        assert "other PCs" in words and "new one" in words, name
        assert "empty" in words, name


def test_the_block_is_shown_only_once_the_kind_is_chosen():
    next_text, classic_text = read("next"), read("classic")
    assert "syncVisible(profileKind !== '')" in next_text           # applyProfile shows or hides the block
    assert "syncVisible(false);" in next_text                       # and it starts hidden
    assert "$('sync-block').style.display = profileKind !== '' ? '' : 'none'" in classic_text
    assert 'id="sync-block" style="display:none"' in classic_text


def test_the_name_row_is_shown_only_when_sync_is_off():
    for name in PAGES:
        script = sync_script(read(name))
        assert "syncShow('sync-name-row', !on)" in script, name       # a locked PC needs only the passphrase
        assert "name = $('sync-name').value.trim()" in script, name
