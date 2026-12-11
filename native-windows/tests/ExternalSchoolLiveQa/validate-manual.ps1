$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$root='C:\Mac\Home\Projects\School Programm\native-windows\tests\ExternalSchoolLiveQa'
$runtime=Join-Path $env:LOCALAPPDATA 'Programs\SchoolScheduleAI\runtime'
$py=Join-Path $runtime '.python\python.exe'
foreach($stage in @('final-restart','manual-created','manual-empty-rejected','manual-edited','manual-duplicate-rejected','manual-restored')){
 $periods=if($stage -in @('final-restart','manual-restored')){'7'}else{'6,7'}
 $log=Join-Path $root ('evidence\'+$stage+'-calendar.json')
 & $py -X utf8 -B (Join-Path $root 'verify_manual_travel.py') (Join-Path $root ('evidence\'+$stage+'.json')) --runtime $runtime --expected-periods $periods | Set-Content $log -Encoding UTF8
 if($LASTEXITCODE -ne 0){Get-Content $log;throw ('Manual runtime validation failed '+$stage)}
 $r=Get-Content -Raw -Encoding UTF8 $log | ConvertFrom-Json
 Write-Output ('PASS '+$stage+' '+$r.assertion_count+' assertions; periods '+$periods)
}
