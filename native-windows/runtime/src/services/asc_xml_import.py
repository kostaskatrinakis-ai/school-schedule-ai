"""Preview aSc records against current IDs; merge only after explicit acceptance."""
import hashlib
import json
from copy import deepcopy
from src.data_models import SchoolScheduleInput,TeachingRequirement,WeeklySchedule,ScheduledAssignment,ScheduleEntry,TimeSlot
from src.domain.entities import Teacher,Subject,Section,Room
from src.domain.constraints import TeacherConstraint,SubjectConstraint,SectionConstraint,RoomConstraint
from src.services.asc_xml_schema import parse_file,ids,timeoff_cells,DAYS
from src.services.school_data_store import SchoolDataStore,SchoolDataError
from src.services.schedule_quality import hard_schedule_errors

MODELS={'teachers':Teacher,'subjects':Subject,'sections':Section,'rooms':Room}
TABLES={'teachers':'teachers','subjects':'subjects','sections':'classes','rooms':'classrooms'}

def import_preview(payload,original,revision):
    data=SchoolScheduleInput.model_validate(original)
    tables,options,warnings,file_digest=parse_file(payload['path'],return_digest=True)
    warnings.append('Οι υπάρχοντες περιορισμοί διατηρούνται. Η εισαγωγή δεν αφαιρεί προηγούμενους αποκλεισμούς διαθεσιμότητας.')
    if any(int(p['period'])<1 or int(p['period'])>data.schedule_frame.periods_per_day for p in tables.get('periods',[])):
        raise ValueError('Το XML έχει περιόδους εκτός του σταθερού ωραρίου του app.')
    for row in tables.get('days',[]):
        n=int(row['day'])-(1 if 'daynumbering1' in options else 0)
        if not 0<=n<5 or DAYS[n] not in data.schedule_frame.days:raise ValueError('Ημέρα XML εκτός του ωραρίου του app.')
    errors=[];mapping={};decisions=[];incoming={};used={}
    for kind,table in TABLES.items():
        current=getattr(data,kind);byid={v.id:v for v in current};mapping[kind]={};used[kind]=set();incoming[kind]=[]
        for row in tables.get(table,[]):
            eid=row.get('id','');name=row.get('name','').strip()
            if not eid or not name:raise ValueError('Λείπει ID ή όνομα στον πίνακα '+table)
            matches=[v for v in current if v.name.strip().casefold()==name.casefold()]
            manual=payload.get('mapping',{}).get(kind,{}).get(eid)
            target=manual or (eid if eid in byid else matches[0].id if len(matches)==1 else '')
            ambiguous=not manual and eid not in byid and len(matches)>1
            if ambiguous:errors.append('Αμφίσημο όνομα '+kind+': '+name+'. Δώσε ρητή αντιστοίχιση ID.')
            if manual and manual not in byid:raise ValueError('Η χειροκίνητη αντιστοίχιση δεν αναφέρεται σε υπάρχον ID: '+manual)
            target=target or 'ASC_'+hashlib.sha256((kind+'|'+eid).encode()).hexdigest()[:18]
            if target in used[kind]:raise ValueError('Πολλαπλές γραμμές XML αντιστοιχούν στο ίδιο '+kind+' ID: '+target)
            used[kind].add(target);mapping[kind][eid]=target
            values=byid[target].model_dump(mode='json') if target in byid else {'id':target,'name':name}
            values['name']=name
            if kind=='sections':values.setdefault('grade',row.get('grade') or name[:1])
            if kind=='rooms' and row.get('capacity') not in (None,'','*'):values['capacity']=int(row['capacity'])
            incoming[kind].append((row,values))
            decisions.append(dict(kind=kind,external_id=eid,name=name,target_id=target,action='ambiguous' if ambiguous else 'update' if target in byid else 'create'))
    def ref(kind,value):
        if value not in mapping[kind]:raise ValueError('Άγνωστη αναφορά XML '+kind+': '+value)
        return mapping[kind][value]
    for row,values in incoming['sections']:
        if row.get('teacherid'):values['responsible_teacher_id']=ref('teachers',row['teacherid'])
    for kind,values in incoming.items():
        changes={v['id']:MODELS[kind].model_validate(v) for _,v in values}
        setattr(data,kind,[changes.pop(v.id,v) for v in getattr(data,kind)]+list(changes.values()))
    groups={}
    for row in tables.get('groups',[]):
        base=ref('sections',row['classid'])
        if row.get('entireclass')=='1':groups[row['id']]=base;continue
        name=next(s.name for s in data.sections if s.id==base)+' / '+row['name']
        manual=payload.get('mapping',{}).get('sections',{}).get('group:'+row['id'])
        matches=[s for s in data.sections if s.is_teaching_group and s.member_section_ids==[base] and s.name.casefold()==name.casefold()]
        existing=next((s for s in data.sections if s.id==manual),None) if manual else matches[0] if len(matches)==1 else None
        if manual and (existing is None or not existing.is_teaching_group):raise ValueError('Μη έγκυρη αντιστοίχιση ομάδας: '+manual)
        if len(matches)>1 and not manual:errors.append('Αμφίσημη ομάδα '+name+'. Δώσε ρητή αντιστοίχιση.')
        gid=existing.id if existing else 'ASC_GROUP_'+hashlib.sha256(row['id'].encode()).hexdigest()[:18]
        tag=row.get('divisiontag') or row.get('ascttdivision')
        values=existing.model_dump(mode='json') if existing else {}
        values.update(id=gid,name=name,grade=next(s.grade for s in data.sections if s.id==base),is_teaching_group=True,member_section_ids=[base])
        if tag and not values.get('parallel_group_id'):values['parallel_group_id']='ASC_DIV_'+base+'_'+tag
        section=Section.model_validate(values)
        decisions.append(dict(kind='sections',external_id='group:'+row['id'],name=name,target_id=gid,action='ambiguous' if len(matches)>1 and not manual else 'update' if existing else 'create'))
        data.sections=[s for s in data.sections if s.id!=gid]+[section];groups[row['id']]=gid
        if not tag:warnings.append('Η ομάδα '+row['name']+' δεν έχει divisiontag. Δεν υποτέθηκε συγχρονισμός με άλλες ομάδες.')
    requirements={};blocks=[]
    for row in tables.get('lessons',[]):
        if row.get('weeks') not in (None,'','1') or row.get('terms') not in (None,'','1'):
            raise ValueError('Δεν υποστηρίζονται πολυεβδομαδιαία μαθήματα ή εξάμηνα: '+row.get('id',''))
        teachers=[ref('teachers',v) for v in ids(row,'teacherids','teacherid')]
        if not 1<=len(teachers)<=2:raise ValueError('Το μάθημα χρειάζεται έναν ή δύο πραγματικούς εκπαιδευτικούς: '+row.get('id',''))
        classids=[ref('sections',v) for v in ids(row,'classids','classid')]
        gids=ids(row,'groupids','groupid')
        sections=[groups[v] for v in gids] if gids else classids
        if not sections:raise ValueError('Το μάθημα δεν έχει τμήμα: '+row.get('id',''))
        sections=list(dict.fromkeys(sections))
        if len(sections)>1:
            members=sorted({base for sid in sections for base in (next(s for s in data.sections if s.id==sid).member_section_ids or [sid])})
            sid='ASC_JOIN_'+hashlib.sha256(','.join(sorted(sections)).encode()).hexdigest()[:18]
            if not any(s.id==sid for s in data.sections):data.sections.append(Section(id=sid,name=' + '.join(next(s.name for s in data.sections if s.id==i) for i in sections),grade='Μικτό',is_teaching_group=True,member_section_ids=members))
        else:sid=sections[0]
        hours=float(row['periodsperweek']);duration=int(row.get('durationperiods',row.get('periodspercard','1')))
        if not hours.is_integer() or hours<1:raise ValueError('Απαιτούνται ακέραιες θετικές εβδομαδιαίες ώρες.')
        if duration not in (1,2) or (duration==2 and hours!=2):raise ValueError('Το XML ζητά πολλαπλά ή μεγαλύτερα συνεχόμενα μπλοκ που δεν μπορούν να μεταφερθούν πιστά.')
        roomids=ids(row,'classroomids','classroomid');room=None
        if len(roomids)==1:room=ref('rooms',roomids[0])
        elif roomids:warnings.append('Δεν μεταφέρεται η λίστα εναλλακτικών αιθουσών για '+row['id']+'.')
        subject=ref('subjects',row['subjectid'])
        similar=[r for r in data.teaching_requirements if (r.teacher_id,r.co_teacher_id,r.subject_id,r.section_id)==(teachers[0],teachers[1] if len(teachers)>1 else None,subject,sid)]
        rid=row['id'] if any(r.id==row['id'] for r in data.teaching_requirements) else similar[0].id if len(similar)==1 else 'ASC_REQ_'+hashlib.sha256(row['id'].encode()).hexdigest()[:18]
        req=TeachingRequirement(id=rid,teacher_id=teachers[0],co_teacher_id=teachers[1] if len(teachers)>1 else None,is_co_teaching=len(teachers)>1,subject_id=subject,section_id=sid,hours_per_week=int(hours),room_id=room)
        requirements[row['id']]=req
        if duration==2:blocks.append(TeacherConstraint(id='ASC_BLOCK_'+rid,teacher_id=req.teacher_id,subject_id=subject,section_id=sid,constraint_type='teacher_consecutive_subject',min_consecutive_periods=2))
    replacements={r.id:r for r in requirements.values()}
    if len(replacements)!=len(requirements):raise ValueError('Πολλαπλά μαθήματα αντιστοιχούν στην ίδια ανάθεση. Χρειάζεται διακριτή αντιστοίχιση.')
    data.teaching_requirements=[replacements.pop(r.id,r) for r in data.teaching_requirements]+list(replacements.values())
    newrules=list(blocks)
    for kind,rows in incoming.items():
        cls={'teachers':TeacherConstraint,'subjects':SubjectConstraint,'sections':SectionConstraint,'rooms':RoomConstraint}[kind]
        field={'teachers':'teacher_id','subjects':'subject_id','sections':'section_id','rooms':'room_id'}[kind]
        rule_type={'teachers':'unavailable','subjects':'subject_unavailable','sections':'section_unavailable','rooms':'room_unavailable'}[kind]
        for row,values in rows:
            blocked,messages=timeoff_cells(row.get('timeoff',''),data.schedule_frame);warnings+=messages
            for day,period in blocked:
                rid='ASC_OFF_'+hashlib.sha256((kind+values['id']+day.value+str(period)).encode()).hexdigest()[:18]
                newrules.append(cls(id=rid,**{field:values['id']},constraint_type=rule_type,day=day,period=period))
    changes={r.id:r for r in newrules};data.constraints=[changes.pop(r.id,r) for r in data.constraints]+list(changes.values())
    if payload.get('clear_schedule') is True:data.base_schedule=WeeklySchedule()
    if payload.get('import_schedule') is True:
        from src.services.asc_xml_schema import card_days
        entries={r.id:[] for r in requirements.values()}
        for row in tables.get('cards',[]):
            req=requirements[row['lessonid']]
            for day in card_days(row,options):
                period=int(row['period']);duration=int(row.get('durationperiods',next((l.get('durationperiods','1') for l in tables['lessons'] if l['id']==row['lessonid']),'1')))
                if day not in data.schedule_frame.days or period<1 or period+duration-1>data.schedule_frame.periods_per_day:raise ValueError('Κάρτα XML εκτός ωραρίου.')
                rooms=ids(row,'classroomids','classroomid')
                if len(rooms)>1:raise ValueError('Κάρτα με πολλαπλές αίθουσες δεν μπορεί να μεταφερθεί πιστά.')
                for p in range(period,period+duration):entries[req.id].append(ScheduleEntry(assignment_id=req.id,teacher_id=req.teacher_id,co_teacher_id=req.co_teacher_id,subject_id=req.subject_id,section_id=req.section_id,room_id=ref('rooms',rooms[0]) if rooms else req.room_id,slot=TimeSlot(day=day,period=p)))
        data.base_schedule=WeeklySchedule(scheduled_assignments=[ScheduledAssignment(requirement_id=rid,entries=rows) for rid,rows in entries.items()])
    if data.base_schedule.entries():errors+=hard_schedule_errors(data,data.base_schedule)
    data.sync_legacy_from_core()
    for table in ('lessons','cards'):
        for row in tables.get(table,[]):
            for key in ('locked','daysdefid','weeksdefid','termsdefid','capacity'):
                if row.get(key) not in (None,'','0','*'):warnings.append('Δεν μεταφέρεται '+table+'/'+row.get('id',row.get('lessonid',''))+'/'+key+'.')
    updated=deepcopy(original)
    for key in ('teachers','subjects','sections','rooms','teaching_requirements','constraints'):
        old={v['id']:v for v in original.get(key,[])}
        updated[key]=[{**old.get(v.id,{}),**v.model_dump(mode='json')} for v in getattr(data,key)]
    updated['assignments']=[v.model_dump(mode='json') for v in data.assignments]
    updated['base_schedule']=data.base_schedule.model_dump(mode='json')
    return dict(status='ok',saved=False,expected_revision=revision,file_digest=file_digest,can_apply=not errors,
        mappings=decisions,counts={k:len(v) for k,v in incoming.items()}|{'lessons':len(requirements),'cards':len(tables.get('cards',[]))},
        warnings=list(dict.fromkeys(warnings)),errors=list(dict.fromkeys(errors))),updated

def xml_import_payload(raw,*,path='school_data.json'):
    try:
        payload=json.loads(raw or '{}') if isinstance(raw,str) else raw
        store=SchoolDataStore(path);original,revision=store.read()
        preview,updated=import_preview(payload,original,revision)
        if payload.get('apply') is True:
            if payload.get('expected_revision')!=revision or payload.get('file_digest')!=preview['file_digest']:raise ValueError('Το αρχείο ή τα δεδομένα άλλαξαν. Ανανέωσε την προεπισκόπηση.')
            if not preview['can_apply']:raise ValueError('Η εισαγωγή έχει ανεπίλυτα σφάλματα και δεν αποθηκεύτηκε.')
            preview['expected_revision']=store.write(updated,revision);preview['saved']=True
        return preview
    except (ValueError,TypeError,KeyError,OSError,SchoolDataError) as exc:return dict(status='error',saved=False,can_apply=False,errors=[str(exc)])
