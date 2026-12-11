[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
if ($env:OS -ne 'Windows_NT') { throw 'Local installation requires Windows.' }
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$Source = Join-Path $ProjectRoot 'dist\SchoolScheduleAI-win-x64'
$Destination = Join-Path $env:LOCALAPPDATA 'Programs\SchoolScheduleAI'
if (!(Test-Path (Join-Path $Source 'SchoolScheduleAI.exe'))) { throw 'Build the Windows package first.' }
if (Get-Process SchoolScheduleAI -ErrorAction SilentlyContinue) { throw 'Close School Schedule AI before updating.' }
New-Item -ItemType Directory -Path $Destination -Force | Out-Null
Copy-Item "$Source\*" -Destination $Destination -Recurse -Force
$StartMenu = [Environment]::GetFolderPath('StartMenu')
$ShortcutPath = Join-Path $StartMenu 'Programs\School Schedule AI.lnk'
$Shell = New-Object -ComObject WScript.Shell
$Shortcut = $Shell.CreateShortcut($ShortcutPath)
$Shortcut.TargetPath = Join-Path $Destination 'SchoolScheduleAI.exe'
$Shortcut.WorkingDirectory = $Destination
$Shortcut.Save()
Write-Host "Installed for current user: $Destination"
Write-Host 'School data remains in %LOCALAPPDATA%\SchoolScheduleAI.'
