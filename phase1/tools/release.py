"""
Turn the notes in changelog.d/ into version headings in CHANGELOG.md (run by CI after each merge to main).

Each note `changelog.d/<type>-<purpose>.md` becomes `## vX.Y.Z (branch `type/purpose`)` above the first version
heading, with the next patch above the highest heading. The note is then deleted. README.md is not a note.

Usage:  python phase1/tools/release.py        (run from anywhere; works on the repository root)
Standard library only.
"""

import re
import sys
from pathlib import Path

NOTES_DIR = "changelog.d"
README = "README.md"
PREFIXES = ("feat", "fix", "docs", "chore", "ci", "refactor", "test", "perf")
HEADING = re.compile(r"^## v(\d+)\.(\d+)\.(\d+)\b", re.M)
FIRST_HEADING = re.compile(r"^## v", re.M)


def _branch(stem: str) -> str:
    head, sep, rest = stem.partition("-")
    if sep and head in PREFIXES and rest:
        return f"{head}/{rest}"
    return stem


def release(root: Path) -> list[str]:
    """Add one version heading per note under `root`; return the new versions, oldest first."""
    root = Path(root)
    notes_dir = root / NOTES_DIR
    if not notes_dir.is_dir():
        return []
    notes = [p for p in sorted(notes_dir.glob("*.md")) if p.name != README]
    if not notes:
        return []

    changelog = root / "CHANGELOG.md"
    text = changelog.read_bytes().decode("utf-8").replace("\r\n", "\n")

    bodies = []
    for path in notes:
        body = path.read_bytes().decode("utf-8").replace("\r\n", "\n").strip("\n")
        if not body.strip():
            raise ValueError(f"{path.name} is empty")
        if any(line.startswith("## ") for line in body.split("\n")):
            raise ValueError(f"{path.name} has a line starting '## '")
        bodies.append((path, body))

    highest = (0, 0, 0)
    for m in HEADING.finditer(text):
        highest = max(highest, (int(m.group(1)), int(m.group(2)), int(m.group(3))))

    versions = []
    for path, body in bodies:
        highest = (highest[0], highest[1], highest[2] + 1)
        version = f"{highest[0]}.{highest[1]}.{highest[2]}"
        block = f"## v{version} (branch `{_branch(path.stem)}`)\n\n{body}\n\n"
        m = FIRST_HEADING.search(text)
        text = text[:m.start()] + block + text[m.start():] if m else text + "\n" + block
        versions.append(version)

    changelog.write_bytes(text.encode("utf-8"))
    for path, _ in bodies:
        path.unlink()
    return versions


def main() -> int:
    root = Path(__file__).resolve().parents[2]
    for version in release(root):
        print(f"released v{version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
