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
