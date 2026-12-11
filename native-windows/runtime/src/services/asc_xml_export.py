"""Standard aSc tables and a separate, explicit interoperability report."""
import hashlib
import json
import os
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET
from src.data_models import SchoolScheduleInput
from src.services.asc_xml_schema import external_id,DAYS
from src.services.school_data_store import SchoolDataStore,SchoolDataError
from src.services.period_times import period_range

def export_xml(data):
    root=ET.Element('timetable',{'importtype':'database','options':'idprefix:SchoolScheduleAI,daynumbering0,groupstype1,decimalseparatordot'})
    maps={k:{v.id:external_id(k[:1].upper(),v.id) for v in getattr(data,k)} for k in ('teachers','subjects','sections','rooms','teaching_requirements')}
    warnings=[];handled=set()
    def table(name,item,rows):
        columns=list(dict.fromkeys(key for row in rows for key in row))
        node=ET.SubElement(root,name,{'options':'','columns':','.join(columns)})
        for row in rows:ET.SubElement(node,item,{key:str(value) for key,value in row.items() if value is not None})
    def timeoff(kind,item):
        field={'teachers':'teacher_id','subjects':'subject_id','sections':'section_id','rooms':'room_id'}[kind]
        types={'teachers':{'unavailable','mandatory_off','specific_period_off','teacher_day_off'},'subjects':{'subject_unavailable'},'sections':{'section_unavailable'},'rooms':{'room_unavailable'}}[kind]
        cells=[['.']+['1']*data.schedule_frame.periods_per_day for _ in DAYS]
        if kind=='rooms' and item.availability_enabled:
            for slot in item.unavailable_slots:
                if slot.day in DAYS and 1<=slot.period<=data.schedule_frame.periods_per_day:cells[DAYS.index(slot.day)][slot.period]='0'
        for rule in data.constraints:
            if not rule.is_enabled or not rule.is_hard or rule.constraint_type.value not in types or getattr(rule,field,None)!=item.id:continue
            if rule.constraint_type.value=='teacher_day_off' and rule.day is None:continue
            handled.add(rule.id)
            for day in ([rule.day] if rule.day else data.schedule_frame.days):
                for period in (rule.periods or ([rule.period] if rule.period else range(1,data.schedule_frame.periods_per_day+1))):
                    if day in DAYS and 1<=period<=data.schedule_frame.periods_per_day:cells[DAYS.index(day)][period]='0'
        return ','.join(''.join(row) for row in cells)
    table('days','day',[dict(day=DAYS.index(d),name=d.value,short=d.value[:3]) for d in data.schedule_frame.days])
    table('periods','period',[dict(period=p,name=str(p),short=str(p),starttime=period_range(p)[0].strftime('%H:%M'),endtime=period_range(p)[1].strftime('%H:%M')) for p in range(1,data.schedule_frame.periods_per_day+1)])
    for kind,tab,tag in (('teachers','teachers','teacher'),('subjects','subjects','subject'),('rooms','classrooms','classroom')):
        rows=[dict(id=maps[kind][v.id],name=v.name,short=v.name[:12],timeoff=timeoff(kind,v),**({'capacity':v.capacity if v.capacity is not None else '*'} if kind=='rooms' else {})) for v in getattr(data,kind)]
        table(tab,tag,rows)
    bases=[s for s in data.sections if not s.is_teaching_group]
    table('classes','class',[dict(id=maps['sections'][s.id],name=s.name,short=s.name,teacherid=maps['teachers'].get(s.responsible_teacher_id,''),timeoff=timeoff('sections',s)) for s in bases])
    groups=[];section_groups={}
    for section in data.sections:
        member_ids=section.member_section_ids if section.is_teaching_group else [section.id]
        section_groups[section.id]=[]
        for member in member_ids:
            gid='G_'+external_id('S',section.id)+'_'+external_id('S',member)
            name=section.name
            base=next(s for s in bases if s.id==member)
            if name.startswith(base.name+' / '):name=name[len(base.name)+3:]
            groups.append(dict(id=gid,classid=maps['sections'][member],name='Celá trieda' if not section.is_teaching_group else name,entireclass='0' if section.is_teaching_group else '1',divisiontag=external_id('D',section.parallel_group_id) if section.parallel_group_id else ''))
            section_groups[section.id].append(gid)
        if section.is_teaching_group:
            warnings.append('Η ομάδα '+section.id+' μεταφέρεται ως ομάδα ανά βασικό τμήμα. Πλήθος μαθητών, ακριβής κατανομή μελών και πρόσθετοι κανόνες ομάδας δεν περιλαμβάνονται.')
    table('groups','group',groups)
    entries=data.base_schedule.entries_by_assignment();lessons=[];cards=[]
    for req in data.teaching_requirements:
        teachers=[maps['teachers'][req.teacher_id]]+([maps['teachers'][req.co_teacher_id]] if req.co_teacher_id else [])
        lid=maps['teaching_requirements'][req.id];placed=sorted(entries.get(req.id,[]),key=lambda e:(DAYS.index(e.slot.day),e.slot.period))
        block=[c for c in data.constraints if c.is_enabled and c.is_hard and c.constraint_type.value=='teacher_consecutive_subject' and c.teacher_id==req.teacher_id and c.subject_id==req.subject_id and c.section_id==req.section_id and c.min_consecutive_periods==2 and c.day is None]
        duration=2 if block and req.hours_per_week==2 and (not placed or len(placed)==2 and placed[0].slot.day==placed[1].slot.day and placed[0].slot.period+1==placed[1].slot.period and placed[0].room_id==placed[1].room_id) else 1
        if duration==2:handled.update(c.id for c in block)
        lessons.append(dict(id=lid,subjectid=maps['subjects'][req.subject_id],groupids=','.join(section_groups[req.section_id]),teacherids=','.join(teachers),classroomids=maps['rooms'].get(req.room_id,''),periodsperweek=req.hours_per_week,durationperiods=duration))
        for entry in placed[::duration]:
            if (entry.teacher_id,entry.co_teacher_id,entry.subject_id,entry.section_id)!=(req.teacher_id,req.co_teacher_id,req.subject_id,req.section_id):raise ValueError('Το πρόγραμμα έχει τοποθέτηση με διαφορετικά στοιχεία από την ανάθεση '+req.id)
            cards.append(dict(lessonid=lid,day=DAYS.index(entry.slot.day),period=entry.slot.period,durationperiods=duration,classroomids=maps['rooms'].get(entry.room_id,'')))
    table('lessons','lesson',lessons);table('cards','card',cards)
    unsupported=[dict(id=c.id,type=c.constraint_type.value,scope=c.scope.value,is_hard=c.is_hard,weight=c.weight) for c in data.constraints if c.id not in handled]
    if unsupported:warnings.append('Οι αναφερόμενοι περιορισμοί και τα βάρη τους δεν μεταφέρονται στο τυπικό XML aSc.')
    warnings.append('Οι γενικές ρυθμίσεις βελτιστοποίησης, τα έκτακτα προγράμματα και οι εφημερίες δεν περιλαμβάνονται στο XML.')
    for subject in data.subjects:
        if subject.is_lab or subject.required_room_id:warnings.append('Δεν μεταφέρονται οι απαιτήσεις εργαστηρίου/ειδικής αίθουσας του μαθήματος '+subject.id+'. Οι τοποθετημένες αίθουσες παραμένουν στις κάρτες.')
    for room in data.rooms:
        if room.usage_mode.value!='general' or room.is_lab:warnings.append('Δεν μεταφέρεται ο ρόλος/η συμβατότητα της αίθουσας '+room.id+'.')
    warnings.append('Τα ανώτατα εβδομαδιαία ωράρια εκπαιδευτικών και το πλήθος μαθητών τμημάτων δεν περιλαμβάνονται στους βασικούς πίνακες.')
    warnings.append('Το aSc υποστηρίζει μερικώς την εισαγωγή τοποθετημένων καρτών. Χρειάζεται έλεγχος του προγράμματος μέσα στο aSc μετά την εισαγωγή.')
    ET.indent(root)
    return ET.tostring(root,encoding='utf-8',xml_declaration=True),dict(warnings=warnings,unsupported_constraints=unsupported,counts=dict(lessons=len(lessons),cards=len(cards)))

# This profile matches the supplied aSc six-table timetable layout. It carries
# saved placements only; the standard lessons/database export above is retained.
TIMETABLE_COLUMNS = {
    'teachers': ('teacher', ('id', 'name', 'short')),
    'classes': ('class', ('id', 'name')),
    'subjects': ('subject', ('id', 'name', 'short')),
    'classrooms': ('classroom', ('id', 'name', 'short')),
    'groups': ('group', ('id', 'name', 'classid', 'entireclass')),
    'cards': ('card', ('day', 'period', 'classids', 'groupids', 'subjectid', 'teacherids', 'classroomid')),
}
TIMETABLE_OPTIONS = 'import:disable,canadd,canremove,canupdate,primarytt,silent'


def export_timetable_xml(data):
    """Export saved periods as self-contained cards, with truthful UTF-8 bytes."""
    maps = {}; records = {}
    for kind in ('teachers', 'subjects', 'sections', 'rooms', 'teaching_requirements'):
        rows = getattr(data, kind)
        records[kind] = {}
        maps[kind] = {}
        for row in rows:
            if not row.id.strip() or row.id in records[kind]:
                raise ValueError('Κενό ή διπλό ID στα δεδομένα εξαγωγής: ' + kind)
            records[kind][row.id] = row
            maps[kind][row.id] = external_id(kind[:1].upper(), row.id)
        if len(set(maps[kind].values())) != len(maps[kind]):
            raise ValueError('Σύγκρουση ID XML στα δεδομένα εξαγωγής: ' + kind)

    def ref(kind, value):
        if value not in maps[kind]:
            raise ValueError('Άγνωστη αναφορά στα δεδομένα εξαγωγής: ' + kind + '/' + str(value))
        return maps[kind][value]

    bases = [section for section in data.sections if not section.is_teaching_group]
    base_ids = {section.id for section in bases}
    groups = []; section_groups = {}; section_classes = {}; group_ids = set()
    for section in data.sections:
        members = section.member_section_ids if section.is_teaching_group else [section.id]
        if not members or len(set(members)) != len(members) or not set(members) <= base_ids:
            raise ValueError('Η ομάδα δεν αναφέρεται σε διακριτά βασικά τμήματα: ' + section.id)
        section_classes[section.id] = [ref('sections', member) for member in members]
        section_groups[section.id] = []
        for member in members:
            # Hash the pair rather than joining IDs with an ambiguous separator.
            key = json.dumps([section.id, member], ensure_ascii=False, separators=(',', ':'))
            gid = 'G_' + hashlib.sha256(key.encode('utf-8')).hexdigest()[:24]
            if gid in group_ids:
                raise ValueError('Σύγκρουση ID ομάδας XML.')
            group_ids.add(gid)
            name = section.name
            base = records['sections'][member]
            if name.startswith(base.name + ' / '):
                name = name[len(base.name) + 3:]
            groups.append(dict(id=gid, name=name if section.is_teaching_group else 'Ολόκληρο το τμήμα',
                               classid=ref('sections', member), entireclass='0' if section.is_teaching_group else '1'))
            section_groups[section.id].append(gid)

    for req in data.teaching_requirements:
        ref('teachers', req.teacher_id); ref('subjects', req.subject_id); ref('sections', req.section_id)
        if req.co_teacher_id:
            ref('teachers', req.co_teacher_id)
        if req.room_id:
            ref('rooms', req.room_id)

    placed = {req.id: [] for req in data.teaching_requirements}
    seen_slots = set()
    for block in data.base_schedule.scheduled_assignments:
        if block.requirement_id not in records['teaching_requirements']:
            raise ValueError('Το αποθηκευμένο πρόγραμμα έχει άγνωστη ανάθεση: ' + block.requirement_id)
        req = records['teaching_requirements'][block.requirement_id]
        for entry in block.entries:
            if (entry.assignment_id, entry.teacher_id, entry.co_teacher_id, entry.subject_id, entry.section_id) != (
                    req.id, req.teacher_id, req.co_teacher_id, req.subject_id, req.section_id):
                raise ValueError('Το πρόγραμμα έχει τοποθέτηση με διαφορετικά στοιχεία από την ανάθεση ' + req.id)
            if entry.slot.day not in DAYS or entry.slot.day not in data.schedule_frame.days or not 1 <= entry.slot.period <= data.schedule_frame.periods_per_day:
                raise ValueError('Το πρόγραμμα έχει τοποθέτηση εκτός του ωραρίου: ' + req.id)
            if entry.room_id:
                ref('rooms', entry.room_id)
            key = (req.id, entry.slot.day, entry.slot.period)
            if key in seen_slots:
                raise ValueError('Το πρόγραμμα έχει διπλή τοποθέτηση της ίδιας ανάθεσης: ' + req.id)
            seen_slots.add(key)
            placed[req.id].append(entry)

    cards = []; unplaced = []
    for req in data.teaching_requirements:
        entries = sorted(placed[req.id], key=lambda entry: (DAYS.index(entry.slot.day), entry.slot.period))
        if len(entries) > req.hours_per_week:
            raise ValueError('Οι τοποθετημένες ώρες υπερβαίνουν την ανάθεση: ' + req.id)
        if len(entries) < req.hours_per_week:
            unplaced.append(dict(id=req.id, required_periods=req.hours_per_week, exported_periods=len(entries),
                                 unplaced_periods=req.hours_per_week - len(entries)))
        teachers = [ref('teachers', req.teacher_id)]
        if req.co_teacher_id:
            teachers.append(ref('teachers', req.co_teacher_id))
        for entry in entries:
            cards.append(dict(day=DAYS.index(entry.slot.day), period=entry.slot.period,
                              classids=','.join(section_classes[req.section_id]),
                              groupids=','.join(section_groups[req.section_id]),
                              subjectid=ref('subjects', req.subject_id), teacherids=','.join(teachers),
                              classroomid=ref('rooms', entry.room_id) if entry.room_id else ''))

    root = ET.Element('timetable', {'ascttversion': '2023.12.1', 'importtype': 'database',
                      'options': 'idprefix:SchoolScheduleAI', 'displayname': 'School Schedule AI', 'displaycountries': 'gr'})
    entities = lambda kind: [dict(id=ref(kind, row.id), name=row.name, short=row.name[:12]) for row in getattr(data, kind)]
    rows = {'teachers': entities('teachers'), 'classes': [dict(id=ref('sections', row.id), name=row.name) for row in bases],
            'subjects': entities('subjects'), 'classrooms': entities('rooms'), 'groups': groups, 'cards': cards}
    for name, (tag, columns) in TIMETABLE_COLUMNS.items():
        node = ET.SubElement(root, name, {'options': TIMETABLE_OPTIONS, 'columns': ','.join(columns)})
        for row in rows[name]:
            ET.SubElement(node, tag, {key: str(row[key]) for key in columns})
    ET.indent(root)
    content = ET.tostring(root, encoding='UTF-8', xml_declaration=True)
    try:
        ET.fromstring(content)
    except ET.ParseError as exc:
        raise ValueError('Τα δεδομένα περιέχουν χαρακτήρες που δεν επιτρέπονται σε XML.') from exc

    unsupported = [dict(id=rule.id, type=rule.constraint_type.value, scope=rule.scope.value,
                        is_enabled=rule.is_enabled, is_hard=rule.is_hard, weight=rule.weight) for rule in data.constraints]
    # Report field names only, never integration settings or credential values.
    transferred = {'teachers': {'id', 'name'}, 'subjects': {'id', 'name'},
                   'sections': {'id', 'name', 'is_teaching_group', 'member_section_ids'}, 'rooms': {'id', 'name'}}
    omitted_fields = sorted(set(type(data).model_fields) - set(transferred) - {'base_schedule'})
    for kind, exported in transferred.items():
        omitted_fields.extend(kind + '.' + field for row in getattr(data, kind)
                              for field in type(row).model_fields if field not in exported)
    missing_rooms = sum(not card['classroomid'] for card in cards)
    warnings = ['Η μορφή αυτή μεταφέρει μόνο τις αποθηκευμένες τοποθετήσεις του βασικού προγράμματος. Οι μη τοποθετημένες ώρες δεν δημιουργούν κάρτες.',
                'Δεν μεταφέρονται περιορισμοί, βάρη, γενικές ρυθμίσεις, πλήρεις αναθέσεις ή εβδομαδιαίες απαιτήσεις. Δες την αναφορά μη μεταφερόμενων πεδίων.',
                'Δεν μεταφέρονται έκτακτα προγράμματα, εφημερίες, εξωτερικές δεσμεύσεις, ρυθμίσεις βοηθού, δημοσίευσης ή στοιχεία σύνδεσης.',
                'Η δομή ακολουθεί το XML αναφοράς. Η εισαγωγή και η τελική εμφάνιση χρειάζονται έλεγχο στην εφαρμογή προορισμού.']
    if not cards:
        warnings.append('Δεν υπάρχει αποθηκευμένο πρόγραμμα για εξαγωγή καρτών. Αποθήκευσε το πρόγραμμα και επανάλαβε την εξαγωγή.')
    if unplaced:
        warnings.append('Υπάρχουν αναθέσεις χωρίς όλες τις τοποθετημένες ώρες τους· αναφέρονται χωριστά και δεν συμπληρώνονται αυτόματα.')
    if missing_rooms:
        warnings.append('Υπάρχουν κάρτες χωρίς αποθηκευμένη αίθουσα. Το classroomid έμεινε κενό, χωρίς δημιουργία πλασματικής αίθουσας.')
    report = dict(format='timetable', encoding='UTF-8', warnings=warnings, unsupported_constraints=unsupported,
                  non_transferred_fields=sorted(set(omitted_fields)), unplaced_requirements=unplaced,
                  cards_without_classroom=missing_rooms,
                  counts={**{name: len(values) for name, values in rows.items()}, 'requirements': len(data.teaching_requirements)})
    return content, report


def xml_export_payload(raw,*,path='school_data.json'):
    try:
        payload=json.loads(raw or '{}') if isinstance(raw,str) else raw
        if not isinstance(payload,dict):raise ValueError('Μη έγκυρο αίτημα εξαγωγής XML.')
        profile=payload.get('format','standard')
        if profile not in ('standard','timetable'):raise ValueError('Μη υποστηριζόμενη μορφή XML. Επίλεξε standard ή timetable.')
        original,_=SchoolDataStore(path).read();data=SchoolScheduleInput.model_validate(original)
        content,report=(export_timetable_xml(data) if profile=='timetable' else export_xml(data))
        target=Path(payload['path']).expanduser().resolve()
        if target.suffix.lower()!='.xml':raise ValueError('Η εξαγωγή χρειάζεται αρχείο .xml.')
        if target==Path(path).resolve():raise ValueError('Μη έγκυρος προορισμός εξαγωγής.')
        target.parent.mkdir(parents=True,exist_ok=True)
        def write(destination,body):
            fd,temp=tempfile.mkstemp(prefix='.asc-',dir=destination.parent)
            try:
                with os.fdopen(fd,'wb') as stream:stream.write(body)
                os.replace(temp,destination)
            finally:
                if os.path.exists(temp):os.unlink(temp)
        reportpath=target.with_suffix('.import-report.json')
        write(reportpath,json.dumps(report,ensure_ascii=False,indent=2).encode())
        write(target,content)
        return dict(status='ok',saved=False,path=str(target),report_path=str(reportpath),**report)
    except (ValueError,TypeError,KeyError,OSError,SchoolDataError) as exc:return dict(status='error',saved=False,errors=[str(exc)])
