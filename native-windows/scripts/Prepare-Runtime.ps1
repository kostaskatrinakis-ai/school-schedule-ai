[CmdletBinding()]
param(
    [string]$RuntimeRoot = (Join-Path $PSScriptRoot '..\runtime'),
    [string]$CrtSourceDirectory,
    [string]$RedistributableArchive
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Prepare the runtime on Windows only, when build preparation is authorized.' }
$RuntimeRoot = [IO.Path]::GetFullPath($RuntimeRoot)
$PythonVersion = '3.12.10'
$ArchiveHash = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'
$PythonDir = Join-Path $RuntimeRoot '.python'
$Staging = Join-Path $RuntimeRoot ('.python-stage-' + [Guid]::NewGuid().ToString('N'))
$Previous = Join-Path $RuntimeRoot ('.python-stage-previous-' + [Guid]::NewGuid().ToString('N'))
$Downloads = Join-Path $RuntimeRoot '.downloads'
$ManifestPath = Join-Path $RuntimeRoot 'runtime-manifest.json'
$ManifestBefore = if (Test-Path -LiteralPath $ManifestPath) { [IO.File]::ReadAllBytes($ManifestPath) } else { $null }
$PreviousMoved = $false
$NewInstalled = $false
$Committed = $false
$RollbackFailed = $false
$Archive = Join-Path $Downloads "python-$PythonVersion-embed-amd64.zip"
if (!(Test-Path (Join-Path $RuntimeRoot 'scripts\windows_bridge.py'))) { throw 'Runtime source is missing.' }
if (!(Get-Command py -ErrorAction SilentlyContinue)) { throw 'Install the official Python 3.12 x64 launcher for package preparation.' }
$HostPython = & py -3.12 -c 'import sys; assert sys.maxsize > 2**32; print(sys.executable)'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.12 x64 is required for preparation.' }
New-Item -ItemType Directory -Path $Downloads -Force | Out-Null
if (!(Test-Path $Archive)) { Invoke-WebRequest -Uri "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip" -OutFile $Archive }
if ((Get-FileHash $Archive -Algorithm SHA256).Hash.ToLowerInvariant() -ne $ArchiveHash) { throw "Python archive checksum mismatch. Remove $Archive and retry." }
if (Test-Path -LiteralPath $Staging) { throw 'Python staging must be a new directory.' }
try {
    Expand-Archive -Path $Archive -DestinationPath $Staging
    $SitePackages = Join-Path $Staging 'Lib\site-packages'
    New-Item -ItemType Directory -Path $SitePackages -Force | Out-Null
    # Both requirement files are hash-locked. Wheels only: no compiler or source package execution.
    # Windows PowerShell 5 treats native stderr as ErrorRecords when logging a pipeline.
    # Preserve pip diagnostics and use its exit code to decide success.
    try {
        $ErrorActionPreference = 'Continue'
        & $HostPython -m pip install --disable-pip-version-check --progress-bar off --only-binary=:all: --platform win_amd64 --python-version 3.12 --implementation cp --abi cp312 --require-hashes --no-compile --target $SitePackages -r (Join-Path $RuntimeRoot 'requirements-release.lock') -r (Join-Path $RuntimeRoot 'requirements-windows.txt')
        $PipExitCode = $LASTEXITCODE
    } finally { $ErrorActionPreference = 'Stop' }
    if ($PipExitCode -ne 0) { throw 'Windows dependency installation failed.' }
    # pip's console launchers embed the build machine's Python path. The app
    # imports the packages directly and never needs those launchers.
    $Launchers = Join-Path $SitePackages 'bin'
    if (Test-Path -LiteralPath $Launchers) {
        if ((Split-Path $Staging -Leaf) -notmatch '^\.python-stage-[0-9a-f]{32}$' -or
            [IO.Path]::GetFullPath($Launchers) -ne (Join-Path $Staging 'Lib\site-packages\bin')) {
            throw 'Unexpected pip launcher staging path.'
        }
        foreach ($PathToCheck in @($Staging, (Join-Path $Staging 'Lib'), $SitePackages, $Launchers)) {
            $Directory = Get-Item -LiteralPath $PathToCheck -Force
            if (!$Directory.PSIsContainer -or ($Directory.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw 'Unsafe pip launcher staging directory.'
            }
        }
        foreach ($Entry in Get-ChildItem -LiteralPath $Launchers -Force) {
            if ($Entry.PSIsContainer -or ($Entry.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw 'Unexpected nested directory or link in pip launchers.'
            }
        }
        Remove-Item -LiteralPath $Launchers -Recurse -Force
    }
    @('python312.zip', '.', 'Lib/site-packages', '..', 'import site') | Set-Content (Join-Path $Staging 'python312._pth') -Encoding ascii
    $Crt = & (Join-Path $PSScriptRoot 'Stage-AppLocalCRT.ps1') -PythonDirectory $Staging -HostPython $HostPython -DownloadsDirectory $Downloads -SourceDirectory $CrtSourceDirectory -RedistributableArchive $RedistributableArchive
    & (Join-Path $PSScriptRoot 'Test-RuntimeImports.ps1') -Python (Join-Path $Staging 'python.exe')
    $Manifest = @{ python = $PythonVersion; architecture = 'win-x64'; archive_sha256 = $ArchiveHash;
        app_local_crt = $Crt; native_imports_verified = $true; prepared_utc = [DateTime]::UtcNow.ToString('O') } | ConvertTo-Json -Depth 6
    # Downloads, signatures, all wheels and native imports have passed. Rename
    # the old interpreter to a recoverable directory until the new manifest commits.
    try {
        if (Test-Path -LiteralPath $PythonDir) {
            Move-Item -LiteralPath $PythonDir -Destination $Previous
            $PreviousMoved = $true
        }
        Move-Item -LiteralPath $Staging -Destination $PythonDir
        $NewInstalled = $true
        $Manifest | Set-Content -LiteralPath $ManifestPath -Encoding utf8
        $Committed = $true
    } catch {
        $CommitError = $_
        try {
            if ($NewInstalled) { Move-Item -LiteralPath $PythonDir -Destination $Staging }
            if ($PreviousMoved) { Move-Item -LiteralPath $Previous -Destination $PythonDir }
            if ($null -ne $ManifestBefore) { [IO.File]::WriteAllBytes($ManifestPath, $ManifestBefore) }
            elseif (Test-Path -LiteralPath $ManifestPath) { Remove-Item -LiteralPath $ManifestPath -Force }
        } catch {
            $RollbackFailed = $true
            throw "Runtime replacement failed: $CommitError. Rollback also failed: $_. Recovery files preserved at $Previous and $Staging."
        }
        throw $CommitError
    }
    Write-Host "Embedded Windows runtime prepared: $PythonDir"
} finally {
    if (!$RollbackFailed -and (Test-Path -LiteralPath $Staging)) { Remove-Item -LiteralPath $Staging -Recurse -Force }
    if ($Committed -and (Test-Path -LiteralPath $Previous)) { Remove-Item -LiteralPath $Previous -Recurse -Force }
}
