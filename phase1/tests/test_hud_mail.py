"""
Mail pop-up and daily summary in the HUD (hud\\index.html), read as text, since there is no browser in the tests.

- The ids, filter buttons, action bar, confirm line, status line and footer exist.
- The message types the server sends and the ones the HUD sends have their names in the script.
- The Google part of the script writes only text (textContent), never HTML from a message.
- The server does the filtering: the HUD has no client-side filter over the rows.
- The mail panes are not modal (v0.2.72): Esc closes the open pane; Space on a button or control in it is left to that
  control; Space elsewhere and typing in a field never press Talk.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hud_mail.py -q -p no:cacheprovider
"""

import re
from pathlib import Path

PAGE = Path(__file__).parent.parent / "hud" / "index.html"


def test_the_filter_buttons_also_show_on_the_summary_view():
    """The summary view has no table, but the filter buttons are the way back to the mail."""
    page = PAGE.read_text(encoding="utf-8")
    assert "$('google-filters').hidden = !(mail || m.kind === 'summary');" in page
    assert "$('google-filters').hidden = !mail;" not in page


def page_text():
    return PAGE.read_text(encoding="utf-8")


def google_block(text):
    start = text.index("/* ---------- Google")
    return text[start:text.index("/* ---------- wake name", start)]


def test_the_pop_up_has_its_new_controls_and_ids():
    text = page_text()
    for needle in ('id="google-filters"', 'id="google-search"', 'id="google-bar"', 'id="google-ticked-count"',
                   'google-tick-all', 'id="google-when"', 'id="google-confirm"', 'id="google-confirm-text"',
                   'id="google-confirm-yes"', 'id="google-confirm-no"', 'id="google-stop"', 'id="google-undo"',
                   'id="google-next"', 'id="google-summary-btn"', 'id="google-undo-today"', 'id="google-note"',
                   'id="google-readonly"', 'id="google-table"', 'id="google-rows"', 'id="google-head"',
                   'id="google-popup"', 'id="google-close"', 'id="google-popup-title"'):
        assert needle in text, needle


def test_the_status_line_is_a_live_status_region():
    text = page_text()
    assert re.search(r'<\w+[^>]*id="google-status"[^>]*role="status"', text) or \
        re.search(r'<\w+[^>]*role="status"[^>]*id="google-status"', text)


def test_the_filter_buttons_are_today_all_unread_linkedin_and_social():
    text = page_text()
    for name in ("today", "all", "unread", "linkedin", "social"):
        assert f'data-filter="{name}"' in text, name
    assert "Promotions and social" in text


def test_the_search_box_is_a_search_input_with_a_length_limit():
    text = page_text()
    assert re.search(r'<input[^>]*id="google-search"[^>]*type="search"|<input[^>]*type="search"[^>]*id="google-search"', text)
    assert re.search(r'id="google-search"[^>]*maxlength="100"|maxlength="100"[^>]*id="google-search"', text)


def test_the_action_bar_has_ticked_and_all_groups_with_their_buttons():
    block = google_block(page_text())
    assert "Ticked (" in page_text() and "All in this filter:" in page_text()
    for label in ("Trash", "Archive", "Mark read", "Mark unread", "Remind"):
        assert label in page_text(), label
    assert "In 1 hour" in page_text() and "This evening" in page_text() and "Tomorrow 9 am" in page_text()
    assert "Action…" in block and "Remind me" in block


def test_the_confirm_line_has_yes_and_cancel_wording():
    text = page_text()
    assert "Yes, do it" in text and ">Cancel<" in text


def test_the_footer_has_next_summary_undo_today_and_close():
    text = page_text()
    assert "Next 50" in text and "Today's summary" in text and "Undo today" in text and ">Close<" in text


def test_the_summary_view_uses_its_own_column_names():
    block = google_block(page_text())
    assert "When / From" in block and "'What'" in block and "'Kind'" in block


def test_read_only_message_is_shown_and_the_old_wording_is_gone():
    text = page_text()
    assert "Read only. Open Settings and press Connect Google to allow changes." in text
    assert "Friday reads today's calendar and inbox. It changes nothing." not in text
    assert "asked for read only" not in text


def test_the_google_settings_note_describes_the_new_rules():
    text = page_text()
    assert ("Friday reads your calendar and mail, and changes mail only when you press a button, say yes to a "
            "question Friday asks you, or through a mail rule while \"Clean up mail by my rules\" is on. "
            "Delete means Trash. Nothing is sent to Claude or ChatGPT. The local model on this PC may read the sender "
            "and subject of mail the fixed rules cannot sort, and the text of one mail when you ask to have it explained. Nothing from that text is saved. To learn your habits, Friday keeps each mail's sender and "
            "subject (never the text) on this computer, subjects for 90 days. It also keeps an encrypted list of what it "
            "changed, so it can undo, and the reminders you add.") in text


def test_the_daily_summary_checkbox_is_in_settings():
    text = page_text()
    assert re.search(r'<input[^>]*id="set-daily-summary"[^>]*type="checkbox"|<input[^>]*type="checkbox"[^>]*id="set-daily-summary"', text)
    assert "Summary with the first greeting of the day" in text
    assert "voice_save" in text and "daily_summary" in text


def test_the_hud_handles_each_server_message_type():
    block = page_text()          # the onMessage switch sits outside the Google block
    for kind in ("google_view", "google_confirm", "google_progress", "google_result"):
        assert f"'{kind}'" in block, kind


def test_the_hud_sends_each_request_type_by_name():
    block = google_block(page_text())
    for kind in ("google_list", "google_action", "google_confirm_yes", "google_stop", "google_undo",
                 "google_summary"):
        assert f"'{kind}'" in block, kind
    assert "all: true" in block
    assert "next: true" in block


def test_the_hud_sends_the_mail_list_request_for_filters_and_search():
    block = google_block(page_text())
    assert "filter: 'search'" in block or "filter: \"search\"" in block
    assert "'Enter'" in block


def test_the_google_rendering_never_writes_html_from_a_message():
    block = google_block(page_text())
    assert "innerHTML" not in block and "insertAdjacentHTML" not in block and "outerHTML" not in block
    assert "document.createElement" in block and "textContent" in block


def test_the_server_does_the_filtering_so_the_hud_has_no_client_side_filter():
    block = google_block(page_text())
    assert "visibleGoogleRows" not in block and "googleFilter" not in block
    assert "=== 'linkedin'" not in block and "=== 'social'" not in block and "r.linkedin)" not in block


def test_the_pane_keys_come_before_talk_and_space_stays_with_its_control():
    text = page_text()
    guard = text.index("if (!$('google-popup').hidden)")
    assert guard < text.index("if (e.code === 'Space')")
    assert "closeGoogle()" in text[guard:text.index("if (e.code === 'Space')")]


def test_the_table_scrolls_and_wraps_long_words_at_1024_by_768():
    text = page_text()
    assert re.search(r"\.google-scroll\s*\{[^}]*overflow:\s*auto", text)
    assert re.search(r"\.google-table td[^}]*overflow-wrap:\s*anywhere", text)
    assert re.search(r"\.google-table\s*\{[^}]*table-layout:\s*fixed", text)
    assert re.search(r"\.google-card\b|\.google-card\s*\{", text)
    assert re.search(r"\.google-table th\.col-tick|\.col-tick", text)


def test_esc_closes_the_pop_up_only_through_the_google_guard():
    block = google_block(page_text())
    assert "closeGoogle" in block
    assert "Escape" in page_text()


def test_settings_show_the_daily_summary_flag_from_the_server():
    text = page_text()
    assert re.search(r"if \(typeof m\.daily_summary === 'boolean'\) \$\('set-daily-summary'\)\.checked = m\.daily_summary;", text)
