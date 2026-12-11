$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$env:PATH='C:\dotnet;'+$env:PATH
$root='C:\Mac\Home\Projects\School Programm\native-windows'
$installed=Join-Path $env:LOCALAPPDATA 'Programs\SchoolScheduleAI\runtime'
& C:\dotnet\dotnet.exe (Join-Path $root 'tests\ExternalSchoolFormIntegration\bin\Debug\net10.0-windows\ExternalSchoolFormIntegration.dll') $installed 2>&1 | Tee-Object -FilePath (Join-Path $root 'tests\ExternalSchoolFormIntegration\results-final-20261017.txt')
if($LASTEXITCODE -ne 0){throw 'Final integration failed'}
& (Join-Path $root 'scripts\Build-Windows.ps1') -SkipRuntimePreparation 2>&1 | Tee-Object -FilePath (Join-Path $root 'tests\ExternalSchoolLiveQa\evidence\final-build.log')
if($LASTEXITCODE -ne 0){throw 'Build failed'}
