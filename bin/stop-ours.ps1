param([Parameter(Mandatory=$true)][string]$Root, [int]$KeepPid = 0)
# Stops only processes that belong to this install folder ($Root):
#   - sing-box.exe / usque.exe located under $Root;
#   - warp-shim.py and watchdog.py started from $Root (not check.py / wait_state.py).
# Other installs in other folders are not touched.
$ErrorActionPreference = 'SilentlyContinue'
$rootNorm = [System.IO.Path]::GetFullPath($Root).TrimEnd('\').ToLower()
$prefix = $rootNorm + '\'
Get-CimInstance Win32_Process -Filter "Name='sing-box.exe' OR Name='usque.exe'" | ForEach-Object {
    $exe = $_.ExecutablePath
    if ($exe -and $exe.ToLower().StartsWith($prefix) -and $_.ProcessId -ne $KeepPid) {
        Stop-Process -Id $_.ProcessId -Force
    }
}
Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | ForEach-Object {
    $cl = $_.CommandLine
    if ($cl -and $_.ProcessId -ne $KeepPid) {
        $c = $cl.ToLower()
        if ($c.Contains($prefix + 'sing-box\warp-shim.py') -or $c.Contains($prefix + 'bin\watchdog.py')) {
            Stop-Process -Id $_.ProcessId -Force
        }
    }
}
exit 0
