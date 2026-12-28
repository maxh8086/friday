# Start the Friday HUD.
# Right-click this file and choose "Run with PowerShell", or run it from a PowerShell window.
# -AtLogon is used by the sign-in task (install_logon_task.ps1): no prompts, a failed package check only warns,
# the server opens the HUD in Chrome and greets once.
param([switch]$AtLogon)

Set-Location $PSScriptRoot
. (Join-Path $PSScriptRoot 'restart.ps1')
Remove-Item -LiteralPath (Join-Path $PSScriptRoot 'data\stopped') -ErrorAction SilentlyContinue
Write-Host "Checking packages..."
python -m uv pip install --quiet --python .venv\Scripts\python.exe -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "Package install failed. Screenshot this and send it to Claude."
    if (-not $AtLogon) {
        Read-Host "Press Enter to close"
        exit 1
    }
    Write-Host "Starting anyway."
}
$dataDir = Join-Path $PSScriptRoot 'data'
if ($AtLogon) {
    Invoke-FridayWithRestart -DataDir $dataDir -Command { .venv\Scripts\python.exe server.py --logon }
} else {
    Invoke-FridayWithRestart -DataDir $dataDir -Command { .venv\Scripts\python.exe server.py }
    Read-Host "Press Enter to close"
}
