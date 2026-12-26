param([Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference = 'Stop'
$rootFull = [System.IO.Path]::GetFullPath($Root)
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$pythonw = Join-Path $rootFull 'python\pythonw.exe'
$watchdog = Join-Path $rootFull 'bin\watchdog.py'
$once = New-ScheduledTaskTrigger -Once -At ([datetime]'2099-01-01T00:00:00')
$logon = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
# No execution time limit: the watchdog runs as long as the tunnel is ON (or forever in guard mode).
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable

function Register-ZkTask($name, $mode, $trigger) {
    $action = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + $watchdog + '" ' + $mode)
    Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
}

Register-ZkTask 'ZeroK-Bypass' 'on' $once
Register-ZkTask 'ZeroK-Bypass-Off' 'off' $once
# Autostart guard: at user logon (after reboot). Sleep/wake is detected by the watchdog itself.
Register-ZkTask 'ZeroK-Bypass-Guard' 'guard' $logon

Write-Host "Scheduled tasks installed: ZeroK-Bypass, ZeroK-Bypass-Off, ZeroK-Bypass-Guard"
