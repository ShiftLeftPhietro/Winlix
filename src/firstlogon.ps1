$src = Join-Path $PSScriptRoot 'Winlix'
$dst = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Winlix'
if (Test-Path $src) {
    Copy-Item -Path $src -Destination $dst -Recurse -Force
    $msp = Get-ChildItem $dst -File -Filter 'MSP_Installer*.exe' | Select-Object -First 1
    if ($msp) { Start-Process -FilePath $msp.FullName }
}
