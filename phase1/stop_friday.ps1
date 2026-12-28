# Stops Friday. Started at sign-in it has no window to close, and stopping the scheduled task alone leaves
# its Python processes running.
# Run it with:   powershell -NoProfile -File .\stop_friday.ps1
$ErrorActionPreference = 'Stop'

Stop-ScheduledTask -TaskName 'Friday at logon' -ErrorAction SilentlyContinue

# Stopped on purpose: an unlock or wake must not start it again. Starting Friday (run_hud.ps1) clears this.
$data = Join-Path $PSScriptRoot 'data'
New-Item -ItemType Directory -Force -Path $data | Out-Null
Set-Content -LiteralPath (Join-Path $data 'stopped') -Value 'stopped by stop_friday.ps1'

# Only this folder's Friday: the venv's python running server.py, and the interpreter it starts.
$venv = Join-Path $PSScriptRoot '.venv'
$python = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -like 'python*' -and $_.CommandLine -match 'server\.py' })
$launchers = @($python | Where-Object {
    $_.ExecutablePath -and $_.ExecutablePath.StartsWith($venv, [StringComparison]::OrdinalIgnoreCase) })
$ids = @($launchers | ForEach-Object { $_.ProcessId })
$ids += @($python | Where-Object { $ids -contains $_.ParentProcessId } | ForEach-Object { $_.ProcessId })
# A child left behind when its launcher already ended still holds the HUD's port.
$holders = @(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $_.OwningProcess })
$ids += @($python | Where-Object { $holders -contains $_.ProcessId } | ForEach-Object { $_.ProcessId })
$ids = @($ids | Sort-Object -Unique)

if ($ids.Count -eq 0) {
    Write-Host "Friday is not running."
    exit 0
}
foreach ($id in $ids) {
    Stop-Process -Id $id -Force -Confirm:$false -ErrorAction SilentlyContinue
}
Write-Host "Stopped Friday ($($ids.Count) processes)."
exit 0
