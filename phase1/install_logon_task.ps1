# Registers the Scheduled Task "Friday at logon" for the current user. At sign-in it waits 20 seconds, then runs
# run_hud.ps1 -AtLogon, which opens the HUD in Chrome and has Friday greet once.
# Run it with Windows PowerShell 5.1:   powershell -NoProfile -File .\install_logon_task.ps1
#   -Remove   unregisters both tasks.
# A second task, "Friday on unlock", runs wake_friday.ps1 when you unlock or wake the computer.
# Friday then runs in the background with no window; stop_friday.ps1 stops it.
# Running it again re-registers the task (-Force). Only after a successful registration are old Startup-folder
# .cmd files that start run_hud.ps1 removed, so Friday does not start twice.
param([switch]$Remove)

$ErrorActionPreference = 'Stop'
$taskName = 'Friday at logon'
$wakeName = 'Friday on unlock'
$wakeScript = Join-Path $PSScriptRoot 'wake_friday.ps1'
$runScript = Join-Path $PSScriptRoot 'run_hud.ps1'
$user = "$env:USERDOMAIN\$env:USERNAME"

if ($Remove) {
    try {
        foreach ($name in $taskName, $wakeName) {
            if ($null -eq (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue)) {
                Write-Host "No task named '$name' is registered."
            } else {
                Unregister-ScheduledTask -TaskName $name -Confirm:$false
                Write-Host "Removed the scheduled task '$name'."
            }
        }
        exit 0
    } catch {
        Write-Host "Could not remove the tasks: $($_.Exception.Message)"
        exit 1
    }
}

if (-not (Test-Path -LiteralPath $runScript)) {
    Write-Host "run_hud.ps1 was not found next to this installer. Nothing was changed."
    exit 1
}

try {
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
    $trigger.Delay = 'PT20S'
    # conhost --headless: no window at all (Windows Terminal ignores -WindowStyle). The task stays in the
    # signed-in session, which the microphone and speaker need. Stop it with stop_friday.ps1.
    $action = New-ScheduledTaskAction -Execute 'conhost.exe' `
        -Argument ('--headless powershell.exe -NoProfile -File "{0}" -AtLogon' -f $runScript) `
        -WorkingDirectory $PSScriptRoot
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -Priority 5
    Register-ScheduledTask -TaskName $taskName -Trigger $trigger -Action $action -Principal $principal `
        -Settings $settings -Description 'Starts Friday (the HUD) at sign-in.' -Force | Out-Null
} catch {
    Write-Host "Could not register the task '$taskName': $($_.Exception.Message)"
    Write-Host "Nothing in the Startup folder was changed."
    exit 1
}
Write-Host "Registered '$taskName' for $user. Friday starts 20 seconds after you sign in."

try {
    # Unlock (state 8), and waking: event 1 from sleep or hibernation, event 507 from Modern Standby.
    $namespace = 'Root/Microsoft/Windows/TaskScheduler'
    $unlock = New-CimInstance -CimClass (Get-CimClass -Namespace $namespace -ClassName MSFT_TaskSessionStateChangeTrigger) `
        -ClientOnly -Property @{ StateChange = [uint32]8; UserId = $user; Delay = 'PT3S'; Enabled = $true }
    $wakeQuery = "<QueryList><Query Id='0' Path='System'>" +
        "<Select Path='System'>*[System[Provider[@Name='Microsoft-Windows-Power-Troubleshooter'] and EventID=1]]</Select>" +
        "<Select Path='System'>*[System[Provider[@Name='Microsoft-Windows-Kernel-Power'] and EventID=507]]</Select>" +
        "</Query></QueryList>"
    $woke = New-CimInstance -CimClass (Get-CimClass -Namespace $namespace -ClassName MSFT_TaskEventTrigger) `
        -ClientOnly -Property @{ Subscription = $wakeQuery; Delay = 'PT5S'; Enabled = $true }
    $wakeAction = New-ScheduledTaskAction -Execute 'conhost.exe' `
        -Argument ('--headless powershell.exe -NoProfile -File "{0}"' -f $wakeScript) `
        -WorkingDirectory $PSScriptRoot
    $wakeSettings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $wakeName -Trigger $unlock, $woke -Action $wakeAction -Principal $principal `
        -Settings $wakeSettings -Description 'Friday greets when you unlock or wake the computer.' -Force | Out-Null
    Write-Host "Registered '$wakeName': Friday greets when you unlock or wake the computer."
} catch {
    Write-Host "The sign-in task is registered, but '$wakeName' was not: $($_.Exception.Message)"
    exit 1
}

$startup = [Environment]::GetFolderPath('Startup')
try {
    $removed = @()
    foreach ($file in Get-ChildItem -LiteralPath $startup -Filter '*.cmd' -File) {
        $text = Get-Content -LiteralPath $file.FullName -Raw
        if ($text -and $text.Contains('run_hud.ps1')) {
            Remove-Item -LiteralPath $file.FullName -Force
            $removed += $file.FullName
        }
    }
    if ($removed.Count -eq 0) {
        Write-Host "No old Startup-folder .cmd file starts run_hud.ps1."
    }
    foreach ($path in $removed) {
        Write-Host "Removed the old Startup-folder file: $path"
    }
} catch {
    Write-Host "The task is registered, but the old Startup-folder file could not be removed: $($_.Exception.Message)"
    Write-Host "Delete that .cmd file by hand, or Friday will start twice at sign-in."
    exit 1
}
exit 0
