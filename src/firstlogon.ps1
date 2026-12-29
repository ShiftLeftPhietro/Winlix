$src = Join-Path $PSScriptRoot 'Winlix'
$dst = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Winlix'
if (Test-Path $src) {
    Copy-Item -Path $src -Destination $dst -Recurse -Force
    $msp = Get-Item (Join-Path $dst 'MSP_Installer.exe') -ErrorAction SilentlyContinue
    if (-not $msp) {
        $msp = Get-ChildItem $dst -File -Filter 'MSP_Installer*.exe' | Select-Object -First 1
    }
    if ($msp) { Start-Process -FilePath $msp.FullName }
}
