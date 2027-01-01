"""Packaging and setup checks: pinned requirements, dev requirements, sample models.ini, setup.ps1."""
import configparser
import re
from pathlib import Path

PHASE1 = Path(__file__).resolve().parents[1]
REPO = PHASE1.parent

RUNTIME_PINS = {
    "faster-whisper": "1.2.1",
    "kokoro-onnx": "0.7.0",
    "sounddevice": "0.5.6",
    "numpy": "2.5.5",
    "pywebrtc-audio": "0.2.0",
    "fastapi": "0.168.5",
    "uvicorn[standard]": "0.58.0",
    "claude-agent-sdk": "0.2.205",
    "tzdata": "2026.6",
    "ddgs": "9.16.1",
    "num2words": "0.5.14",
    "sherpa-onnx": "2.0.4",
    "sqlite-vec": "0.1.9",          # meaning search (M3); the vector search in kb_store.py
    "openai-codex": "0.180.0",
    "pdfplumber": "0.11.11",      # filing text layer for company news (news_text.py)
    "pypdfium2": "5.16.1",        # renders scanned filing pages for OCR (news_text.py)
    "python-doctr": "1.2.0",      # OCR of scanned filings (news_text.py); brings torch
    "cryptography": "51.0.1",     # AES-GCM for the encrypted memory copies (sync_files.py)
}

# Model names the code asks for by default (settings.py); the sample must provide each as a section or alias.
DEFAULT_MODEL_NAMES = [
    "hf.co/unsloth/gemma-4-E4B-it-GGUF:Q4_K_M",     # DEFAULT_LOCAL_MODEL and research search
    "hf.co/unsloth/Qwen3.5-9B-GGUF:Q4_K_M",         # DEFAULT_RESEARCH_REFINE_MODEL
]


def _requirement_lines(path):
    lines = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            lines.append(line)
    return lines


def test_runtime_requirements_are_exactly_pinned():
    lines = _requirement_lines(PHASE1 / "requirements.txt")
    assert lines, "requirements.txt has no requirement lines"
    for line in lines:
        assert "==" in line, f"not pinned with ==: {line}"
    found = {}
    for line in lines:
        name, version = line.split("==", 1)
        found[name.strip()] = version.strip()
    assert found == RUNTIME_PINS


def test_pytest_is_not_a_runtime_requirement():
    names = [line.split("==")[0].strip().lower() for line in _requirement_lines(PHASE1 / "requirements.txt")]
    assert "pytest" not in names


def test_dev_requirements_include_runtime_and_pytest():
    lines = _requirement_lines(PHASE1 / "requirements-dev.txt")
    assert lines[0] == "-r requirements.txt"
    assert "pytest==9.2.0" in lines


def test_ci_installs_dev_requirements():
    workflow = (REPO / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    assert "phase1/requirements-dev.txt" in workflow


def test_sample_models_ini_parses_and_has_default_presets():
    text = (PHASE1 / "models.sample.ini").read_text(encoding="utf-8")
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.read_string(text)
    names = set(parser.sections())
    aliases = set()
    for section in parser.sections():
        for alias in parser[section].get("alias", "").split(","):
            aliases.add(alias.strip())
    assert "gemma-4-e4b-friday" in names
    for model in DEFAULT_MODEL_NAMES:
        assert model in aliases, f"no preset answers to {model}"


def test_sample_models_ini_has_no_personal_paths():
    text = (PHASE1 / "models.sample.ini").read_text(encoding="utf-8")
    assert "C:/Users/" not in text
    assert "vaibh" not in text.lower()
    for line in text.splitlines():
        if "=" in line and re.match(r"\s*(model|mmproj|model-draft)\s*=", line):
            value = line.split("=", 1)[1].strip()
            assert value.startswith("C:/path/to/models/"), line


def test_setup_ps1_mentions_sample_and_is_ascii():
    raw = (PHASE1 / "setup.ps1").read_bytes()
    assert all(b < 128 for b in raw), "setup.ps1 must be ASCII"
    assert b"models.sample.ini" in raw


def test_readme_points_at_sample_models_ini():
    assert "models.sample.ini" in (REPO / "README.md").read_text(encoding="utf-8")
