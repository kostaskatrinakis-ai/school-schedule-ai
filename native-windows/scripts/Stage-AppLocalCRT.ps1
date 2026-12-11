# Copy Microsoft's x64 C/C++ runtime beside a staged python.exe. No installer is executed.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$PythonDirectory,
    [Parameter(Mandatory=$true)][string]$HostPython,
    [Parameter(Mandatory=$true)][string]$DownloadsDirectory,
    [string]$SourceDirectory,
    [string]$RedistributableArchive
)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'CRT signature verification requires Windows.' }
$PythonDirectory = [IO.Path]::GetFullPath($PythonDirectory)
if (!(Test-Path -LiteralPath (Join-Path $PythonDirectory 'python.exe') -PathType Leaf)) { throw 'A staged python.exe is required.' }
$DownloadsDirectory = [IO.Path]::GetFullPath($DownloadsDirectory)
New-Item -ItemType Directory -Path $DownloadsDirectory -Force | Out-Null
$Extracted = Join-Path $DownloadsDirectory ('crt-' + [Guid]::NewGuid().ToString('N'))
$OfficialUrl = 'https://aka.ms/vc14/vc_redist.x64.exe'

function Assert-MicrosoftSignature([string]$Path) {
    $Signature = Get-AuthenticodeSignature -LiteralPath $Path
    # Microsoft's official bundle uses its corporation/Windows publisher
    # certificates, including Windows Software Compatibility Publisher.
    # Require its exact organization, an exact known CN, and Valid trust.
    if ($Signature.Status -ne 'Valid' -or !$Signature.SignerCertificate -or
        $Signature.SignerCertificate.Subject -notmatch '(^|,\s*)O=Microsoft Corporation(,|$)' -or
        $Signature.SignerCertificate.Subject -notmatch '(^|,\s*)CN=Microsoft (Corporation|Windows|Windows Software Compatibility Publisher)(,|$)') {
        throw "A valid Microsoft Authenticode signature is required: $Path ($($Signature.Status))"
    }
}

function Assert-X64Dll([string]$Path) {
    $Stream = [IO.File]::OpenRead($Path)
    $Reader = New-Object IO.BinaryReader($Stream)
    try {
        if ($Reader.ReadUInt16() -ne 0x5a4d) { throw "Not a PE image: $Path" }
        $Stream.Position = 0x3c
        $Offset = $Reader.ReadUInt32()
        if ($Offset -gt ($Stream.Length - 6)) { throw "Invalid PE offset: $Path" }
        $Stream.Position = $Offset
        if ($Reader.ReadUInt32() -ne 0x00004550 -or $Reader.ReadUInt16() -ne 0x8664) { throw "The CRT DLL must be x64: $Path" }
    } finally { $Reader.Dispose(); $Stream.Dispose() }
}

try {
    $ArchiveHash = $null
    $DownloadedArchive = $false
    if (!$SourceDirectory) {
        if (!$RedistributableArchive) {
            $DownloadedArchive = $true
            $RedistributableArchive = Join-Path $DownloadsDirectory 'vc_redist.x64.exe'
            if (!(Test-Path -LiteralPath $RedistributableArchive)) {
                $Partial = $RedistributableArchive + '.' + [Guid]::NewGuid().ToString('N') + '.download'
                try {
                    Invoke-WebRequest -UseBasicParsing -Uri $OfficialUrl -OutFile $Partial
                    Assert-MicrosoftSignature $Partial
                    Move-Item -LiteralPath $Partial -Destination $RedistributableArchive
                } finally { if (Test-Path -LiteralPath $Partial) { Remove-Item -LiteralPath $Partial -Force } }
            }
        }
        $RedistributableArchive = [IO.Path]::GetFullPath($RedistributableArchive)
        Assert-MicrosoftSignature $RedistributableArchive
        $ArchiveHash = (Get-FileHash -LiteralPath $RedistributableArchive -Algorithm SHA256).Hash.ToLowerInvariant()
        & $HostPython -X utf8 -B (Join-Path $PSScriptRoot 'extract_vcredist.py') --archive $RedistributableArchive --output $Extracted | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'Extracting the official CRT package failed.' }
        $SourceDirectory = $Extracted
    }
    $SourceDirectory = [IO.Path]::GetFullPath($SourceDirectory)
    if ((Get-Item -LiteralPath $SourceDirectory).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'CRT source must be a real directory.' }
    $Required = @('concrt140.dll','msvcp140.dll','msvcp140_1.dll','msvcp140_2.dll',
        'msvcp140_atomic_wait.dll','msvcp140_codecvt_ids.dll','vcruntime140.dll','vcruntime140_1.dll')
    $Allowed = $Required + @('vcamp140.dll','vccorlib140.dll','vcomp140.dll','vcruntime140_threads.dll')
    $Dlls = @(Get-ChildItem -LiteralPath $SourceDirectory -Filter '*.dll' -File)
    foreach ($Name in $Required) {
        if ($Dlls.Name -notcontains $Name) { throw "The official x64 CRT directory is incomplete: missing $Name" }
    }
    $Version = $null
    $Files = @()
    # Verify the entire set before copying any DLL. Never mix the older Python
    # vcruntime DLLs with a separately obtained msvcp DLL.
    foreach ($Dll in $Dlls) {
        if ($Allowed -notcontains $Dll.Name -or ($Dll.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Unexpected CRT input: $($Dll.FullName)" }
        Assert-MicrosoftSignature $Dll.FullName
        Assert-X64Dll $Dll.FullName
        $Info = [Diagnostics.FileVersionInfo]::GetVersionInfo($Dll.FullName)
        $Current = [Version]::new($Info.FileMajorPart, $Info.FileMinorPart, $Info.FileBuildPart, $Info.FilePrivatePart)
        if ($Current.Major -ne 14 -or $Current -lt [Version]'14.44.0.0') { throw "CRT version $Current is too old or incompatible: $($Dll.Name)" }
        if ($Version -and $Current -ne $Version) { throw 'All CRT DLLs must come from one coherent Microsoft release.' }
        $Version = $Current
        $Files += @{ name = $Dll.Name; sha256 = (Get-FileHash -LiteralPath $Dll.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
    }
    foreach ($Dll in $Dlls) { Copy-Item -LiteralPath $Dll.FullName -Destination (Join-Path $PythonDirectory $Dll.Name) -Force }
    foreach ($File in $Files) {
        if ((Get-FileHash -LiteralPath (Join-Path $PythonDirectory $File.name) -Algorithm SHA256).Hash.ToLowerInvariant() -ne $File.sha256) { throw "CRT copy verification failed: $($File.name)" }
    }
    $Manifest = @{ source = $(if ($ArchiveHash) { if ($DownloadedArchive) { $OfficialUrl } else { 'Provided Microsoft-signed redistributable archive' } } else { 'Microsoft-signed local redistributable directory' });
        official_download_url = $OfficialUrl; archive_sha256 = $ArchiveHash;
        version = $Version.ToString(); architecture = 'win-x64'; files = $Files }
    $Manifest | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $PythonDirectory 'app-local-crt.json') -Encoding utf8
    Write-Output $Manifest
} finally {
    if (Test-Path -LiteralPath $Extracted) { Remove-Item -LiteralPath $Extracted -Recurse -Force }
}
