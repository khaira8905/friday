# Removes Friday's logon task (made by install_startup.ps1). Friday's files are left untouched.
#
#   powershell -ExecutionPolicy Bypass -File C:\Users\GURJASHAN\Friday\scripts\uninstall_startup.ps1

$task = Get-ScheduledTask -TaskName 'Friday' -ErrorAction SilentlyContinue
if ($task) {
    Unregister-ScheduledTask -TaskName 'Friday' -Confirm:$false
    Write-Host "Removed the Friday logon task."
} else {
    Write-Host "There is no Friday logon task."
}
