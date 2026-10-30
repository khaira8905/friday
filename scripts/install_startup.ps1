# Starts Friday at logon through Task Scheduler (you run this yourself; Friday never does).
#
#   powershell -ExecutionPolicy Bypass -File C:\Users\GURJASHAN\Friday\scripts\install_startup.ps1
#
# - Runs as YOU, only when you are logged on, with normal (not admin) rights.
# - Starts `pythonw -m friday` in the Friday folder 30 seconds after logon (no console window).
# - Does not wake the laptop, keep it awake, or run on battery saver changes.
# Undo with scripts\uninstall_startup.ps1.

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "Can't find $pythonw. Create the venv first (see README)." }

$taskName = 'Friday'
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute $pythonw -Argument '-m friday' -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$trigger.Delay = 'PT30S'
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable
$settings.WakeToRun = $false
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Friday personal desktop agent (starts at logon)' -Force | Out-Null
Write-Host "Done. Friday will start 30 seconds after you log on."
Write-Host "Check it in Task Scheduler (Task Scheduler Library > Friday) or run: Get-ScheduledTask Friday"
