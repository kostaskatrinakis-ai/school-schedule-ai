$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
if(Get-Process SchoolScheduleAI -ErrorAction SilentlyContinue){throw 'Close the isolated QA app normally before restoring.'}
$evidence=Join-Path $PSScriptRoot 'evidence'
$baseline=Get-Content -Raw (Join-Path $evidence 'real-data-baseline.json')|ConvertFrom-Json
if((Get-FileHash $baseline.real_path).Hash -ne $baseline.sha256){throw 'Real school data differs from baseline; stop for review.'}
$installed=Join-Path $env:LOCALAPPDATA 'Programs\SchoolScheduleAI'
$qaRoot=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI-QA-Sequence-20261017'
if(Test-Path $qaRoot){
 $data=Get-Content -Raw -Encoding UTF8 (Join-Path $qaRoot 'runtime\school_data.json')|ConvertFrom-Json
 if($data.school_name -ne 'My School' -or (@($data.teachers.id|Sort-Object)-join ',') -ne 'QA_T1,QA_T2,QA_T3'){throw 'Unexpected QA contents; do not remove.'}
 & (Join-Path $installed 'runtime\.python\python.exe') -X utf8 -B (Join-Path $PSScriptRoot 'cleanup_fixture.py')
 if($LASTEXITCODE -ne 0 -or (Test-Path $qaRoot)){throw 'QA cleanup failed.'}
}
Remove-Item Env:SCHOOL_SCHEDULE_DATA_DIR -ErrorAction SilentlyContinue
$shortcut=Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\School Schedule AI.lnk'
if(!(Test-Path $shortcut)){throw 'Expected installed Start Menu shortcut is missing.'}
$shell=New-Object -ComObject WScript.Shell
$target=$shell.CreateShortcut($shortcut).TargetPath
if($target -ne (Join-Path $installed 'SchoolScheduleAI.exe')){throw 'Start Menu shortcut points to a different app.'}
Start-Process $shortcut
@{real_data_unchanged=$true;real_data_sha256=$baseline.sha256;qa_removed=!(Test-Path $qaRoot);shortcut=$shortcut;installed_target=$target}|ConvertTo-Json|Set-Content (Join-Path $evidence 'restored.json') -Encoding UTF8
Get-Content -Raw (Join-Path $evidence 'restored.json')
