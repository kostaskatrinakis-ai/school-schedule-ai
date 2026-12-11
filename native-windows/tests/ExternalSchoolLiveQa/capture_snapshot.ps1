param([string]$Stage,[string]$Previous='')
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$qa=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI-QA-ExternalForm-20261017\runtime\school_data.json'
$root='C:\Mac\Home\Projects\School Programm\native-windows\tests\ExternalSchoolLiveQa'
$installed=Join-Path $env:LOCALAPPDATA 'Programs\SchoolScheduleAI\runtime'
$py=Join-Path $installed '.python\python.exe'
$data=Get-Content -Raw $qa | ConvertFrom-Json
if(@($data.teachers.id | Sort-Object) -join ',' -ne 'QA_T1,QA_T2'){throw 'QA fixture guard failed'}
$dest=Join-Path $root "evidence\$Stage.json"
Copy-Item $qa $dest
$checkStage=$Stage
if($Stage -match '^repeat'){$checkStage='repeat'}
$argsList=@('-X','utf8','-B',(Join-Path $root 'verify_snapshot.py'),$dest,$checkStage,'--expected-name','Σχολείο ελέγχου Windows')
if($Previous){$argsList+=@('--previous',(Join-Path $root "evidence\$Previous.json"))}
& $py @argsList | Tee-Object -FilePath (Join-Path $root "evidence\$Stage-storage.txt")
if($LASTEXITCODE -ne 0){throw 'Storage validator failed'}
& $py -X utf8 -B (Join-Path $root 'verify_calendar.py') $dest $checkStage --runtime $installed | Tee-Object -FilePath (Join-Path $root "evidence\$Stage-calendar.txt")
if($LASTEXITCODE -ne 0){throw 'Calendar validator failed'}
