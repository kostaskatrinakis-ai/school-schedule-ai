import json,subprocess,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
FORM='Άλλο σχολείο & μετακίνηση'
def ui(action='dump',index=None,name='',value=None,window=FORM):
 args=['python3',str(HERE/'uia.py'),'-Window',window,'-Action',action]
 if index is not None:args+=['-Index',str(index),'-ExpectedName',name]
 if value is not None:args+=['-Value',value]
 for attempt in range(3 if action=='dump' else 1):
  p=subprocess.run(args,capture_output=True,text=True)
  if p.returncode==0:return json.loads(p.stdout)
  if action=='dump' and attempt<2:time.sleep(.3);continue
  raise RuntimeError(p.stdout+p.stderr)
def wait_ready():
 for _ in range(20):
  a=ui(); buttons=[x for x in a if x['Type']=='Button' and x['Name']=='Αποθήκευση σχολείου και ωρών']
  if any(x['Type']=='Window' for x in a): raise RuntimeError('Unexpected modal: '+str(a[:5]))
  if buttons and buttons[0]['Enabled']:return a
  time.sleep(.25)
 raise RuntimeError('Save did not complete')
def observed(a,name,type='Button'):
 matches=[x for x in a if x['Type']==type and x['Name']==name]
 assert len(matches)==1,(name,matches)
 return matches[0]['Index']
def save():
 a=wait_ready();i=observed(a,'Αποθήκευση σχολείου και ωρών');ui('invoke',i,'Αποθήκευση σχολείου και ωρών');time.sleep(.3);return wait_ready()
