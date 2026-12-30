"""
Release notes and version (tools/release.py, turnlog.VERSION): CI turns each note in changelog.d/ into a
version heading in CHANGELOG.md after a merge. Unit tests use a temporary folder; the last tests check the
repository itself.
Run with:   .venv\\Scripts\\python.exe -m pytest tests\\test_release.py
"""

import re
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
PHASE1 = HERE.parent
REPO = PHASE1.parent
sys.path.insert(0, str(PHASE1))
sys.path.insert(0, str(PHASE1 / "tools"))

import release  # noqa: E402
import turnlog  # noqa: E402

HEADING = re.compile(r"^## v(\d+\.\d+\.\d+) \(branch `([^`]+)`\)$", re.M)


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def make_repo(tmp_path: Path, changelog: str = "# Changelog\n\n## v0.2.5 (branch `old/one`)\n\n- Old.\n") -> Path:
    write(tmp_path / "CHANGELOG.md", changelog)
    return tmp_path


def note(root: Path, name: str, text: str) -> Path:
    return write(root / "changelog.d" / name, text)


def test_successive_patches_go_above_the_highest_heading_even_when_not_first(tmp_path):
    root = make_repo(
        tmp_path,
        "# Changelog\n\n## v0.2.5 (branch `old/one`)\n\n- Old.\n\n## v0.3.0 (branch `old/two`)\n\n- Older.\n",
    )
    note(root, "fix-a.md", "- First change.\n")
    note(root, "fix-b.md", "- Second change.\n")
    note(root, "feat-c.md", "- Third change.\n")

    assert release.release(root) == ["0.3.1", "0.3.2", "0.3.3"]

    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    versions = [m.group(1) for m in HEADING.finditer(text)]
    # New notes go above the first heading of the file (here 0.2.5), so the new ones come first, newest on top.
    assert versions == ["0.3.3", "0.3.2", "0.3.1", "0.2.5", "0.3.0"]
    assert "- First change." in text and "- Older." in text


def test_heading_and_branch_name_format_including_unknown_prefix(tmp_path):
    root = make_repo(tmp_path)
    note(root, "fix-screen-sizing.md", "- Fixed.\n")
    note(root, "foo-bar.md", "- Other.\n")

    release.release(root)

    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    # Notes are taken in name order: "fix-..." before "foo-...".
    assert "## v0.2.6 (branch `fix/screen-sizing`)" in text
    assert "## v0.2.7 (branch `foo-bar`)" in text         # unknown prefix: file name used as it is
    assert text.index("## v0.2.7") < text.index("## v0.2.6") < text.index("## v0.2.5")


def test_note_text_is_placed_under_its_heading_with_blank_lines(tmp_path):
    root = make_repo(tmp_path)
    note(root, "ci-release-on-merge.md", "- Versions are assigned by CI.\n- No change to behaviour.\n")

    release.release(root)

    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    expected = (
        "# Changelog\n\n"
        "## v0.2.6 (branch `ci/release-on-merge`)\n\n"
        "- Versions are assigned by CI.\n- No change to behaviour.\n\n"
        "## v0.2.5 (branch `old/one`)\n\n- Old.\n"
    )
    assert text == expected


def test_notes_are_deleted_after_release(tmp_path):
    root = make_repo(tmp_path)
    a = note(root, "fix-a.md", "- A.\n")
    b = note(root, "fix-b.md", "- B.\n")

    release.release(root)

    assert not a.exists() and not b.exists()


def test_readme_is_ignored_and_kept(tmp_path):
    root = make_repo(tmp_path)
    readme = note(root, "README.md", "- This is documentation, not a note.\n")
    note(root, "fix-a.md", "- A.\n")

    assert release.release(root) == ["0.2.6"]

    assert readme.exists()
    assert readme.read_bytes() == b"- This is documentation, not a note.\n"
    assert "documentation, not a note" not in (root / "CHANGELOG.md").read_text(encoding="utf-8")


def test_no_notes_returns_empty_and_changelog_bytes_unchanged(tmp_path):
    root = make_repo(tmp_path)
    before = (root / "CHANGELOG.md").read_bytes()
    assert release.release(root) == []
    assert (root / "CHANGELOG.md").read_bytes() == before

    note(root, "README.md", "- Only a readme.\n")
    assert release.release(root) == []
    assert (root / "CHANGELOG.md").read_bytes() == before


@pytest.mark.parametrize("bad", ["", "   \n\n", "## v9.9.9 (branch `x`)\n- Sneaky heading.\n"])
def test_bad_note_raises_and_nothing_is_written(tmp_path, bad):
    root = make_repo(tmp_path)
    before = (root / "CHANGELOG.md").read_bytes()
    good = note(root, "fix-a.md", "- Good.\n")    # sorts first; must not be written either
    broken = note(root, "fix-b.md", bad)

    with pytest.raises(ValueError):
        release.release(root)

    assert (root / "CHANGELOG.md").read_bytes() == before
    assert good.exists() and broken.exists()


def test_line_endings_are_lf(tmp_path):
    root = make_repo(tmp_path, "# Changelog\r\n\r\n## v0.2.5 (branch `old/one`)\r\n\r\n- Old.\r\n")
    note(root, "fix-a.md", "- Windows line.\r\n")

    release.release(root)

    raw = (root / "CHANGELOG.md").read_bytes()
    assert b"\r" not in raw
    assert b"- Windows line.\n" in raw


def test_turnlog_version_is_the_first_heading_of_the_changelog(tmp_path):
    write(tmp_path / "CHANGELOG.md", "# Changelog\n\n## v1.4.2 (branch `fix/a`)\n\n- A.\n\n## v1.4.1 (branch `b`)\n")
    assert turnlog.version_from_changelog(tmp_path / "CHANGELOG.md") == "1.4.2"


def test_reading_the_version_gives_zero_for_missing_file_or_no_heading(tmp_path):
    assert turnlog.version_from_changelog(tmp_path / "missing.md") == "0.0.0"
    write(tmp_path / "CHANGELOG.md", "# Changelog\n\nNo version headings here.\n")
    assert turnlog.version_from_changelog(tmp_path / "CHANGELOG.md") == "0.0.0"


def test_turnlog_version_matches_repository_changelog():
    text = (REPO / "CHANGELOG.md").read_text(encoding="utf-8")
    first = re.search(r"^## v(\d+\.\d+\.\d+)", text, re.M).group(1)
    assert turnlog.VERSION == first


def test_every_repository_note_is_valid():
    notes = [p for p in sorted((REPO / "changelog.d").glob("*.md")) if p.name != "README.md"]
    for path in notes:
        text = path.read_text(encoding="utf-8")
        assert text.strip(), f"{path.name} is empty"
        assert not any(line.startswith("## ") for line in text.splitlines()), f"{path.name} has a '## ' line"
