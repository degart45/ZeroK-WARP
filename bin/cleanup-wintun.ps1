# Remove stale Wintun adapters left after a forced kill of sing-box.
# Only adapters whose Connection registry Name equals -Name are removed.
# Default name is ZeroK-WARP (the adapter of this portable install); adapters of
# other installations (for example ZeroK-TUN of another copy) are not touched.
param([string]$Name = 'ZeroK-WARP')
$ErrorActionPreference = 'SilentlyContinue'
$netRoot = 'HKLM:\SYSTEM\CurrentControlSet\Control\Network\{4D36E972-E325-11CE-BFC1-08002BE10318}'
$removed = 0
Get-ChildItem $netRoot | ForEach-Object {
    $conn = Join-Path $_.PSPath 'Connection'
    $p = Get-ItemProperty $conn -ErrorAction SilentlyContinue
    if ($p -and $p.Name -eq $Name -and $p.PnPInstanceId) {
        $id = $p.PnPInstanceId
        Write-Host "Removing stale Wintun adapter: $id ($Name)"
        & pnputil.exe /remove-device "$id" | Out-Host
        if ($LASTEXITCODE -eq 0) { $removed++ }
    }
}
Write-Host "Removed: $removed"
exit 0
