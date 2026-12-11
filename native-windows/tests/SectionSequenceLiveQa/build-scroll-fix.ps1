$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$root=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$env:PATH='C:\dotnet;'+$env:PATH
$log=Join-Path $PSScriptRoot 'evidence\scroll-build.log'
Start-Transcript -Path $log -Force
try { & (Join-Path $root 'scripts\Build-Windows.ps1') -SkipRuntimePreparation }
finally { Stop-Transcript }
