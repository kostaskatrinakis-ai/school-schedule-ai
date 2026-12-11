"""Read-only snapshots from the isolated live QA workspace, never real data."""
import base64,json,subprocess
from live_utils import HERE
VM='{fb1dadde-3285-410f-a41c-5d177a6c1db8}'
def ps(script):
 p=subprocess.run(['prlctl','exec',VM,'--current-user','powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-EncodedCommand',base64.b64encode(script.encode('utf-16le')).decode()],capture_output=True)
 if p.returncode:raise RuntimeError(p.stdout.decode('utf-8','replace')+p.stderr.decode('utf-8','replace'))
 return p.stdout.decode('utf-8','replace')
def snapshot(label):
 assert label.replace('-','').isalnum()
 script="""$ErrorActionPreference='Stop';[Console]::OutputEncoding=[Text.Encoding]::UTF8
 $qa=Join-Path $env:LOCALAPPDATA 'SchoolScheduleAI-QA-ExternalForm-20261017\\runtime\\school_data.json'
 $data=Get-Content -Raw -Encoding UTF8 $qa | ConvertFrom-Json
 if((@($data.teachers.id|Sort-Object)-join ',') -ne 'QA_T1,QA_T2'){throw 'QA fixture guard failed'}
 Copy-Item -LiteralPath $qa -Destination 'C:\\Mac\\Home\\Projects\\School Programm\\native-windows\\tests\\ExternalSchoolLiveQa\\evidence\\LABEL.json' -Force
 """.replace('LABEL',label)
 ps(script)
 return json.loads((HERE/'evidence'/f'{label}.json').read_text(encoding='utf-8-sig'))
if __name__=='__main__':
 import sys
 d=snapshot(sys.argv[1]);print(json.dumps({k:d[k] for k in ('external_schools','external_teaching','teacher_travel')},ensure_ascii=False))
