# Native Windows regressions for CRT staging; all destinations are disposable.
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$SourceDirectory, [Parameter(Mandatory=$true)][string]$Python)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Run these checks on Windows.' }
$Stage = Join-Path (Split-Path -Parent $PSScriptRoot) 'scripts\Stage-AppLocalCRT.ps1'
$Scratch = Join-Path ([IO.Path]::GetTempPath()) ('SchoolScheduleAI-CRT-tests-' + [Guid]::NewGuid().ToString('N'))
$Target = Join-Path $Scratch 'python'
New-Item -ItemType Directory -Path $Target -Force | Out-Null
Copy-Item -LiteralPath $Python -Destination (Join-Path $Target 'python.exe')
$Old = Join-Path $Target 'vcruntime140.dll'
[IO.File]::WriteAllText($Old, 'previous-runtime-sentinel')
$Before = (Get-FileHash -LiteralPath $Old).Hash
$Passed = 0
function Assert-Check([bool]$Condition, [string]$Message) {
    if (!$Condition) { throw "FAIL: $Message" }
    $script:Passed++
    Write-Host "PASS: $Message"
}
function Assert-RejectedBeforeCopy([string]$InputDirectory, [string]$Description) {
    $Rejected = $false
    try {
        $null = & $Stage -SourceDirectory $InputDirectory -PythonDirectory $Target -HostPython $Python -DownloadsDirectory (Join-Path $Scratch 'downloads')
    } catch { $Rejected = $true }
    Assert-Check $Rejected "$Description rejected"
    Assert-Check ((Get-FileHash -LiteralPath $Old).Hash -eq $Before) "$Description preserves existing DLL"
    Assert-Check (!(Test-Path -LiteralPath (Join-Path $Target 'msvcp140.dll'))) "$Description copies no partial CRT"
}
try {
    $Incomplete = Join-Path $Scratch 'incomplete'
    New-Item -ItemType Directory -Path $Incomplete | Out-Null
    Copy-Item -LiteralPath (Join-Path $SourceDirectory 'vcruntime140.dll') -Destination $Incomplete
    Assert-RejectedBeforeCopy $Incomplete 'Incomplete official CRT'

    $Tampered = Join-Path $Scratch 'tampered'
    New-Item -ItemType Directory -Path $Tampered | Out-Null
    Get-ChildItem -LiteralPath $SourceDirectory -Filter '*.dll' -File | Copy-Item -Destination $Tampered
    [IO.File]::WriteAllText((Join-Path $Tampered 'msvcp140.dll'), 'not a signed Microsoft DLL')
    Assert-RejectedBeforeCopy $Tampered 'Tampered DLL'

    $Unexpected = Join-Path $Scratch 'unexpected'
    New-Item -ItemType Directory -Path $Unexpected | Out-Null
    Get-ChildItem -LiteralPath $SourceDirectory -Filter '*.dll' -File | Copy-Item -Destination $Unexpected
    Copy-Item -LiteralPath (Join-Path $SourceDirectory 'msvcp140.dll') -Destination (Join-Path $Unexpected 'unrelated.dll')
    Assert-RejectedBeforeCopy $Unexpected 'Unrelated signed DLL'

    $Manifest = & $Stage -SourceDirectory $SourceDirectory -PythonDirectory $Target -HostPython $Python -DownloadsDirectory (Join-Path $Scratch 'downloads')
    Assert-Check ([Version]$Manifest.version -ge [Version]'14.44.0.0') 'Accepted official CRT meets native-library minimum'
    Assert-Check ($Manifest.files.Count -ge 8) 'Complete CRT set recorded'
    foreach ($File in $Manifest.files) {
        Assert-Check ((Get-FileHash -LiteralPath (Join-Path $Target $File.name)).Hash.ToLowerInvariant() -eq $File.sha256) "Copied DLL matches verified source: $($File.name)"
    }
    Assert-Check (Test-Path -LiteralPath (Join-Path $Target 'app-local-crt.json')) 'App-local provenance is retained'
    Write-Host "$Passed CRT staging checks passed. No existing application/runtime was changed."
} finally {
    if (Test-Path -LiteralPath $Scratch) { Remove-Item -LiteralPath $Scratch -Recurse -Force }
}
