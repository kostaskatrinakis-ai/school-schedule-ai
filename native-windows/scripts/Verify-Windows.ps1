# Windows package smoke checks in an isolated temporary data directory. Does not modify live school data.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Windows verification requires Windows.' }
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$RuntimeRoot = Join-Path $ProjectRoot 'dist\SchoolScheduleAI-win-x64\runtime'
$Python = Join-Path $RuntimeRoot '.python\python.exe'
if (!(Test-Path $Python)) { throw 'Build the Windows package first.' }
& (Join-Path $PSScriptRoot 'Test-RuntimeImports.ps1') -Python $Python
$Scratch = Join-Path ([IO.Path]::GetTempPath()) ('SchoolScheduleAI-QA-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $Scratch | Out-Null
try {
    foreach ($name in @('src','scripts','agent_skills','agent.md','requirements-release.lock')) {
        Copy-Item (Join-Path $RuntimeRoot $name) -Destination $Scratch -Recurse
    }
    Push-Location $Scratch
    try {
        '{}' | & $Python -X utf8 -B (Join-Path $Scratch 'scripts\windows_bridge.py') initialize
        if ($LASTEXITCODE -ne 0) { throw 'Clean initialization failed.' }
        '{}' | & $Python -X utf8 -B (Join-Path $Scratch 'scripts\timetable_agent_control.py') schema
        if ($LASTEXITCODE -ne 0) { throw 'Schema bridge failed.' }
        '{}' | & $Python -X utf8 -B (Join-Path $Scratch 'scripts\timetable_agent_control.py') status
        if ($LASTEXITCODE -ne 0) { throw 'State bridge failed.' }
    } finally { Pop-Location }
} finally { Remove-Item $Scratch -Recurse -Force }
Write-Host 'Runtime checks passed. See docs/06-qa/qa-results.md for UI, solver and external-service verification scope.'
