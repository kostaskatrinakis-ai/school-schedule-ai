$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$root=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$env:PATH='C:\dotnet;'+$env:PATH
Set-Location $root
$real=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI\runtime\school_data.json'
$hash=(Get-FileHash $real).Hash
if($hash -ne 'A708B2B501B8F8503385EAF2871B6B886EB006EA6467CFB5F07C48765D9595D3'){throw 'Real-school data does not match the prior baseline; no test data or installation has been applied.'}
@{path=$real;sha256=$hash}|ConvertTo-Json|Set-Content (Join-Path $PSScriptRoot 'real-data-baseline.json')
& C:\dotnet\dotnet.exe run --project tests\ConstraintsUi\ConstraintsUi.csproj --no-restore -- --display-names
if($LASTEXITCODE -ne 0){throw 'Names-only native Windows UI checks failed.'}
& C:\dotnet\dotnet.exe run --project tests\ConstraintsUi\ConstraintsUi.csproj --no-restore -- --lesson-sequence
if($LASTEXITCODE -ne 0){throw 'Existing lesson sequence Windows UI checks failed.'}
& (Join-Path $root 'scripts\Build-Windows.ps1') -SkipRuntimePreparation
