import subprocess,base64,sys,json
stage=sys.argv[1];previous=sys.argv[2] if len(sys.argv)>2 else ''
assert stage.replace('_','').isalnum() and previous.replace('_','').isalnum() if previous else stage.replace('_','').isalnum()
s="& 'C:\\Mac\\Home\\Projects\\School Programm\\native-windows\\tests\\ExternalSchoolLiveQa\\capture_snapshot.ps1' -Stage '"+stage+"' -Previous '"+previous+"'"
r=subprocess.run(['prlctl','exec','{fb1dadde-3285-410f-a41c-5d177a6c1db8}','--current-user','powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-EncodedCommand',base64.b64encode(s.encode('utf-16le')).decode()],capture_output=True)
for line in r.stdout.decode('utf-8','replace').splitlines():
 try:
  j=json.loads(line);print(json.dumps({k:j[k] for k in ('status','stage','assertion_count','declaration_ids','computed_automatic_travel') if k in j},ensure_ascii=False))
 except ValueError:print(line)
if r.returncode: print(r.stderr.decode('utf-8','replace'))
sys.exit(r.returncode)
