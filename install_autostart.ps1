# Registers the agent-radar orchestrator as a Windows Task Scheduler entry.
# Sibling to autodev. Heartbeat offset by 15 min so the two systems don't
# fire on identical minute boundaries.
#
#   powershell -ExecutionPolicy Bypass -File install_autostart.ps1
#
# Remove later:  schtasks /Delete /TN "agent-radar" /F

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RunBat    = Join-Path $ScriptDir "run.bat"

if (-not (Test-Path $RunBat)) {
    Write-Error "run.bat not found at $RunBat"
    exit 1
}

$Action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c start /min `"`" `"$RunBat`""

# Logon trigger + 30-min heartbeat. Start time offset 15 min from autodev's
# (which starts at HH:00 / HH:30) so the ticks alternate rather than collide.
$LogonTrigger    = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$PeriodicTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).Date.AddHours(8).AddMinutes(15) `
                       -RepetitionInterval (New-TimeSpan -Minutes 30) `
                       -RepetitionDuration (New-TimeSpan -Days 9999)

$Principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -MultipleInstances IgnoreNew `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 5) `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0) `
    -WakeToRun

Register-ScheduledTask `
    -TaskName "agent-radar" `
    -Action $Action `
    -Trigger $LogonTrigger, $PeriodicTrigger `
    -Principal $Principal `
    -Settings $Settings `
    -Description "agent-radar autonomous AI-agents portfolio agent (sibling to autodev)" `
    -Force | Out-Null

Write-Host "Task 'agent-radar' registered with hardened settings."
Write-Host "  - Triggers:        AtLogOn + every 30 minutes (offset 15 min from autodev)"
Write-Host "  - Multi-instance:  IgnoreNew"
Write-Host "  - On crash:        auto-restart up to 999 times, 5-min interval"
Write-Host "  - StartWhenAvail:  yes (catches up missed runs)"
Write-Host "  - WakeToRun:       yes"
Write-Host ""
Write-Host "Start now:  schtasks /Run /TN agent-radar"
Write-Host "Stop now:   schtasks /End /TN agent-radar"
Write-Host "Status:     python orchestrator.py health"
