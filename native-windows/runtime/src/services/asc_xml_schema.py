"""aSc's documented tables, safe XML parsing and exact timeoff cells."""
import hashlib
import re
from pathlib import Path
from xml.etree import ElementTree as ET
from src.domain.enums import Day

DAYS=list(Day)
TABLES={'teachers':'teacher','subjects':'subject','classes':'class','classrooms':'classroom',
        'groups':'group','lessons':'lesson','cards':'card','days':'day','daysdefs':'daysdef','periods':'period'}
INPUT_FIELDS={
    'teachers':{'id','name','short','timeoff'},'subjects':{'id','name','short','timeoff'},
    'classes':{'id','name','short','grade','teacherid','timeoff'},'classrooms':{'id','name','short','capacity','timeoff'},
    'groups':{'id','name','classid','entireclass','divisiontag','ascttdivision'},
    'lessons':{'id','subjectid','classids','classid','groupids','groupid','teacherids','teacherid','classroomids','classroomid','periodsperweek','durationperiods','periodspercard','terms','weeks'},
    'cards':{'lessonid','day','days','period','durationperiods','classroomids','classroomid'},
    'days':{'day','name','short'},'daysdefs':{'id','name','short','days'},'periods':{'period','name','short'},
}

def external_id(prefix,value):
    return value if re.fullmatch(r'[A-Za-z0-9_-]+',value) else prefix+hashlib.sha256(value.encode()).hexdigest()[:20]

def ids(row,plural,singular=None):
    value=row.get(plural,row.get(singular or plural,''))
    return [s.strip() for s in value.split(',') if s.strip()]

def parse_file(path,*,return_digest=False):
    raw=Path(path).read_bytes()
    if len(raw)>10*1024*1024:raise ValueError('Το XML υπερβαίνει το όριο των 10 MiB.')
    try:source=raw.decode('utf-8-sig')
    except UnicodeDecodeError as exc:raise ValueError('Το XML πρέπει να είναι κωδικοποιημένο σε UTF-8.') from exc
    if re.search(r'<!\s*(DOCTYPE|ENTITY)',source,re.I):raise ValueError('Το XML δεν επιτρέπεται να περιέχει DTD ή δηλώσεις οντοτήτων.')
    try:root=ET.fromstring(source)
    except ET.ParseError as exc:raise ValueError('Μη έγκυρη σύνταξη XML: '+str(exc)) from exc
    if root.tag!='timetable':raise ValueError('Αναμένεται XML aSc με ρίζα timetable.')
    options=set(root.get('options','').split(','))
    if 'groupstype2' in options:raise ValueError('Η παλιά μορφή groupstype2 δεν υποστηρίζεται. Εξάγαγε groupstype1 από το aSc.')
    tables={};warnings=[]
    for table in root:
        if table.tag not in TABLES:
            warnings.append('Δεν μεταφέρεται ο πίνακας '+table.tag+'.');continue
        if table.tag in tables:raise ValueError('Διπλός πίνακας XML: '+table.tag)
        rows=[];seen=set()
        for child in table:
            if child.tag!=TABLES[table.tag]:raise ValueError('Μη έγκυρη γραμμή στον πίνακα '+table.tag)
            row=dict(child.attrib)
            for field in sorted(set(row)-INPUT_FIELDS[table.tag]):
                if row[field] not in ('','0','*'):warnings.append('Δεν μεταφέρεται πεδίο '+table.tag+'/'+row.get('id',row.get('lessonid',''))+'/'+field+'.')
            if row.get('id'):
                if row['id'] in seen:raise ValueError('Διπλό ID στον πίνακα '+table.tag+': '+row['id'])
                seen.add(row['id'])
            if list(child):warnings.append('Δεν μεταφέρονται προσαρμοσμένα πεδία: '+table.tag+'/'+row.get('id',''))
            rows.append(row)
        tables[table.tag]=rows
    if tables.get('days') and tables.get('daysdefs'):raise ValueError('Το XML περιέχει ταυτόχρονα days και daysdefs.')
    parsed=tables,options,list(dict.fromkeys(warnings))
    return (*parsed,hashlib.sha256(raw).hexdigest()) if return_digest else parsed

def card_days(row,options):
    if row.get('days'):
        mask=row['days']
        if any(c not in '01' for c in mask) or '1' in mask[5:]:raise ValueError('Δεν υποστηρίζονται κύκλοι ημερών πέρα από Δευτέρα–Παρασκευή.')
        return [DAYS[i] for i,c in enumerate(mask[:5]) if c=='1']
    number=int(row.get('day','-1'))-(1 if 'daynumbering1' in options else 0)
    if not 0<=number<5:raise ValueError('Μη έγκυρη ημέρα XML.')
    return [DAYS[number]]

def timeoff_cells(value,frame):
    if not value:return [],[]
    rows=value.split(',');blocked=[];warnings=[]
    for day_index,row in enumerate(rows):
        if not row:continue
        if any(c not in '01?.' for c in row):raise ValueError('Μη έγκυρη συμβολοσειρά timeoff.')
        if day_index>=5:
            if '0' in row:raise ValueError('Αποκλεισμός σε ημέρα εκτός της πενθήμερης εβδομάδας.')
            continue
        # The first character is always period zero, even in a one-based timetable.
        if row[0]=='0':warnings.append('Δεν μεταφέρεται ο αποκλεισμός μηδενικής ώρας.')
        for period,char in enumerate(row[1:],1):
            if char=='?':warnings.append('Το ερωτηματικό προτίμησης timeoff δεν έχει ισοδύναμο βάρος και δεν μεταφέρεται.')
            if char=='0':
                if DAYS[day_index] not in frame.days or period>frame.periods_per_day:
                    raise ValueError('Αποκλεισμός XML εκτός του ωραρίου του app.')
                blocked.append((DAYS[day_index],period))
    return blocked,list(dict.fromkeys(warnings))
