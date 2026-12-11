param([switch]$PreserveFixture)
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$root='C:\Mac\Home\Projects\School Programm\native-windows'
$real=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI\runtime\school_data.json'
$baseline='DF95ED40514C807439A7D750DD22C4DAC3B50A54EDBDE847B84022AB0501F79E'
if((Get-FileHash $real).Hash -ne $baseline){throw 'Real data hash changed; investigate before proceeding'}
& (Join-Path $root 'scripts\Install-Local.ps1')
$source=Join-Path $root 'dist\SchoolScheduleAI-win-x64'
$installed=Join-Path $env:LOCALAPPDATA 'Programs\SchoolScheduleAI'
$result=@()
foreach($file in @('SchoolScheduleAI.exe','SchoolScheduleAI.dll','runtime\src\services\external_school_calendar.py')){
 $s=(Get-FileHash (Join-Path $source $file)).Hash;$d=(Get-FileHash (Join-Path $installed $file)).Hash
 if($s -ne $d){throw "Installed mismatch: $file"}
 $result+=@{file=$file;sha256=$d;installed_matches_package=$true}
}
$result | ConvertTo-Json | Set-Content (Join-Path $root 'tests\ExternalSchoolLiveQa\evidence\installed-hashes.json') -Encoding UTF8
$qaRoot=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI-QA-ExternalForm-20261017'
$qa=Join-Path $qaRoot 'runtime'
$data=Get-Content -Raw (Join-Path $qa 'school_data.json') | ConvertFrom-Json
if(@($data.teachers.id|Sort-Object)-join ',' -ne 'QA_T1,QA_T2'){throw 'Isolated fixture guard failed'}
if(-not $PreserveFixture){
foreach($file in @('app_data.sqlite3','app_data.sqlite3-wal','app_data.sqlite3-shm')){ $f=Join-Path $qa $file;if(Test-Path $f){Remove-Item -LiteralPath $f} }
Copy-Item (Join-Path $root 'tests\ExternalSchoolLiveQa\fixture.json') (Join-Path $qa 'school_data.json') -Force
}
$env:SCHOOL_SCHEDULE_DATA_DIR=$qaRoot
$p=Start-Process (Join-Path $installed 'SchoolScheduleAI.exe') -PassThru
Write-Output "Installed verified package. Isolated QA PID=$($p.Id). Real data unchanged."
