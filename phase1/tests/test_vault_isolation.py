"""Tests never write to the user's real vault (phase1\\data\\vault). The autouse fixture in conftest.py points memory at
a temporary vault, and this file proves it with a request that used to write to the real to-do list."""

from pathlib import Path

import memory
import router

REAL_DIRECTIVES = Path(__file__).resolve().parent.parent / "data" / "vault" / "directives.md"


def test_memory_points_at_a_temporary_vault(tmp_path):
    assert Path(memory.VAULT).is_relative_to(tmp_path)
    assert Path(memory.DIRECTIVES).is_relative_to(tmp_path)


def test_adding_a_task_leaves_the_real_vault_unchanged():
    before = REAL_DIRECTIVES.read_bytes() if REAL_DIRECTIVES.exists() else None
    assert router.route("add a task buy milk") is not None
    after = REAL_DIRECTIVES.read_bytes() if REAL_DIRECTIVES.exists() else None
    assert after == before
    assert any("buy milk" in d["text"].lower() for d in memory.directives())
