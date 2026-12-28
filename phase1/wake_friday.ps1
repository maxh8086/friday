# Run by the scheduled task "Friday on unlock" when the computer is unlocked or woken. A running Friday is
# asked to greet; one that is not running is started, unless stop_friday.ps1 stopped it on purpose.
$ErrorActionPreference = 'Stop'

if (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'data\stopped')) { exit 0 }

if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) {
    try {
        Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8765/wake-greeting' `
            -Headers @{ 'X-Friday' = 'wake' } -TimeoutSec 10 | Out-Null
    } catch {
        exit 1
    }
} else {
    Start-ScheduledTask -TaskName 'Friday at logon'
}
exit 0
