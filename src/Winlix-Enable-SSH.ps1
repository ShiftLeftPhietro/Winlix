#requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'
$feature = Get-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0'
if ($feature.State -ne 'Installed') {
    Add-WindowsCapability -Online -Name 'OpenSSH.Server~~~~0.0.1.0' | Out-Host
}
Set-Service -Name sshd -StartupType Automatic
Start-Service sshd
if (-not (Get-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -ErrorAction SilentlyContinue)) {
    New-NetFirewallRule -Name 'OpenSSH-Server-In-TCP' -DisplayName 'OpenSSH Server (sshd)' `
        -Enabled True -Direction Inbound -Protocol TCP -Action Allow -LocalPort 22 | Out-Host
}
Write-Host "OpenSSH Server ativo. Use seu usuario e senha do Windows para conectar."
