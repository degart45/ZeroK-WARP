# Remove stale Wintun adapters (e.g. ZeroK-TUN left after a forced kill of sing-box).
# Only adapters whose Connection registry Name is ZeroK-TUN are removed.
$ErrorActionPreference = 'SilentlyContinue'
$netRoot = 'HKLM:\SYSTEM\CurrentControlSet\Control\Network\{4D36E972-E325-11CE-BFC1-08002BE10318}'
$removed = 0
Get-ChildItem $netRoot | ForEach-Object {
    $conn = Join-Path $_.PSPath 'Connection'
    $p = Get-ItemProperty $conn -ErrorAction SilentlyContinue
    if ($p -and $p.Name -eq 'ZeroK-TUN' -and $p.PnPInstanceId) {
        $id = $p.PnPInstanceId
        Write-Host "Removing stale Wintun adapter: $id"
        & pnputil.exe /remove-device "$id" | Out-Host
        if ($LASTEXITCODE -eq 0) { $removed++ }
    }
}
Write-Host "Removed: $removed"
exit 0
