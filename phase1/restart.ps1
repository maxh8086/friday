# Restart Friday after a crash. Dot-source this file, then call Invoke-FridayWithRestart.
# Windows PowerShell 5.1 syntax only. Keep this file ASCII.
#
# A restart happens only when ALL of these hold:
#   - the exit code is not 0;
#   - it is not Ctrl+C (-1073741510 or 3221225786);
#   - <DataDir>\stopped does not exist (the user stopped Friday on purpose);
#   - the port is not busy (another Friday is already running);
#   - fewer than MaxRestarts restarts happened inside the last WindowMinutes.

function Invoke-FridayWithRestart {
    param(
        [Parameter(Mandatory = $true)][scriptblock]$Command,
        [Parameter(Mandatory = $true)][string]$DataDir,
        [int]$MaxRestarts = 5,
        [int]$WindowMinutes = 10,
        [scriptblock]$PortBusy = {
            try {
                return [bool](Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction Stop)
            } catch {
                return $false
            }
        },
        [int]$DelaySeconds = 3
    )

    $restartTimes = New-Object System.Collections.ArrayList
    while ($true) {
        # Server output goes to the host, so the function returns only the exit code.
        & $Command | Out-Host
        $code = $LASTEXITCODE

        if ($code -eq 0) { return $code }
        if ($code -eq -1073741510 -or $code -eq 3221225786) { return $code }
        if (Test-Path -LiteralPath (Join-Path $DataDir 'stopped')) { return $code }
        if (& $PortBusy) { return $code }

        $cutoff = (Get-Date).AddMinutes(-$WindowMinutes)
        $recent = @($restartTimes | Where-Object { $_ -gt $cutoff })
        if ($recent.Count -ge $MaxRestarts) {
            Write-Host "Friday exited with code $code. $MaxRestarts restarts in $WindowMinutes minutes; giving up."
            return $code
        }

        [void]$restartTimes.Add((Get-Date))
        Write-Host "Friday exited with code $code. Restarting ($($recent.Count + 1) of $MaxRestarts)."
        if ($DelaySeconds -gt 0) { Start-Sleep -Seconds $DelaySeconds }
    }
}
