param([Parameter(Mandatory=$true)][string]$Root)
# Removes tasks of this portable install. Another install's tasks are never touched:
# old shared names ZeroK-Bypass / ZeroK-Bypass-Off / ZeroK-Bypass-Guard are removed only when their action
# points to $Root.
$ErrorActionPreference = 'SilentlyContinue'
$rootNorm = [System.IO.Path]::GetFullPath($Root).TrimEnd('\').ToLower()
foreach ($name in @('ZeroK-WARP-On', 'ZeroK-WARP-Off', 'ZeroK-WARP-Guard')) {
    $t = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($t) {
        Unregister-ScheduledTask -TaskName $name -Confirm:$false
        Write-Host "Removed task $name"
    }
}
foreach ($name in @('ZeroK-Bypass', 'ZeroK-Bypass-Off', 'ZeroK-Bypass-Guard')) {
    $t = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    if ($t) {
        $owned = $false
        foreach ($a in @($t.Actions)) {
            $txt = ('' + $a.Execute + ' ' + $a.Arguments).ToLower()
            if ($txt.Contains($rootNorm)) { $owned = $true }
        }
        if ($owned) {
            Unregister-ScheduledTask -TaskName $name -Confirm:$false
            Write-Host "Removed old task $name (it pointed to this folder)"
        }
    }
}
exit 0
