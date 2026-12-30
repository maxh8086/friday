"""winhello: the Windows Hello check and the 5-minute private gate. No test here runs the real verifier:
every call goes through a fake runner or a fake clock."""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))
import winhello  # noqa: E402


class _Done:
    def __init__(self, stdout="", returncode=0):
        self.stdout = stdout
        self.returncode = returncode


def _runner(answer):
    seen = {}

    def run(env, timeout):
        seen["env"] = env
        seen["timeout"] = timeout
        if isinstance(answer, BaseException):
            raise answer
        return answer
    run.seen = seen
    return run


@pytest.fixture
def windows(monkeypatch):
    monkeypatch.setattr(winhello, "is_windows", lambda: True)


@pytest.mark.parametrize("answer, expected", [
    ("Verified", "verified"),
    ("Canceled", "cancelled"),
    ("RetriesExhausted", "cancelled"),
    ("DeviceNotPresent", "unavailable"),
    ("", "unavailable"),
    ("garbage", "unavailable"),
])
def test_verify_maps_the_windows_result(windows, answer, expected):
    assert winhello.verify("Open private items", runner=_runner(answer)) == expected


def test_verify_timeout_and_errors_are_unavailable(windows):
    assert winhello.verify("x", runner=_runner(subprocess.TimeoutExpired("p", 60))) == "unavailable"
    assert winhello.verify("x", runner=_runner(OSError("no powershell"))) == "unavailable"


def test_verify_on_a_non_windows_system_is_unavailable(monkeypatch):
    monkeypatch.setattr(winhello, "is_windows", lambda: False)
    fake = _runner("Verified")
    assert winhello.verify("x", runner=fake) == "unavailable"
    assert "env" not in fake.seen                      # never started anything


def test_message_goes_in_an_environment_variable_never_in_the_script(windows):
    fake = _runner("Verified")
    message = 'Friday "private" $(rm -rf) items'
    winhello.verify(message, runner=fake)
    env = fake.seen["env"]
    assert env[winhello.MESSAGE_ENV] == message
    assert fake.seen["timeout"] == 60
    assert message not in winhello.SCRIPT


def test_script_uses_the_windows_runtime_consent_api():
    assert "UserConsentVerifier" in winhello.SCRIPT
    assert "RequestVerificationAsync" in winhello.SCRIPT
    assert "AsTask" in winhello.SCRIPT


def test_powershell_is_called_by_its_full_path(monkeypatch):
    monkeypatch.setenv("SystemRoot", "C:\\Windows")
    path = winhello.powershell_path()
    assert path.lower().endswith("system32\\windowspowershell\\v1.0\\powershell.exe")


def test_locked_screen_fails_closed_when_the_probe_breaks():
    def broken():
        raise OSError("no session")
    assert winhello.locked_screen(probe=broken) is True


def test_locked_screen_reports_the_probe_answer():
    assert winhello.locked_screen(probe=lambda: False) is False
    assert winhello.locked_screen(probe=lambda: True) is True


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def _gate(clock, answer="verified", locked=False, prompts=None):
    calls = prompts if prompts is not None else []

    def verifier(message):
        calls.append(message)
        return answer
    return winhello.Gate(clock=clock, verifier=verifier, locked_screen=lambda: locked), calls


def test_gate_starts_locked_and_unlock_opens_for_five_minutes():
    clock = _Clock()
    gate, calls = _gate(clock)
    assert gate.unlocked() is False
    assert gate.unlock("Show private items") == "verified"
    assert gate.unlocked() is True
    clock.now += 299
    assert gate.unlocked() is True
    clock.now += 2
    assert gate.unlocked() is False
    assert len(calls) == 1


def test_no_second_prompt_while_unlocked_and_the_window_does_not_slide():
    clock = _Clock()
    gate, calls = _gate(clock)
    gate.unlock("a")
    clock.now += 200
    assert gate.unlock("b") == "verified"       # no prompt
    assert len(calls) == 1
    clock.now += 100                            # 300 s after the first success, not the second
    assert gate.unlocked() is False


def test_cancelled_and_unavailable_leave_it_locked():
    clock = _Clock()
    gate, _ = _gate(clock, answer="cancelled")
    assert gate.unlock("a") == "cancelled"
    assert gate.unlocked() is False
    gate2, _ = _gate(clock, answer="unavailable")
    assert gate2.unlock("a") == "unavailable"
    assert gate2.unlocked() is False


def test_a_locked_windows_session_never_prompts_and_stays_locked():
    clock = _Clock()
    gate, calls = _gate(clock, locked=True)
    assert gate.unlock("a") == "unavailable"
    assert calls == []


def test_explicit_lock_closes_at_once_and_calls_back():
    clock = _Clock()
    gate, _ = _gate(clock)
    seen = []
    gate.on_change = lambda state: seen.append(state)
    gate.unlock("a")
    gate.lock()
    assert gate.unlocked() is False
    assert seen == [True, False]


def test_windows_lock_is_noticed_by_the_watch_and_the_gate_relocks():
    clock = _Clock()
    locked = {"value": False}
    gate = winhello.Gate(clock=clock, verifier=lambda m: "verified", locked_screen=lambda: locked["value"])
    changes = []
    gate.on_change = changes.append
    gate.unlock("a")
    locked["value"] = True                      # the laptop locks inside the 5 minutes
    assert gate.watch_once() is True            # the 2-second poll sees it and locks
    locked["value"] = False                     # unlocking Windows again does not reopen it
    assert gate.unlocked() is False
    assert changes == [True, False]


def test_watch_once_reports_no_change_while_nothing_happens():
    clock = _Clock()
    gate, _ = _gate(clock)
    assert gate.watch_once() is False


def test_unlocked_is_fail_closed_when_the_lock_probe_breaks():
    clock = _Clock()
    gate = winhello.Gate(clock=clock, verifier=lambda m: "verified", locked_screen=lambda: True)
    gate._until = clock.now + 100               # unlocked by an earlier success
    assert gate.unlocked() is False
