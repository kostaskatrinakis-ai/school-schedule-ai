"""Authorized live UI Automation regression against isolated installed Windows app."""
import json,time,subprocess
from pathlib import Path
from live_utils import ui,observed,save,wait_ready,HERE,FORM
EVIDENCE=HERE/'evidence'
results=[]
def record(label,state=None):
 results.append({'case':label,'status':'pass'})
 print('PASS '+label,flush=True)
 if state is not None:(EVIDENCE/(str(len(results)).zfill(2)+'-ui.json')).write_text(json.dumps(state,ensure_ascii=False,indent=2))
 (EVIDENCE/'live-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
def button(name,window=FORM):
 a=ui(window=window);ui('invoke',observed(a,name),name,window=window)
def choose(index,label):
 a=ui();assert a[index]['Type']=='ComboBox';ui('choose',index,a[index]['Name'],label)
def name(value):
 a=ui();e=next(x for x in a if x['Type']=='Edit' and x['Id']!='PART_TextBox');ui('set',e['Index'],e['Name'],value)
def slot(day,p):
 a=ui();d=next(i for i,x in enumerate(a) if x['Type']=='CheckBox' and x['Name']==day)
 c=next(x for x in a[d+1:d+8] if x['Type']=='CheckBox' and x['Name']==f'{p}η');ui('toggle',c['Index'],c['Name'])
def snap(stage,previous):
 subprocess.run(['python3',str(HERE/'capture_snapshot.py'),stage,previous],check=True)
def preview():return '\n'.join(x['Name'] for x in ui() if x['Type']=='Text' and 'διδασκαλία' in x['Name'])
def open_existing():
 button('Σχολείο & ώρες','School Schedule AI');time.sleep(2);return wait_ready()
def close_form():button('Κλείσιμο')
button('Περιορισμοί','School Schedule AI');time.sleep(1)
a=open_existing();on=[x['Name'] for x in a if x['Type']=='CheckBox' and x['Toggle']=='On']
assert on==['Τρίτη','4η','Πέμπτη','1η','2η','Παρασκευή','2η'],on
record('prefilled existing week',a)
button('Αποθήκευση σχολείου και ωρών');time.sleep(.5)
e=ui(window='Σφάλμα');assert 'Επίλεξε αν το άλλο σχολείο' in str(e);record('location required before saving',e);button('OK','Σφάλμα')
name('Σχολείο ελέγχου Windows');choose(9,'Ίδιο συγκρότημα — χωρίς μετακίνηση');a=save();snap('samecampus','');record('same campus and teacher isolation',a)
for stage,previous in [('repeat1','samecampus'),('repeat2','repeat1')]:save();snap(stage,previous);record(stage+' no duplicates')
close_form();open_existing();save();snap('repeat3','repeat2');record('close reopen and save no duplicates')
choose(9,'Άλλη τοποθεσία — χρειάζεται μετακίνηση');a=ui();assert not any(x['Type']=='Edit' and x['Id']=='PART_TextBox' for x in a)
record('integer-only travel selector',a)
p=preview();assert 'Μετακίνηση: 3η, 5η' in p and 'Μετακίνηση: 1η, 3η' in p
save();snap('remote1','repeat3');record('one period travel and preview',ui())
a=ui();anchor=next(i for i,x in enumerate(a) if x['Name']=='Χρόνος πριν και μετά, σε διδακτικές περιόδους:');travel=next(x for x in a[anchor+1:] if x['Type']=='ComboBox')
choose(travel['Index'],'2 περίοδοι');save();snap('remote2','remote1');record('two period travel and boundaries',ui())
choose(9,'Ίδιο συγκρότημα — χωρίς μετακίνηση');save();snap('back_same','remote2');record('back to same campus keeps manual travel')
slot('Πέμπτη',1);slot('Πέμπτη',3);save();snap('edited','back_same');record('replace Thursday hour without duplicates')
name('ΑΛΛΑΓΗ ΠΟΥ ΘΑ ΑΚΥΡΩΘΕΙ');close_form();button('Ακύρωση','Μη αποθηκευμένες αλλαγές');assert any(x['Value']=='ΑΛΛΑΓΗ ΠΟΥ ΘΑ ΑΚΥΡΩΘΕΙ' for x in ui());record('cancel discard keeps draft')
close_form();button('Συνέχεια','Μη αποθηκευμένες αλλαγές');time.sleep(.3);open_existing();assert any(x['Value']=='Σχολείο ελέγχου Windows' for x in ui());snap('edited','back_same');record('confirmed discard leaves storage unchanged');close_form()
button('Προσθήκη άλλου σχολείου / ωρών','School Schedule AI');time.sleep(2);name('Σχολείο σύγκρουσης');choose(9,'Ίδιο συγκρότημα — χωρίς μετακίνηση');slot('Τρίτη',4);button('Αποθήκευση σχολείου και ωρών');time.sleep(3)
e=ui(window='Σφάλμα');text=' '.join(x['Name'] for x in e);assert all(x in text for x in ('Έλεγχος Windows','Τρίτη, 4η','Σχολείο σύγκρουσης','Σχολείο ελέγχου Windows'));assert '"status"' not in text and 'QA_T1' not in text
record('readable overlap rejection',e);button('OK','Σφάλμα');assert any(x['Value']=='Σχολείο σύγκρουσης' for x in ui());assert all(x['Enabled'] for x in ui() if x['Type']=='Edit');snap('edited','back_same');record('rejected save preserves data and draft and unlocks form');close_form();button('Συνέχεια','Μη αποθηκευμένες αλλαγές')
print('LIVE MATRIX COMPLETE',flush=True)
