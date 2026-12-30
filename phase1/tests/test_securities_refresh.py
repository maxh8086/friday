"""The daily securities refresh in server.py: only on a personal computer with a portfolio, in a worker thread, and
errors logged by type only. Nothing here sleeps or reaches the network."""

import asyncio
import logging
from datetime import datetime

import pytest

import instruments
import portfolio_store
import server
import settings

NOW = datetime.now().replace(microsecond=0)


@pytest.fixture
def refreshes(monkeypatch):
    calls = []

    def fake(now=None, force=False):
        calls.append(now)
        return ["OSError"]

    monkeypatch.setattr(instruments, "refresh", fake)
    return calls


def test_pass_does_nothing_on_a_work_computer(monkeypatch, refreshes):
    monkeypatch.setattr(settings, "is_personal", lambda: False)
    portfolio_store.FILE.parent.mkdir(parents=True, exist_ok=True)
    portfolio_store.FILE.write_bytes(b"x")
    assert server.securities_pass(NOW) == [] and refreshes == []


def test_pass_does_nothing_without_a_portfolio(monkeypatch, refreshes):
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    assert not portfolio_store.FILE.exists()
    assert server.securities_pass(NOW) == [] and refreshes == []


def test_pass_refreshes_on_a_personal_computer_with_a_portfolio(monkeypatch, refreshes):
    monkeypatch.setattr(settings, "is_personal", lambda: True)
    portfolio_store.FILE.parent.mkdir(parents=True, exist_ok=True)
    portfolio_store.FILE.write_bytes(b"x")
    assert server.securities_pass(NOW) == ["OSError"] and refreshes == [NOW]


def test_round_logs_failures_by_type_only(monkeypatch, caplog):
    def broken(now=None):
        raise RuntimeError("Bharat Electronics Limited")

    monkeypatch.setattr(server, "securities_pass", broken)
    with caplog.at_level(logging.WARNING, logger="friday"):
        asyncio.run(server.securities_round())
    assert "RuntimeError" in caplog.text
    assert "Bharat" not in caplog.text


def test_round_logs_a_failed_list_by_its_type(monkeypatch, caplog):
    monkeypatch.setattr(server, "securities_pass", lambda now=None: ["OSError"])
    with caplog.at_level(logging.WARNING, logger="friday"):
        asyncio.run(server.securities_round())
    assert "OSError" in caplog.text
