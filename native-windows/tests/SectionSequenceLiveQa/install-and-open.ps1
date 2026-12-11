$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$root=[IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$evidence=Join-Path $PSScriptRoot 'evidence'
if(Get-Process SchoolScheduleAI -ErrorAction SilentlyContinue){throw 'Close the current application before installation.'}
$real=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI\runtime\school_data.json'
$baseline=(Get-FileHash $real).Hash
@{real_path=$real;sha256=$baseline}|ConvertTo-Json|Set-Content (Join-Path $evidence 'real-data-baseline.json')
& (Join-Path $root 'scripts\Install-Local.ps1')
$installed=Join-Path $env:LOCALAPPDATA 'Programs\SchoolScheduleAI'
$source=Join-Path $root 'dist\SchoolScheduleAI-win-x64'
$files=@('SchoolScheduleAI.exe','SchoolScheduleAI.dll')+@((Get-Content -Raw (Join-Path $evidence 'backend-files.json')|ConvertFrom-Json)|ForEach-Object {'runtime\src\'+$_.Replace('/','\')})
$hashes=@()
foreach($file in $files){
 $expected=(Get-FileHash (Join-Path $source $file)).Hash
 $actual=(Get-FileHash (Join-Path $installed $file)).Hash
 if($expected -ne $actual){throw "Installed source mismatch: $file"}
 $hashes+=@{file=$file;sha256=$actual}
}
$hashes|ConvertTo-Json|Set-Content (Join-Path $evidence 'installed-hashes.json')
$python=Join-Path $installed 'runtime\.python\python.exe'
& $python -X utf8 -B (Join-Path $PSScriptRoot 'verify_installed.py') (Join-Path $installed 'runtime') | Set-Content (Join-Path $evidence 'installed-engine-checks.json') -Encoding UTF8
if($LASTEXITCODE -ne 0){throw 'Installed Windows engine checks failed.'}
$qaRoot=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI-QA-Sequence-20261017'
$qa=Join-Path $qaRoot 'runtime'
if(Test-Path $qaRoot){
 $data=Get-Content -Raw -Encoding UTF8 (Join-Path $qa 'school_data.json')|ConvertFrom-Json
 if($data.school_name -ne 'My School' -or (@($data.teachers.id|Sort-Object)-join ',') -ne 'QA_T1,QA_T2,QA_T3'){throw 'Existing directory is not the expected synthetic QA school.'}
}else{
 New-Item -ItemType Directory -Path $qa|Out-Null
 Copy-Item (Join-Path $PSScriptRoot 'fixture.json') (Join-Path $qa 'school_data.json')
}
$env:SCHOOL_SCHEDULE_DATA_DIR=$qaRoot
$process=Start-Process (Join-Path $installed 'SchoolScheduleAI.exe') -PassThru
if((Get-FileHash $real).Hash -ne $baseline){throw 'Real data changed during isolated setup.'}
@{pid=$process.Id;qa_root=$qaRoot;real_data_unchanged=$true}|ConvertTo-Json
