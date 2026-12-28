"""
Layout checks for the HUD page (hud\\index.html), read as text, since there is no browser in the tests.

- Narrow layout (max-width 1100px, e.g. 1024x768): the views have their own grid row and the footer is in
  normal flow (static), so it never covers the Sessions or Usage content.
- Transcript lines wrap and keep their line breaks (pre-wrap), and the body is in its own element.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_hud_layout.py
"""

import re
from pathlib import Path

PAGE = Path(__file__).parent.parent / "hud" / "index.html"


def narrow_block(text):
    start = text.index("@media (max-width: 1100px)")
    return text[start:text.index("</style>", start)]


def test_narrow_layout_gives_the_views_their_own_row_before_the_footer():
    block = narrow_block(PAGE.read_text(encoding="utf-8"))

    assert 'grid-template-areas: "head" "tabs" "view" "core" "left" "right" "foot"' in block


def test_narrow_layout_keeps_the_footer_in_normal_flow():
    block = narrow_block(PAGE.read_text(encoding="utf-8"))

    assert re.search(r"footer\s*\{[^}]*position:\s*static", block), "the footer must not overlay content"


def test_transcript_lines_wrap_and_keep_line_breaks():
    text = PAGE.read_text(encoding="utf-8")

    assert re.search(r"\.transcript \.body\s*\{[^}]*white-space:\s*pre-wrap", text)
    assert 'class="body"' in text


def test_connection_offers_local_and_the_model_selects():
    text = PAGE.read_text(encoding="utf-8")

    assert 'data-choice="local"' in text
    assert 'id="local-model"' in text
    assert 'id="default-model"' in text


def test_each_reply_shows_the_model_that_answered():
    text = PAGE.read_text(encoding="utf-8")

    assert "m.model" in text                      # addLine writes the model next to the name


def transcript_panel(text):
    start = text.index('<section class="col right">')
    return text[start:text.index("<!-- SESSIONS -->", start)]


def test_message_box_sits_at_the_bottom_of_the_transcript_panel():
    text = PAGE.read_text(encoding="utf-8")
    panel = transcript_panel(text)

    assert 'class="panel grow"' in panel
    box = panel.index('id="talk-box"')
    assert panel.index('id="transcript"') < panel.index('id="cmd-cards"') < box
    for control in ('id="talk"', 'id="voice-lock"', 'id="voice-reset"', 'id="ask-input"', 'id="ask"'):
        assert control in panel[box:], f"{control} must be in the message box"
    assert 'id="talk"' not in text[:text.index('<section class="col right">')], "the Voice panel is gone"
    assert "<b>Voice</b>" not in text


def test_reset_voice_lock_button_sends_voice_reset():
    text = PAGE.read_text(encoding="utf-8")

    assert re.search(r'<button[^>]*id="voice-reset"', text)
    assert "send({ type: 'voice_reset' })" in text
    assert "$('voice-reset').disabled = offline" in text      # clickable whenever the socket is up


def test_voice_lock_shows_its_state_in_words():
    text = PAGE.read_text(encoding="utf-8")

    assert "Voice lock: following the caller" in text
    assert "Voice lock: waiting for someone to say Friday" in text
    assert "setVoiceLock(!!m.locked)" in text
    assert "hidden>Locked to caller" not in text


def test_working_state_is_labelled_thinking_but_keeps_its_internal_name():
    text = PAGE.read_text(encoding="utf-8")

    assert 'data-s="working">Thinking<' in text
    assert "working: 'thinking'" in text
    assert ">Working<" not in text
    assert "state === 'working'" in text                    # the internal state string is unchanged


def test_orbit_animation_is_drawn_only_while_working_and_respects_reduced_motion():
    text = PAGE.read_text(encoding="utf-8")

    assert "function drawOrbits(" in text
    assert "drawOrbits(cx, cy, swell);" in text
    assert "rgba(199,125,255" in text                       # #c77dff rings
    assert "rgba(255,159,232" in text                       # #ff9fe8 glow
    assert "prefers-reduced-motion: reduce" in text
    assert "reduceMotion ? 0 : t" in text                   # still orbits, no comet motion


def test_the_message_box_is_a_big_growing_text_area():
    text = PAGE.read_text(encoding="utf-8")

    assert re.search(r'<textarea id="ask-input"[^>]*rows="3"', text)
    assert "'TEXTAREA'" in text, "Space typed in the box must not start listening"
    assert "!e.shiftKey && !e.isComposing" in text, "Enter sends; Shift+Enter and Hindi input composing do not"
