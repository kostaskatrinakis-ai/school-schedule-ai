[CmdletBinding()]
param([switch]$SkipRuntimePreparation)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Run this script on Windows when build is authorized.' }
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Project = Join-Path $ProjectRoot 'src\SchoolScheduleAI\SchoolScheduleAI.csproj'
$Output = Join-Path $ProjectRoot 'dist\SchoolScheduleAI-win-x64'
$WorkRoot = Join-Path $ProjectRoot '.build-release'
$Staging = Join-Path $WorkRoot ('.publish-' + [Guid]::NewGuid().ToString('N'))
$Python = Join-Path $ProjectRoot 'runtime\.python\python.exe'
$Publisher = Join-Path $PSScriptRoot 'publish_windows.py'
$CurrentExecutable = Join-Path $Output 'SchoolScheduleAI.exe'
$RunningCurrent = @(Get-Process -Name 'SchoolScheduleAI' -ErrorAction SilentlyContinue | Where-Object {
    try { $_.Path -eq $CurrentExecutable } catch { $false }
})
if ($RunningCurrent.Count -gt 0) { throw 'Close the current app in dist before building its replacement.' }

if (!$SkipRuntimePreparation) { & (Join-Path $PSScriptRoot 'Prepare-Runtime.ps1') }
if (!(Test-Path -LiteralPath $Python -PathType Leaf)) { throw 'Windows Python runtime is missing.' }
$SdkVersion = & dotnet --version
if ($LASTEXITCODE -ne 0 -or $SdkVersion -notmatch '^(\d+)\.' -or [int]$Matches[1] -lt 10) {
    throw 'Install and select .NET SDK 10 or later.'
}
New-Item -ItemType Directory -Path $WorkRoot -Force | Out-Null
try {
    & dotnet restore $Project --runtime win-x64
    if ($LASTEXITCODE -ne 0) { throw 'NuGet restore failed.' }
    & dotnet publish $Project -c Release -r win-x64 --self-contained true --no-restore -p:PublishSingleFile=false -p:PublishTrimmed=false -o $Staging
    if ($LASTEXITCODE -ne 0) { throw 'Windows publish failed; the current app was not changed.' }
    $PackagedPython = Join-Path $Staging 'runtime\.python'
    New-Item -ItemType Directory -Path $PackagedPython -Force | Out-Null
    & robocopy (Join-Path $ProjectRoot 'runtime\.python') $PackagedPython /E /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -gt 7) { throw "Python runtime copy failed: robocopy exit $LASTEXITCODE" }
    # Also protect builds using -SkipRuntimePreparation: a copied runtime must
    # load its native DLLs before it can replace the current downloadable build.
    & (Join-Path $PSScriptRoot 'Test-RuntimeImports.ps1') -Python (Join-Path $PackagedPython 'python.exe')
    # Archive and validate both builds before replacing current. Staging and
    # rollback stay outside dist; only two dated ZIPs remain in releases.
    & $Python -X utf8 -B $Publisher --root $ProjectRoot --source $Staging
    if ($LASTEXITCODE -ne 0) { throw 'Publishing failed. Inspect the publisher error; the previous app is restored unless rollback itself failed.' }
    Write-Host "Current app: $Output\SchoolScheduleAI.exe"
    Write-Host "Two dated build archives: $(Join-Path $ProjectRoot 'releases')"
    Write-Host 'Run Verify-Windows.ps1 and the manual QA plan before distribution.'
} finally {
    if (Test-Path -LiteralPath $Staging) {
        & $Python -X utf8 -B $Publisher --root $ProjectRoot --clean-staging $Staging
        if ($LASTEXITCODE -ne 0) { throw "Could not clean publish staging: $Staging" }
    }
}
