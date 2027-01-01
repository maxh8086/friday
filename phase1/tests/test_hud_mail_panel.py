"""
Mail as a side panel in the HUD (v0.2.72), read as text, since there is no browser in the tests.

- The Google and first-look panes sit inside the app grid, not over it, and are not modal.
- The wide layout puts the pane over the left and core areas only; the narrow layout stacks mail above the transcript.
- The panes open through one function, and the keys close the pane before Space can press Talk.
- The row actions appear on hover or focus and call the same googleAct as the old select.
- The time column comes from the server's "at" field through mailWhen.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hud_mail_panel.py -q -p no:cacheprovider
"""

import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
PAGE = ROOT / "hud" / "index.html"
SERVER = ROOT / "server.py"


def page_text():
    return PAGE.read_text(encoding="utf-8")


def css_block(text, start_marker, end_marker):
    start = text.index(start_marker)
    return text[start:text.index(end_marker, start)]


def tag_of(text, element_id):
    """The opening tag that carries id="element_id"."""
    match = re.search(r"<\w+[^>]*\bid=\"" + re.escape(element_id) + r"\"[^>]*>", text)
    assert match, element_id
    return match.group(0)


def test_the_two_panes_sit_inside_the_app_grid_and_are_not_modal():
    text = page_text()
    app = text.index('<div class="app">')
    toast = text.index('<div class="toast" id="toast">')
    for pane in ("google-popup", "first-look-popup"):
        at = text.index(f'id="{pane}"')
        assert app < at < toast, pane
        tag = tag_of(text, pane)
        assert 'class="mailpane"' in tag, pane
        assert "aria-modal" not in tag, pane
        assert 'tabindex="-1"' in tag, pane
        assert 'role="dialog"' in tag and "aria-labelledby" in tag, pane


def test_the_pane_cards_are_mail_cards_not_settings_cards():
    text = page_text()
    assert text.count('class="mail-card google-card"') == 3     # the first look, Google, and My mail rules
    assert re.search(r"\.google-card\b", text)


def test_the_wide_pane_covers_only_the_left_and_core_columns():
    css = page_text()
    rule = css_block(css, ".mailpane {", "}")
    assert "grid-column: 1 / 3" in rule
    assert "grid-row: 3" in rule
    assert "position: relative" in rule and "z-index: 5" in rule
    assert "overflow: hidden" in rule


def test_the_narrow_layout_stacks_mail_above_the_transcript_when_open():
    css = page_text()
    narrow = css_block(css, "@media (max-width: 1100px)", "</style>")
    assert "body.mail-open" in narrow
    assert '"mail" "right"' in narrow
    assert "grid-area: mail" in narrow
    assert "height: 100dvh" in narrow
    assert "overflow: hidden" in narrow
    for hidden in (".hint", ".conv-bar", ".lock-row", ".label"):
        assert hidden in narrow, hidden


def test_the_panes_open_and_close_through_one_sync_function():
    text = page_text()
    assert "function syncMailPane()" in text
    assert "function openMailPane(" in text
    assert "classList.toggle('mail-open'" in text or "classList.add('mail-open')" in text
    sync = text[text.index("function syncMailPane()"):]
    sync = sync[:sync.index("\n}")]
    assert "mail-open" in sync and "scrollTop = $('transcript').scrollHeight" in sync
    body = text[text.index("function renderGoogle(m)"):]
    assert "openMailPane('google-popup')" in body[:body.index("\n}")]
    assert "openMailPane('first-look-popup')" in text


def test_showing_a_tab_other_than_the_command_closes_the_panes():
    text = page_text()
    show = text[text.index("function showTab(name)"):]
    show = show[:show.index("\n}")]
    assert "if (name !== 'command')" in show
    assert "closeGoogle()" in show
    assert "syncMailPane()" in show


def test_the_pane_escape_comes_before_space_and_space_is_left_to_buttons():
    text = page_text()
    key_handler = text.index("document.addEventListener('keydown', e => {")
    escape = text.index("if (paneOpen && e.key === 'Escape')", key_handler)
    closest = text.index("e.target.closest('button, select, [tabindex]:not(.mailpane), .google-explain-mail')")
    space = text.index("if (e.code === 'Space')")
    assert key_handler < escape < space
    assert key_handler < closest < space
    assert "if (!$('google-popup').hidden)" in text[key_handler:space]
    assert "closeGoogle()" in text[key_handler:space]


def test_the_row_actions_are_hover_buttons_that_call_googleact():
    text = page_text()
    assert "@media (hover: none)" in text
    assert "googleAct(action, [row.key])" in text
    assert "Action…" in text and "Remind me" in text
    assert "GOOGLE_ACTION_WORDS" in text


def test_the_action_cluster_is_built_only_when_changes_are_allowed():
    text = page_text()
    block = text[text.index("function googleRow(kind, row, canChange)"):]
    block = block[:block.index("\nfunction drawGoogleRows")]
    assert "if (canChange)" in block
    assert "innerHTML" not in block and "insertAdjacentHTML" not in block


def test_the_time_column_uses_mail_when_on_the_server_at_field():
    text = page_text()
    assert "function mailWhen(at)" in text
    assert "toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' })" in text
    server = SERVER.read_text(encoding="utf-8")
    assert server.count('"at": item["received"]') == 2


def test_the_mail_table_has_a_date_column_and_the_empty_row_still_spans_it():
    text = page_text()
    assert "'Date'" in text
    assert "td.colSpan = head ? head.children.length : 3" in text


def test_the_gmail_look_is_light_and_scoped_to_the_mail_pane():
    text = page_text()
    rule = css_block(text, ".mailpane {", "}")
    assert "color-scheme: light" in text[text.index(".mailpane"):text.index("/* narrow screens")]
    for colour in ("#f6f8fc", "#202124", "#e0e2e6", "#0b57d0", "#c2dbff"):
        assert colour in text, colour
    mail_css = text[text.index("/* ---------- mail panes"):text.index("/* narrow screens")]
    pane_markup = text[text.index('<div id="google-popup"'):text.index('<div class="toast" id="toast">')]
    assert "url(" not in mail_css and "@import" not in mail_css
    assert "http" not in pane_markup and "<img" not in pane_markup
    assert rule


def test_the_mail_pane_follows_the_system_theme():
    text = page_text()
    mail_css = text[text.index("/* ---------- mail panes"):text.index("/* narrow screens")]
    dark = mail_css[mail_css.index("@media (prefers-color-scheme: dark)"):]
    assert "color-scheme: dark" in dark[:dark.index("}\n  }") + 1]
    names = set(re.findall(r"var\((--g-[a-z0-9-]+)\)", mail_css))
    assert names
    for name in names:
        assert mail_css.count(f"{name}:") == 2, name     # one light value, one dark value


def test_first_look_columns_sit_together_and_scroll_sideways_when_narrow():
    for name in ("next.html", "index.html"):
        text = (Path(__file__).parent.parent / "hud" / name).read_text(encoding="utf-8")
        assert ".mailpane #first-look-table { table-layout: auto; }" in text, name
        assert "#first-look-table td { white-space: nowrap;" in text, name
        assert "#first-look-table td:nth-child(-n+3) { width: 1%; }" in text, name
        assert "#first-look-table td:nth-child(4) { width: 30%; }" not in text, name
