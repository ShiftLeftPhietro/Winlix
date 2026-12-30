#Requires -RunAsAdministrator
$ErrorActionPreference = 'Stop'
$terminalServer = 'HKLM:\SYSTEM\CurrentControlSet\Control\Terminal Server'
$rdpTcp = Join-Path $terminalServer 'WinStations\RDP-Tcp'
Set-ItemProperty -Path $terminalServer -Name fDenyTSConnections -Value 0
Set-ItemProperty -Path $rdpTcp -Name UserAuthentication -Value 1
Set-Service -Name TermService -StartupType Automatic
Start-Service -Name TermService
$existing = Get-NetFirewallRule -Name Winlix-RDP-HostOnly -ErrorAction SilentlyContinue
if ($existing) { Remove-NetFirewallRule -Name Winlix-RDP-HostOnly }
New-NetFirewallRule -Name Winlix-RDP-HostOnly -DisplayName Winlix-RDP-HostOnly -Enabled True -Direction Inbound -Action Allow -Protocol TCP -LocalPort 3389 -LocalAddress 10.0.2.15 -RemoteAddress 10.0.2.2 -Profile Public | Out-Null
Get-NetTCPConnection -LocalPort 3389 -State Listen | Select-Object LocalAddress,LocalPort,State
Get-NetFirewallRule -Name Winlix-RDP-HostOnly | Select-Object DisplayName,Enabled,Profile
