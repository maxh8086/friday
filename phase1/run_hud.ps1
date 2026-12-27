# Start the Friday HUD.
# Right-click this file and choose "Run with PowerShell", or run it from a PowerShell window.
Set-Location $PSScriptRoot
Write-Host "Checking packages..."
python -m uv pip install --quiet --python .venv\Scripts\python.exe -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    Write-Host "Package install failed. Screenshot this and send it to Claude."
    Read-Host "Press Enter to close"
    exit 1
}
.venv\Scripts\python.exe server.py
Read-Host "Press Enter to close"
