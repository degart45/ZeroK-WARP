param([Parameter(Mandatory=$true)][string]$Root)
$ErrorActionPreference = 'Stop'
$rootFull = [System.IO.Path]::GetFullPath($Root)
$rootNorm = $rootFull.TrimEnd('\').ToLower()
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

# Old shared task names (v2.0 and earlier) are removed only if they point to THIS folder.
# Tasks of another installation (for example another ZeroK-WARP copy) are kept as they are.
foreach ($old in @('ZeroK-Bypass', 'ZeroK-Bypass-Off', 'ZeroK-Bypass-Guard')) {
    $t = Get-ScheduledTask -TaskName $old -ErrorAction SilentlyContinue
    if ($t) {
        $owned = $false
        foreach ($a in @($t.Actions)) {
            $txt = ('' + $a.Execute + ' ' + $a.Arguments).ToLower()
            if ($txt.Contains($rootNorm)) { $owned = $true }
        }
        if ($owned) {
            Unregister-ScheduledTask -TaskName $old -Confirm:$false
            Write-Host "Removed old task $old (it pointed to this folder)"
        } else {
            Write-Host "Kept task $old (it belongs to another install)"
        }
    }
}

Register-ZkTask 'ZeroK-WARP-On' 'on' $once
Register-ZkTask 'ZeroK-WARP-Off' 'off' $once
# Autostart guard: at user logon (after reboot). Sleep/wake is detected by the watchdog itself.
Register-ZkTask 'ZeroK-WARP-Guard' 'guard' $logon

Write-Host "Scheduled tasks installed: ZeroK-WARP-On, ZeroK-WARP-Off, ZeroK-WARP-Guard"
