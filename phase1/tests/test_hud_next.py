"""
Checks for the new HUD look at /next (hud\\next.html), read as text, since there is no browser in the tests.

- next.html has every element id that index.html has (ids with a template placeholder are skipped).
- next.html has the drawing's blocks: the glass tile a1, the glass ring and the thinking canvas.
- next.html loads nothing from the web: no Google Fonts, no http(s) src, href or url().
- server.py serves next.html on /next and still serves index.html on /.
- every WebSocket message type that index.html sends or handles also appears in next.html.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hud_next.py
"""

import re
from pathlib import Path

HUD = Path(__file__).parent.parent / "hud"
INDEX = HUD / "index.html"
NEXT = HUD / "next.html"
SERVER = Path(__file__).parent.parent / "server.py"


def ids_in(text):
    return {i for i in re.findall(r'\bid="([^"]+)"', text) if "$" not in i and "{" not in i}


def test_next_keeps_every_element_id_of_index():
    index_ids = ids_in(INDEX.read_text(encoding="utf-8"))
    next_text = NEXT.read_text(encoding="utf-8")
    missing = {i for i in index_ids if f'id="{i}"' not in next_text}
    assert not missing, f"ids missing from next.html: {sorted(missing)}"


def test_next_has_the_drawing_blocks():
    text = NEXT.read_text(encoding="utf-8")

    assert 'class="t a1' in text
    assert 'class="ring' in text
    assert 'id="brain"' in text
    assert 'class="eng' in text


def test_next_loads_nothing_from_the_web():
    text = NEXT.read_text(encoding="utf-8")

    assert "fonts.googleapis" not in text and "fonts.gstatic" not in text
    assert not re.search(r'(src|href)\s*=\s*["\']https?:', text)
    assert not re.search(r'url\(\s*["\']?https?:', text)
    assert "@import" not in text


def test_server_serves_next_on_slash_and_slash_next_and_index_on_classic():
    server = SERVER.read_text(encoding="utf-8")

    assert 'HUD_NEXT = HERE / "hud" / "next.html"' in server
    assert 'HUD_PAGE = HERE / "hud" / "index.html"' in server
    for path, name in (("/", "HUD_NEXT"), ("/next", "HUD_NEXT"), ("/classic", "HUD_PAGE")):
        route = re.search(
            r'@app\.get\("' + re.escape(path) + r'"\)\s*\nasync def \w+\(\):\s*\n\s*return FileResponse\(' + name + r'\)',
            server,
        )
        assert route, f"{path} must return {name}"


def test_index_html_the_classic_page_loads_nothing_from_google_fonts():
    text = INDEX.read_text(encoding="utf-8")
    assert "fonts.googleapis" not in text and "fonts.gstatic" not in text


def test_every_websocket_message_type_is_in_next():
    index = INDEX.read_text(encoding="utf-8")
    next_text = NEXT.read_text(encoding="utf-8")
    types = set(re.findall(r"type:\s*'([a-z_]+)'", index)) | set(re.findall(r"m\.type\s*===\s*'([a-z_]+)'", index))
    assert types, "index.html should send or handle some message types"
    missing = {t for t in types if f"'{t}'" not in next_text}
    assert not missing, f"message types missing from next.html: {sorted(missing)}"


def test_clock_sits_top_right_with_seconds_day_and_full_month():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    legacy = text[text.index('<div id="legacy"'):].split("\n", 1)[0]
    assert 'class="clock"' in text and 'class="clock"' not in legacy
    assert "weekday: 'long'" in text and "month: 'long'" in text


def test_tool_answers_show_icons_as_drawn():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "toolIcon('Web search'" in text and "toolIcon('Instant answer'" in text
    assert "T1 \u00b7 instant" not in text


def test_sessions_and_usage_panels_keep_their_styles_in_both_themes():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<style id="next-panels">'):]
    block = block[:block.index("</style>")]
    assert "#panel-sessions, #panel-usage {" in block
    for rule in (".tiles {", ".sess-node", ".panel {"):
        assert rule in block


def test_lost_drawing_styles_are_restored():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<style id="next-restore">'):]
    block = block[:block.index("</style>")]
    for rule in ("#pills span.on", "#talk", ".cmd-question", "nodeglow", ".em[data-model]", ".tiles .tile"):
        assert rule in block


def test_talk_is_labelled_talk_and_mute_shows_a_crossed_speaker():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "Tap to talk" not in text
    assert "const SPEAKER_CUT_ICON" in text


def test_new_conversation_button_sits_with_the_conversations_table():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    legacy = text[text.index('<div id="legacy"'):].split("\n", 1)[0]
    assert 'class="conv-bar" aria-label="Conversations"' not in text
    assert 'id="conv-pick"' in legacy and 'id="conv-title"' in legacy
    near = text[text.index('id="conv-f-archived"'):][:200]
    assert 'id="conv-new"' in near


def test_mail_opens_as_a_side_panel_beside_the_conversation():
    hud = Path(__file__).parent.parent / "hud"
    text = (hud / "next.html").read_text(encoding="utf-8")
    assert 'id="google-popup" class="mailpane"' in text and 'id="first-look-popup" class="mailpane"' in text
    assert "function openMailPane" in text and "function syncMailPane" in text
    assert "body.mail-open .mailpane" in text and "--mail-left" in text
    for i in ("google-popup", "first-look-popup", "google-rows", "google-close", "settings", "transcript"):
        assert text.count(f'id="{i}"') == 1, i


def test_mute_and_talk_stay_reachable_while_mail_is_open():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<script id="next-mail-js">'):]
    block = block[:block.index("</script>")]
    assert "'mute'" in block and "'talk'" in block and ".vreset" in block


def test_a_click_outside_the_mail_panel_closes_it():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<script id="next-mail-js">'):]
    block = block[:block.index("</script>")]
    assert "'.mailpane, .conv, .vreset, #mute, #talk'" in block and "closeGoogle()" in block


def test_phones_switch_frames_with_a_dock():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert all(f'data-view="{view}"' in text for view in ("chat", "mail", "tasks"))
    assert "#dock{display:none}" in text and "touchend" in text and ".t.vit{display:none}" in text


def test_mid_width_screens_keep_the_side_panels_readable():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "minmax(262px,1fr)" in text and "--orb-k" in text and 'id="next-mid-js"' in text


def test_settings_has_a_theme_tab():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "<h3>Theme</h3>" in text and "'friday-theme'" in text and "[['', 'Default (follow the system)'], ['dark', 'Dark'], ['light', 'Light']]" in text


def test_large_screens_scale_the_page_and_the_chat_never_scrolls_sideways():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert 'id="next-big-js"' in text and "e.style.zoom" in text
    assert ".log{overflow-x:hidden;overflow-wrap:anywhere}" in text


def test_a_laptop_screen_is_not_zoomed_like_a_big_monitor():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "(innerHeight - 1100) / 500" in text and "gridTemplateRows" in text


def test_one_readable_type_scale():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<style id="next-type">'):]
    block = block[:block.index("</style>")]
    assert "font-size:13px" in block and "font-size:12px" in block
    assert not any(f"font-size:{n}px" in block for n in range(1, 12))


def test_selector_split_pill_clock_and_light_glass():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<style id="next-polish">'):]
    block = block[:block.index("</style>")]
    assert "body>.eng select" in block and '.eb[aria-pressed="false"]' in block
    assert "body.lt .clock" in block and "body.lt .unread-glow" in block and "border:1px solid #111" not in block


def test_panels_are_readable_glass_and_recent_call_times_are_not_tiles():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert '<li><span class="at">' in text and '<li><span class="t">' not in text
    block = text[text.index('<style id="next-panels-type">'):]
    block = block[:block.index("</style>")]
    assert "--panel-k" in block and "body.lt dialog.pnl button" in block


def test_the_light_theme_is_softened():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<style id="next-soft">'):]
    block = block[:block.index("</style>")]
    assert "pointer-events:none" in block and "rgba(255,255,255,.95)" not in block


def test_ring_follows_the_orb_and_glows_are_visible_but_not_on_zero():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "ring.style.top=orb.style.top;return" in text
    block = text[text.index('<style id="next-glow">'):]
    block = block[:block.index("</style>")]
    assert "transform-origin:50% 43%" in block and "body.lt .clock" in block
    assert "body .unread-zero,body.lt .unread-zero{box-shadow:none!important" in block


def test_phone_clock_is_short_and_light_mode_uses_shadows():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "weekday: 'short', day: 'numeric', month: 'short'" in text
    block = text[text.index('<style id="next-shadow">'):]
    block = block[:block.index("</style>")]
    assert "0 4px 10px rgba(28,30,80" in block and "text-shadow:none" in block


def test_phone_buttons_are_big_enough_to_tap():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "min-height:44px!important;min-width:44px" in text[text.index('<style id="next-shadow">'):]


def test_small_screens_get_bigger_words_and_big_screens_slimmer_buttons():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<style id="next-sizes">'):]
    block = block[:block.index("</style>")]
    assert "font-size:15.5px" in block and "min-height:26px" in block
    assert "innerWidth * 0.84 / k" in text


def test_the_newest_messages_of_both_sides_stand_out():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<style id="next-recent">'):]
    block = block[:block.index("</style>")]
    for who in ("me", "fri"):
        assert f".msg.{who}:not(:has(~ .msg.{who}))" in block and f"body.lt .log .msg.{who}" in block


def test_top_frame_edge_in_light_mode_and_ring_round_the_clock():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<style id="next-edges">'):]
    block = block[:block.index("</style>")]
    assert "body.lt .grid .t.hero{border:2px solid #fff" in block
    assert "body .clock{border:1px solid" in block and "body.lt .clock{border:2px solid" in block


def _next() -> str:
    return (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")


def test_the_state_is_told_to_a_screen_reader():
    text = _next()
    assert 'id="say-state" class="a11y-only" role="status"' in text
    assert "say('say-state'" in text


def test_new_answers_are_announced_but_not_a_loaded_history():
    text = _next()
    assert 'id="say-chat" class="a11y-only" role="status"' in text
    assert "if (m.who !== 'you' && !loadingChat) say('say-chat'" in text
    assert "loadingChat = true;" in text and "loadingChat = false;" in text


def test_the_main_orb_holds_still_with_reduced_motion():
    text = _next()
    assert "t += still ? 0 : 1 / 60;" in text and "rot += still ? 0 : motion[0];" in text
    assert "(still ? 1 : 0.045)" in text and "state === 'error' && !still" in text


def test_closing_mail_returns_focus_and_the_button_says_what_it_opens():
    text = _next()
    assert "$('mail-expand').focus({ preventScroll: true })" in text
    assert 'aria-label="Open mail"' in text


def test_a_service_being_down_is_said_in_words():
    text = _next()
    start = text.index("function setSvc(")
    body = text[start:text.index("function renderServices", start)]
    assert "a11y-only" in body and "say('say-state'" in body


def test_a_narrow_window_uses_the_short_clock_so_it_clears_the_model_buttons():
    assert "const small = matchMedia('(max-width: 1000px)').matches;" in _next()


def test_the_claude_model_can_be_picked_on_the_main_screen():
    text = _next()
    assert 'id="claude-models" role="group" aria-label="Claude model"' in text
    assert 'data-model="haiku"' in text and 'data-model="sonnet"' in text
    assert "$('claude-models').hidden = engine.engine !== 'claude'" in text


def test_the_reason_for_being_offline_is_on_screen():
    text = _next()
    assert 'id="conn-note"' in text
    assert "if (cls === 'ok' || cls === 'demo') note.hidden = cls === 'ok';" in text


def test_study_this_week_is_on_screen():
    text = _next()
    hidden = text.index('<div id="legacy"')
    for i in ("g-hours", "g-of", "g-target", "g-fill", "g-ticks"):
        assert text.count(f'id="{i}"') == 1 and text.index(f'id="{i}"') < hidden, i
    assert "log 45 minutes of Python" in text


def test_the_keys_are_said_on_screen():
    assert "<kbd>Space</kbd>" in _next() and "<kbd>Esc</kbd>" in _next()


def test_space_presses_the_focused_control_and_dialogs_keep_their_keys():
    text = _next()
    assert "if (document.querySelector('dialog[open]')) return;" in text
    assert "if (e.code === 'Space' && e.target.closest('button, select, a[href], summary, [role=tab], [tabindex]:not(.mailpane), .google-explain-mail')) return;" in text


def test_arrows_move_between_the_mail_and_tasks_tabs():
    text = _next()
    block = text[text.index("querySelectorAll('.tabs [role=tab]')"):][:600]
    assert "ArrowRight" in block and "ArrowLeft" in block and "tabIndex" in block


def test_a_skip_link_leads_to_the_message_box():
    text = _next()
    assert '<a class="skip" href="#ask-input">Skip to the message box</a>' in text


CALENDAR_NOTE = ("Friday also keeps the titles, dates and guests of your calendar events on this computer, to link "
                 "them to people and projects. They are never sent to Claude or ChatGPT.")



def test_the_google_settings_notes_say_calendar_events_stay_on_this_computer():
    for page in (INDEX, NEXT):
        assert CALENDAR_NOTE in page.read_text(encoding="utf-8"), page.name


def test_a_phone_shows_vitals_and_study_with_the_tasks():
    assert 'body[data-view="tasks"] .grid .t.vit{display:flex' in _next()


def test_the_vitals_tile_has_room_for_study_this_week():
    text = _next()
    assert ".d2{grid-area:1/4/7/5!important}" in text and ".d3{grid-area:7/4/13/" in text
    assert "body .vit.t .vr{padding:3px 0}" in text


def test_three_panel_buttons_clear_the_clock_on_a_phone():
    assert "@media (max-width: 420px) { body .nav { gap: 4px; } body .nav button { padding-left: 8px!important; padding-right: 8px!important; } }" in _next()


def test_friday_lines_link_only_the_exchange_and_economic_times_hosts():
    text = NEXT.read_text(encoding="utf-8")
    start = text.index("function linkify(")
    body = text[start:text.index("function addLine(", start)]
    for host in ("nsearchives.nseindia.com", "nsearchives.nseindia.in", "www.nseindia.com", "www.bseindia.com",
                 "economictimes.indiatimes.com"):
        assert f"'{host}'" in text, host
    assert 'target="_blank" rel="noopener noreferrer"' in body
    assert "https:" in body


def test_addline_linkifies_friday_text_after_escaping_and_not_the_owners():
    text = NEXT.read_text(encoding="utf-8")
    assert "m.who === 'you' ? esc(m.text) : linkify(esc(m.text))" in text


def test_clock_is_slim_and_the_mail_panel_starts_below_the_top_bar():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "body .clock .t,body .clock .d{line-height:1!important}" in text
    assert "body .clock .d{font-size:11px!important" in text
    assert "top:58px!important" not in text
    assert "['body>.nav', 'body>.eng', 'body>.clock', 'body>.gear']" in text


def test_light_theme_borders_are_white_with_a_soft_glow():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<style id="next-white">'):]
    block = block[:block.index("</style>")]
    for part in ("body.lt .clock", 'body.lt button[aria-pressed="true"]:not(.unread-zero)', "body.lt .log .msg.me",
                 "body.lt select", "border-color:#fff!important"):
        assert part in block, part
    assert "#3d47b8" not in block
    assert "--bar-low" in text


def test_selected_tabs_and_clock_text_glow_in_the_light_theme():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    block = text[text.index('<style id="next-white">'):]
    block = block[:block.index("</style>")]
    rule = next(line for line in block.splitlines() if "text-shadow:" in line)
    for part in ("body.lt .clock .t", "body.lt .clock .d", 'button[aria-selected="true"]', 'button[aria-pressed="true"]'):
        assert part in rule, part


def test_a_button_text_glows_while_it_is_clicked():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "body button:active:not(:disabled),body.lt button:active:not(:disabled){text-shadow:" in text


def test_the_top_frame_border_curves_around_the_globe():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "function heroArc(" in text
    assert ".hero-arc{position:absolute;overflow:hidden;pointer-events:none" in text
    body = text[text.index("function notch()"):]
    assert "heroArc(cx,cy,z)" in body[:body.index("new ResizeObserver(notch)")]


def test_offline_is_said_once_in_thin_neon_red_on_the_talk_button():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    assert "disconnected: 'Offline' };" in text
    assert '.mode-pill[data-mode="offline"]{display:none!important}' in text
    assert "body #talk.off #talk-word,body.lt #talk.off #talk-word{color:#c8002f!important;font-weight:400!important" in text


def test_the_bridge_line_shows_in_red_only_while_the_server_answers():
    text = (Path(__file__).parent.parent / "hud" / "next.html").read_text(encoding="utf-8")
    body = text[text.index("function setConn(cls, text)"):]
    body = body[:body.index("\n}")]
    assert "fetch('/', { method: 'HEAD', cache: 'no-store' })" in body
    assert "note.hidden = !up" in body
    assert "body .conn-note,body.lt .conn-note{color:var(--dim)!important;font-weight:400!important;text-shadow:none!important}" in text


def test_the_offline_button_has_a_crossed_red_mic():
    text = _next()
    assert '<path class="slash" d="M4 4l16 16"/></svg> <span id="talk-word">' in text
    assert "#talk:not(.off) svg .slash{display:none}" in text
    assert "body #talk.off svg,body.lt #talk.off svg{stroke:#ff1744!important" in text


def test_the_top_frame_hint_uses_the_width_and_is_hidden_offline():
    text = _next()
    assert 'speaking to interrupt.<br>Headphones work best.</span>' in text
    assert "body .hero .hint2{max-width:none!important;align-self:stretch" in text
    assert "body.off .hero .hint2,body.off .hero .heard{visibility:hidden}" in text


def test_services_turn_red_while_offline_on_both_pages():
    for name in ("next.html", "index.html"):
        page = (Path(__file__).parent.parent / "hud" / name).read_text(encoding="utf-8")
        assert "body:has(#talk.off) .services .svc i{background:#ff1744!important" in page, name
        assert "body:has(#talk.off) .services .svc{color:" not in page, name      # the names keep their colour
    assert 'body.lt .services .svc[data-state="down"] i' in _next()


def test_only_effective_tags_and_selected_tabs_glow():
    text = _next()
    assert 'id="next-effective-glow"' in text
    assert text.index('id="next-effective-glow"') > text.index('id="next-white"')
    assert 'body .tabs button:not([aria-selected="true"]),body.lt .tabs button:not([aria-selected="true"]),body .eng button:not([aria-pressed="true"]),body.lt .eng button:not([aria-pressed="true"]),body.lt dialog.pnl .settabs button:not([aria-selected="true"]),body:not(.lt) dialog.pnl .settabs button:not([aria-selected="true"]){box-shadow:none!important' in text
    assert 'body.lt dialog.pnl .settabs button[aria-selected="true"]{color:#14163a!important' in text
    assert 'body.lt .log .msg.me:not(:has(~ .msg.me)){border-color:rgba(70,135,255,.9)!important' in text
    assert 'body.lt .log .msg.fri:not(:has(~ .msg.fri)){border-color:rgba(145,85,240,.9)!important' in text
    assert 'body .tabs button[aria-selected="true"],body.lt .tabs button[aria-selected="true"]{border:1px solid #fff!important' in text
    assert 'body #first-look-table button:not(.tag-active),body.lt #first-look-table button:not(.tag-active)' in text
    assert 'body .mailpane #first-look-table .tag-chip.tag-default,body.lt .mailpane #first-look-table .tag-chip.tag-default,body .mailpane #first-look-table button.tag-active,body.lt .mailpane #first-look-table button.tag-active' in text
    assert "btn.className = 'tag-active';" in text


def test_first_look_dropdown_theme_and_summarize_options():
    for name in ("next.html", "index.html"):
        page = (Path(__file__).parent.parent / "hud" / name).read_text(encoding="utf-8")
        assert "['summarize_trash', 'Summarize & Trash']" in page, name
        assert "['summarize_archive', 'Summarize & Archive']" in page, name
        assert "body:not(.lt) .mailpane select{" in page and "color-scheme:dark" in page, name
        assert "body.lt .mailpane select{" in page and "color-scheme:light" in page, name


def test_checks_paths_wrap_inside_settings_box():
    for name in ("next.html", "index.html"):
        page = (Path(__file__).parent.parent / "hud" / name).read_text(encoding="utf-8")
        assert "grid-template-columns: 8px 74px minmax(0, 1fr);" in page, name
        assert ".checks li > * { min-width: 0; overflow-wrap: anywhere; }" in page, name


def test_browsing_profile_dropdown_defaults_to_default_when_empty():
    text = _next()
    assert 'id="browsing-profile"' in text and 'id="browsing-profile-btn"' in text and 'id="browsing-profile-list"' in text
    assert "Array.isArray(m.profiles) && m.profiles.length ? m.profiles : ['Default']" in text


def test_setgrid_select_and_option_follow_dark_and_light_theme():
    next_text = _next()
    assert ".setgrid option,.setgrid optgroup{color:#111}" not in next_text
    for name in ("next.html", "index.html"):
        page = (Path(__file__).parent.parent / "hud" / name).read_text(encoding="utf-8")
        assert ".setgrid select" in page and ".setgrid option" in page, name
        assert "color-scheme:dark;background:#1a1732" in page and "#f5f5f7" in page and "rgba(190,225,255,.35)" in page, name
        assert "color-scheme:light;background:#eef0fb" in page and "#14163a" in page and "rgba(80,85,150,.32)" in page, name


def test_browsing_profile_multiselect_dropdown_in_both_huds():
    for name in ("next.html", "index.html"):
        page = (Path(__file__).parent.parent / "hud" / name).read_text(encoding="utf-8")
        for needle in (
            'id="browsing-profile"',
            'id="browsing-profile-btn"',
            'id="browsing-profile-list"',
            "cb.type = 'checkbox'",
            "send({ type: 'browsing_save', chrome_profiles: picked })",
            "profiles selected",
            ".profile-dd-btn",
            ".profile-dd-menu",
        ):
            assert needle in page, f"{needle} missing in {name}"


def test_closing_mail_rules_opened_from_settings_returns_to_settings():
    text = _next()
    assert "let mailRulesFromSettings = false;" in text
    assert "mailRulesFromSettings = $('settings').open;" in text
    assert "if (mailRulesFromSettings) { mailRulesFromSettings = false; openSettings(); }" in text
    assert "$('mail-rules-close').onclick = closeMailRules;" in text


def test_first_look_returns_to_settings_and_keeps_held_look_when_refreshing():
    text = _next()
    assert "let firstLookFromSettings = false;" in text
    assert "firstLookFromSettings = $('settings').open;" in text
    assert "if (firstLookFromSettings) { firstLookFromSettings = false; openSettings(); }" in text
    assert "$('first-look-close').onclick = closeFirstLook;" in text
    assert "if (!firstLook) {" in text
    for name in ("next.html", "index.html"):
        page = (Path(__file__).parent.parent / "hud" / name).read_text(encoding="utf-8")
        assert 'id="first-look-again" type="button">Analyse mail actions</button>' in page, name
    assert "renderFirstLook({ state: 'reading' });" in text


def test_mail_open_fits_desktop_viewport_without_pushing_chat_offscreen():
    text = _next()
    assert "body.mail-open { overflow: hidden; height: 100dvh; }" in text
    assert "body.mail-open .t.conv { height: var(--mail-chat-h, calc(100dvh - 185px)); max-height: var(--mail-chat-h, calc(100dvh - 185px)); }" in text
    assert "'--mail-chat-h'" in text
    assert "let firstLookRequested = false;" in text
    assert "if (firstLookRequested || firstLookOpen())" in text
    assert "Math.max(115, Math.ceil(under.getBoundingClientRect().height))" in text
    assert "Math.floor(vh - wrapTop - 6)" in text
    assert "Math.floor(vh - convTop - vresetH - 40" in text
    assert "underRect.bottom > vhNow - 8" in text
    assert "min-height:120px}body.mail-open .grid" in text
