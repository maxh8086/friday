"""
Shared test setup. Every test gets its own preferences file in a temporary folder, so no test
reads or writes the user's real data folder.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import settings    # noqa: E402
import usage_log   # noqa: E402
import wake        # noqa: E402


@pytest.fixture(autouse=True)
def isolated_usage_log(tmp_path, monkeypatch):
    """Usage records go to a temporary folder, never to phase1\\data\\usage."""
    monkeypatch.setattr(usage_log, "DIR", tmp_path / "usage")
    yield


@pytest.fixture(autouse=True)
def isolated_preferences(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "PREFERENCES_FILE", tmp_path / "preferences.json", raising=False)
    yield
