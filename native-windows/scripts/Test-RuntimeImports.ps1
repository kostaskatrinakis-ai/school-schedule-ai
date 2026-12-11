# Import the actual native bindings using the exact prepared interpreter.
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Python, [int]$TimeoutSeconds = 60)
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Native Windows runtime checks require Windows.' }
if ($TimeoutSeconds -lt 1 -or $TimeoutSeconds -gt 300) { throw 'Runtime check timeout must be 1-300 seconds.' }
$Python = [IO.Path]::GetFullPath($Python)
$PythonDirectory = Split-Path -Parent $Python
foreach ($Name in @('concrt140.dll','msvcp140.dll','msvcp140_1.dll','msvcp140_2.dll',
    'msvcp140_atomic_wait.dll','msvcp140_codecvt_ids.dll','vcruntime140.dll','vcruntime140_1.dll')) {
    if (!(Test-Path -LiteralPath (Join-Path $PythonDirectory $Name) -PathType Leaf)) {
        throw "The portable interpreter is missing app-local $Name. Run Prepare-Runtime.ps1 before packaging."
    }
}
$Imports = "import sys,sqlite3,ssl,bz2,lzma,numpy,pandas,pyarrow,openpyxl,reportlab,pypdf,pypdfium2,striprtf,olefile,xlrd,pillow_heif; from PIL import Image; from ortools.sat.python import cp_model; assert sys.maxsize > 2**32; cp_model.CpModel(); print(sys.version); print('PASS: x64 native runtime imports and CP-SAT model construction')"
$Start = New-Object Diagnostics.ProcessStartInfo
$Start.FileName = $Python
$Start.Arguments = '-X utf8 -B -I -c "' + $Imports + '"'
$Start.WorkingDirectory = Split-Path -Parent $Python
$Start.UseShellExecute = $false
$Start.CreateNoWindow = $true
$Start.RedirectStandardOutput = $true
$Start.RedirectStandardError = $true
$Process = New-Object Diagnostics.Process
$Process.StartInfo = $Start
try {
    if (!$Process.Start()) { throw 'The prepared Python interpreter did not start.' }
    $Output = $Process.StandardOutput.ReadToEndAsync()
    $Errors = $Process.StandardError.ReadToEndAsync()
    if (!$Process.WaitForExit($TimeoutSeconds * 1000)) {
        $Process.Kill()
        $Process.WaitForExit()
        throw "Prepared Python native imports exceeded $TimeoutSeconds seconds."
    }
    if ($Output.Result) { Write-Host $Output.Result.TrimEnd() }
    if ($Errors.Result) { Write-Host $Errors.Result.TrimEnd() }
    if ($Process.ExitCode -ne 0) { throw "Prepared Python native imports failed: exit $($Process.ExitCode). The prior runtime was not replaced." }
} finally { $Process.Dispose() }
