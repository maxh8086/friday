"""
The context handed to a model says where the open tasks come from (v0.2.23). Without it, the local model
invented a source ("set from your earlier conversations") for the two example tasks written on first start.

Run them with:   .venv\\Scripts\\python.exe -m pytest tests\\test_task_source.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import memory  # noqa: E402


@pytest.fixture
def vault(tmp_path):
    before = memory.VAULT
    memory.use_vault(tmp_path / "vault")
    memory.setup()
    yield
    memory.use_vault(before)


def test_context_names_the_task_file_and_marks_the_examples(vault):
    text = memory.context()

    assert "directives" not in text.lower() and "vault" not in text.lower()   # the model is never given the file
    assert "to-do list" in text
    assert "not from past conversations" in text
    assert "examples written on first start: Push Friday to GitHub; 45 min Python: lists and dictionaries" in text
    assert "]" not in text                      # brain.PREFIX cuts the context at the first "]"


def test_an_old_example_name_is_still_marked_and_your_own_task_is_not(vault):
    memory.DIRECTIVES.write_text("# Directives\n\n- [ ] Push Jarvis to GitHub\n- [ ] Call the bank\n", encoding="utf-8")

    text = memory.context()

    assert "examples written on first start: Push Jarvis to GitHub." in text
    assert "Open tasks: Push Jarvis to GitHub; Call the bank." in text


def test_no_open_tasks_means_no_task_text(vault):
    memory.DIRECTIVES.write_text("# Directives\n\n", encoding="utf-8")

    text = memory.context()

    assert "Open tasks" not in text and "directives.md" not in text
