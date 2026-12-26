param([Parameter(Mandatory=$true)][string]$Root)
# Removes tasks of this portable install folder only. Tasks of another ZeroK-WARP copy
# or another program are never touched: a task is removed only when its action points
# to $Root (for old shared names also when it runs watchdog.py of any ZeroK-WARP copy).
$ErrorActionPreference = 'SilentlyContinue'
$rootNorm = [System.IO.Path]::GetFullPath($Root).TrimEnd('\').ToLower()
function Test-PointsToRoot($t) {
    foreach ($a in @($t.Actions)) {
        $txt = ('' + $a.Execute + ' ' + $a.Arguments).ToLower()
        if ($txt.Contains($rootNorm)) { return $true }
    }
    return $false
}
foreach ($name in @('ZeroK-WARP-On', 'ZeroK-WARP-Off', 'ZeroK-WARP-Guard')) {
    $t = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($t -and (Test-PointsToRoot $t)) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
        Write-Host "Removed task $name"
    }
}
foreach ($name in @('ZeroK-Bypass', 'ZeroK-Bypass-Off', 'ZeroK-Bypass-Guard')) {
    $t = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($t) {
        $owned = Test-PointsToRoot $t
        foreach ($a in @($t.Actions)) {
            $txt = ('' + $a.Execute + ' ' + $a.Arguments).ToLower()
            if ($txt.Contains('watchdog.py')) { $owned = $true }
        }
        if ($owned) {
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
            Write-Host "Removed old task $name"
        }
    }
}
exit 0
