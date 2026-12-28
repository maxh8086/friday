"""Restart-after-crash wrapper (phase1/restart.ps1) and its use in run_hud.ps1.

The PowerShell function is driven through Windows PowerShell 5.1 with a fake
server command that counts its runs in a temp file. Skipped when
powershell.exe is not on PATH (non-Windows machines).
"""
import os
import re
import shutil
import subprocess

import pytest

PHASE1 = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
RESTART_PS1 = os.path.join(PHASE1, "restart.ps1")
RUN_HUD_PS1 = os.path.join(PHASE1, "run_hud.ps1")
POWERSHELL = shutil.which("powershell.exe")

pytestmark = pytest.mark.skipif(POWERSHELL is None, reason="powershell.exe not found")

CTRL_C = -1073741510
CTRL_C_ALT = 3221225786


def _ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def _run_case(tmp_path, codes, *, stopped=False, busy=False, max_restarts=5):
    """Run Invoke-FridayWithRestart with a fake command whose exit codes are `codes`.

    Returns (returned_code, number_of_runs, full_output).
    """
    data_dir = tmp_path / "data"
    data_dir.mkdir(exist_ok=True)
    if stopped:
        (data_dir / "stopped").write_text("", encoding="utf-8")
    counter = tmp_path / "count.txt"
    driver = tmp_path / "driver.ps1"
    codes_ps = ",".join(str(c) for c in codes)
    driver.write_text(
        "\n".join([
            f". {_ps_quote(RESTART_PS1)}",
            f"$counter = {_ps_quote(counter)}",
            f"$codes = @({codes_ps})",
            f"$busy = ${'true' if busy else 'false'}",
            "$r = Invoke-FridayWithRestart `",
            "  -Command {",
            "    $n = 0",
            "    if (Test-Path -LiteralPath $counter) { $n = [int](Get-Content -LiteralPath $counter) }",
            "    Set-Content -LiteralPath $counter -Value ($n + 1) -Encoding ascii",
            "    $global:LASTEXITCODE = $codes[[Math]::Min($n, $codes.Count - 1)]",
            "  } `",
            f"  -DataDir {_ps_quote(data_dir)} `",
            f"  -MaxRestarts {max_restarts} `",
            "  -PortBusy { $busy } `",
            "  -DelaySeconds 0",
            "Write-Output \"CODE=$r\"",
            "Write-Output \"RUNS=$(Get-Content -LiteralPath $counter)\"",
            "",
        ]),
        encoding="utf-8",
    )
    proc = subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(driver)],
        capture_output=True, text=True, timeout=120,
    )
    out = proc.stdout + proc.stderr
    code_m = re.search(r"CODE=(-?\d+)", out)
    runs_m = re.search(r"RUNS=(\d+)", out)
    assert code_m and runs_m, f"driver produced no result:\n{out}"
    return int(code_m.group(1)), int(runs_m.group(1)), out


def test_restart_ps1_exists():
    assert os.path.isfile(RESTART_PS1)


def test_exit_zero_runs_once(tmp_path):
    code, runs, _ = _run_case(tmp_path, [0])
    assert code == 0
    assert runs == 1


def test_failing_command_runs_one_plus_max_restarts(tmp_path):
    code, runs, out = _run_case(tmp_path, [1], max_restarts=5)
    assert code == 1
    assert runs == 1 + 5
    assert "giving up" in out.lower()


def test_success_after_two_failures_stops(tmp_path):
    code, runs, _ = _run_case(tmp_path, [1, 1, 0])
    assert code == 0
    assert runs == 3


def test_stopped_file_means_no_restart(tmp_path):
    code, runs, _ = _run_case(tmp_path, [1], stopped=True)
    assert code == 1
    assert runs == 1


def test_busy_port_means_no_restart(tmp_path):
    code, runs, _ = _run_case(tmp_path, [1], busy=True)
    assert code == 1
    assert runs == 1


@pytest.mark.parametrize("ctrl_c", [CTRL_C, CTRL_C_ALT])
def test_ctrl_c_means_no_restart(tmp_path, ctrl_c):
    code, runs, _ = _run_case(tmp_path, [ctrl_c])
    assert code == ctrl_c
    assert runs == 1


def test_run_hud_dot_sources_restart_and_uses_it_in_both_paths():
    with open(RUN_HUD_PS1, encoding="utf-8") as f:
        text = f.read()
    assert re.search(r"^\s*\.\s+.*restart\.ps1", text, re.MULTILINE), "restart.ps1 not dot-sourced"
    # Once in the -AtLogon branch and once in the normal branch.
    assert len(re.findall(r"Invoke-FridayWithRestart\b", text)) >= 2
    at_logon = text.index("if ($AtLogon)")
    else_idx = text.index("} else {", at_logon)
    assert "Invoke-FridayWithRestart" in text[at_logon:else_idx], "-AtLogon path does not use the wrapper"
    assert "Invoke-FridayWithRestart" in text[else_idx:], "normal path does not use the wrapper"
    # Existing behaviour kept.
    assert "data\\stopped" in text
    assert "Read-Host" in text
