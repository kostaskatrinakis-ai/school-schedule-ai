$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
Start-Transcript -Path (Join-Path $PSScriptRoot 'evidence\scroll-install.log') -Force
try { & (Join-Path $PSScriptRoot 'install-and-open.ps1') }
finally { Stop-Transcript }
