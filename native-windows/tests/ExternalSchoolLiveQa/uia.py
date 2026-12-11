#!/usr/bin/env python3
"""Windows UI Automation driver; only use with explicit user authorization."""
import base64,subprocess,sys
from pathlib import Path
args=sys.argv[1:]
ps_path=r'C:\Mac\Home\Projects\School Programm\native-windows\tests\ExternalSchoolLiveQa\ui_driver.ps1'
def quote(s):return "'"+s.replace("'","''")+"'"
cmd='& '+quote(ps_path)+' '+' '.join(quote(x) if not x.startswith('-') else x for x in args)
r=subprocess.run(['prlctl','exec','{fb1dadde-3285-410f-a41c-5d177a6c1db8}','--current-user','powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-EncodedCommand',base64.b64encode(cmd.encode('utf-16le')).decode()],capture_output=True)
print(r.stdout.decode('utf-8','replace'))
if r.returncode:print(r.stderr.decode('utf-8','replace'),file=sys.stderr)
sys.exit(r.returncode)
