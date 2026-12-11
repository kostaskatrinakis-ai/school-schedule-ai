"""Independent synthetic schools; no dependency on any installed school data."""
from collections import Counter
from src.data_models import SchoolScheduleInput
from src.domain.scheduling import ScheduleEntry
from src.services.emergency_occurrences import schedule_of

DAYS=['Monday','Tuesday','Wednesday','Thursday','Friday']


def rectangular(name, classes, periods, co_teaching):
    teacher_count=(classes*periods+3)//4
    teachers=[dict(id=f'T{i}',name=f'Εκπαιδευτικός {i+1}') for i in range(teacher_count)]
    if co_teaching:teachers += [dict(id=f'C{c}',name=f'Συνδιδάσκων {c+1}') for c in range(classes)]
    requirements=[];entries=[]
    for c in range(classes):
        for p in range(periods):
            req=dict(id=f'Q{c}_{p}',teacher_id=f'T{(c*periods+p)//4}',subject_id=f'S{p}',section_id=f'B{c}',room_id=f'R{c}',hours_per_week=5,
                co_teacher_id=f'C{c}' if co_teaching and p in [1,periods-1] else None,is_co_teaching=co_teaching and p in [1,periods-1])
            requirements.append(req)
            for di,day in enumerate(DAYS):
                entries.append(ScheduleEntry(assignment_id=req['id'],teacher_id=req['teacher_id'],subject_id=req['subject_id'],section_id=req['section_id'],room_id=req['room_id'],co_teacher_id=req['co_teacher_id'],slot=dict(day=day,period=(p+di)%periods+1)))
    data=SchoolScheduleInput.model_validate(dict(school_name=name,schedule_frame=dict(days=DAYS,periods_per_day=periods),teachers=teachers,
        sections=[dict(id=f'B{c}',name=f'Τμήμα {c+1}',grade='A',count=16+c) for c in range(classes)],
        subjects=[dict(id=f'S{p}',name=f'Μάθημα {p+1}') for p in range(periods)],
        rooms=[dict(id=f'R{c}',name=f'Αίθουσα {c+1}',capacity=30) for c in range(classes)],
        teaching_requirements=requirements,
        constraints=[dict(id='MAX_DAILY',scope='teacher',constraint_type='max_daily_hours',teacher_id='T0',max_hours=periods,is_hard=True)],
        solver_rules=dict(enforce_teacher_daily_presence=False,enforce_max_continuous=False,enforce_different_days_for_short_subjects=False,solver_workers=1)))
    data.base_schedule=schedule_of(entries);data.sync_legacy_from_core()
    loads=Counter(t for e in data.base_schedule.entries() for t in [e.teacher_id,e.co_teacher_id] if t)
    assert all(loads[t.id] <= t.max_weekly_hours for t in data.teachers)
    return data


def mixed(name,periods,count):
    from tests.services.test_emergency_absent_sections import mixed_fixture
    data=mixed_fixture();data.school_name=name
    originals=[e.model_copy(deep=True) for e in data.base_schedule.entries() if e.slot.day.value=='Monday']
    data.schedule_frame=SchoolScheduleInput.model_validate(dict(schedule_frame=dict(days=DAYS,periods_per_day=periods))).schedule_frame
    for section in data.sections:
        if not section.is_teaching_group:section.count=count
        else:
            part=count//2 if section.id=='FR' else count-count//2
            section.count=2*part;section.member_student_counts={'A':part,'B':part}
    for room in data.rooms:room.capacity=2*count
    entries=[]
    for day in data.schedule_frame.days:
        for e in originals:
            new=e.model_copy(deep=True);new.slot.day=day
            new.slot.period={1:1,2:periods-1,3:periods}[e.slot.period]
            entries.append(new)
    for req in data.teaching_requirements:req.hours_per_week=5
    data.solver_rules.enforce_max_continuous=False
    data.solver_rules.enforce_teacher_daily_presence=False
    data.solver_rules.enforce_different_days_for_short_subjects=False
    data.base_schedule=schedule_of(entries);data.sync_legacy_from_core()
    return data


def schools():
    for name,classes,periods,co in [('single-5',1,5,False),('small-6-cover',2,6,True),('medium-7-cover',3,7,True),('dense-7',4,7,False),('large-7-cover',6,7,True)]:
        yield name,rectangular(name,classes,periods,co)
    for name,periods,count in [('mixed-5-18',5,18),('mixed-7-29',7,29)]:
        yield name,mixed(name,periods,count)


def scenarios(data):
    result=[];teachers=[t.id for t in data.teachers if not t.id.startswith('C') and t.id!='EAE']
    sections=[s.id for s in data.sections if not s.is_teaching_group];rooms=[r.id for r in data.rooms]
    n=data.schedule_frame.periods_per_day
    def add(day,label,**values):
        result.append(dict(id=day+'-'+label,payload=dict(day=day,allow_day_extension=True,solver_workers=1,time_budget_seconds=8,random_seed=37,**values)))
    for day in DAYS:
        add(day,'baseline')
        for i,teacher in enumerate(teachers):
            add(day,f'teacher-{i}-full',absent_teacher_ids=[teacher])
            add(day,f'teacher-{i}-late',absent_teacher_periods={teacher:[n-1,n]})
        for si,section in enumerate(sections):
            for hour in range(1,n+1):
                focus=teachers[(si+hour)%len(teachers)]
                full=[t for t in teachers if t!=focus][:(3 if hour%2 else 4)]
                add(day,f'class-{si}-hour-{hour}-combined',absent_teacher_ids=full,
                    absent_teacher_periods={focus:[hour]},absent_section_ids=[section],
                    unavailable_room_ids=[rooms[(si+1)%len(rooms)]])
        add(day,'all-classes-absent',absent_section_ids=sections)
    return result
