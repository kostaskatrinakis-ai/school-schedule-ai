"""Live UIA checks on final installed build, after the main matrix and restart."""
import json,time
from live_utils import ui,observed,HERE
from guest_snapshot import snapshot
FORM='Μετακίνηση εκπαιδευτικού'
E=HERE/'evidence'
results=[]
def state():return ui(window=FORM)
def button(name,window=FORM):
 a=ui(window=window);ui('invoke',observed(a,name),name,window=window)
def record(label,a=None):
 results.append({'case':label,'status':'pass'})
 print('PASS '+label,flush=True)
 (E/'manual-live-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
 if a is not None:(E/('manual-'+str(len(results)).zfill(2)+'-ui.json')).write_text(json.dumps(a,ensure_ascii=False,indent=2))
def wait_saved():
 for _ in range(20):
  a=state()
  b=[x for x in a if x['Type']=='Button' and x['Name']=='Αποθήκευση μετακίνησης']
  if b and b[0]['Enabled']:return a
  time.sleep(.25)
 raise AssertionError('Manual save did not complete')
def save():
 button('Αποθήκευση μετακίνησης');time.sleep(.5);return wait_saved()
def row_button(title,name):
 a=state();start=next(i for i,x in enumerate(a) if x['Type']=='Text' and x['Name']==title)
 candidates=[x for x in a[start+1:start+3] if x['Type']=='Button' and x['Name']==name]
 assert len(candidates)==1,(title,name,candidates)
 c=candidates[0];ui('invoke',c['Index'],c['Name'],window=FORM)
def toggle(period):
 a=state();name=f'{period}η';ui('toggle',observed(a,name,'CheckBox'),name,window=FORM)
def equal_sections(a,b):
 for key in ('external_schools','external_teaching','teacher_travel'):
  assert a[key]==b[key],key
before=json.loads((E/'edited.json').read_text(encoding='utf-8-sig'))
restarted=snapshot('final-restart');equal_sections(before,restarted)
record('final installed build restart and unchanged school save preserves all IDs and declarations')
toggle(6);a=save();created=snapshot('manual-created')
new=[r for r in created['teacher_travel'] if r['id']!='QA_MANUAL']
assert len(new)==1 and new[0]['day']=='Monday' and new[0]['periods']==[6]
assert len(created['teacher_travel'])==2 and created['external_teaching']==before['external_teaching']
record('create Monday sixth period; original manual seventh and teaching retained',a)
button('Αποθήκευση μετακίνησης');time.sleep(.3)
a=ui(window='Σφάλμα');assert 'Επίλεξε τουλάχιστον μία ώρα μετακίνησης.' in str(a)
record('immediate repeated save blocked after selection reset',a);button('OK','Σφάλμα')
equal_sections(created,snapshot('manual-empty-rejected'))
row_button('Δευτέρα · 6η','Επεξεργασία');a=state();assert any(x['Name']=='6η' and x['Toggle']=='On' for x in a)
a=save();edited=snapshot('manual-edited');equal_sections(created,edited)
record('edit existing manual travel preserves same ID and creates no duplicate',a)
button('Νέα δήλωση');toggle(6);button('Αποθήκευση μετακίνησης');time.sleep(2)
a=ui(window='Σφάλμα');text=' '.join(x['Name'] for x in a)
assert all(s in text for s in ('Έλεγχος Windows','Δευτέρα','δύο φορές')) and '"status"' not in text and 'QA_T1' not in text
record('duplicate manual period rejected with readable Greek message',a);button('OK','Σφάλμα')
a=state();assert any(x['Name']=='6η' and x['Toggle']=='On' and x['Enabled'] for x in a)
equal_sections(edited,snapshot('manual-duplicate-rejected'))
record('failed manual save preserves draft, unlocks controls and leaves storage unchanged',a)
button('Νέα δήλωση');a=ui(window='Μη αποθηκευμένη μετακίνηση')
assert any(x['Name']=='Συνέχεια' for x in a);button('Συνέχεια','Μη αποθηκευμένη μετακίνηση')
row_button('Δευτέρα · 6η','Διαγραφή');a=ui(window='Διαγραφή μετακίνησης')
assert any(x['Name']=='Συνέχεια' for x in a);button('Συνέχεια','Διαγραφή μετακίνησης')
time.sleep(.5);a=wait_saved();restored=snapshot('manual-restored');equal_sections(before,restored)
record('delete only new manual travel restores original fixture',a)
button('Κλείσιμο')
print('MANUAL LIVE MATRIX COMPLETE',flush=True)
