$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
if(Get-Process SchoolScheduleAI -ErrorAction SilentlyContinue){throw 'Close isolated app normally before cleanup'}
$root='C:\Mac\Home\Projects\School Programm\native-windows\tests\ExternalSchoolLiveQa'
$real=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI\runtime\school_data.json'
$baseline='DF95ED40514C807439A7D750DD22C4DAC3B50A54EDBDE847B84022AB0501F79E'
if((Get-FileHash $real).Hash -ne $baseline){throw 'Real school data changed; investigate'}
$qa=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI-QA-ExternalForm-20261017'
$fixture=Get-Content -Raw -Encoding UTF8 (Join-Path $qa 'runtime\school_data.json') | ConvertFrom-Json
if((@($fixture.teachers.id|Sort-Object)-join ',') -ne 'QA_T1,QA_T2'){throw 'Cleanup fixture guard failed'}
$py=Join-Path $env:LOCALAPPDATA 'Programs\SchoolScheduleAI\runtime\.python\python.exe'
$removed=& $py -X utf8 -B (Join-Path $root 'cleanup_test_roots.py')
if($LASTEXITCODE -ne 0){throw 'Exact QA roots cleanup failed'}
$removed=$removed | ConvertFrom-Json
Remove-Item Env:SCHOOL_SCHEDULE_DATA_DIR -ErrorAction SilentlyContinue
$exe=Join-Path $env:LOCALAPPDATA 'Programs\SchoolScheduleAI\SchoolScheduleAI.exe'
$shortcut=Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\School Schedule AI.lnk'
$shell=New-Object -ComObject WScript.Shell
$target=$shell.CreateShortcut($shortcut).TargetPath
if($target -ne $exe){throw 'Normal shortcut points to a different build'}
$p=Start-Process $shortcut -PassThru
Start-Sleep -Seconds 4
$running=@(Get-Process SchoolScheduleAI -ErrorAction Stop)
if($running.Count -ne 1 -or $running[0].Path -ne $exe){throw 'Normal app did not start from expected install path'}
$after=(Get-FileHash $real).Hash
if($after -ne $baseline){throw 'Real data changed during normal startup'}
$d=Get-Content -Raw -Encoding UTF8 $real | ConvertFrom-Json
$result=@{status='pass';real_data_unchanged=$true;real_data_sha256=$after;installed_exe=$exe;shortcut_target=$target;normal_app_pid=$running[0].Id;normal_teacher_count=@($d.teachers).Count;normal_section_count=@($d.sections).Count;isolated_test_roots_removed=$removed}
$result | ConvertTo-Json -Depth 4 | Set-Content (Join-Path $root 'evidence\restored-normal-app.json') -Encoding UTF8
$result | ConvertTo-Json -Depth 4
