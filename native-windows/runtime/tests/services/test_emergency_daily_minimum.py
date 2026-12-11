"""Absences change only that day's actual pupil minimum, never normal rules."""
import copy
from src.data_models import SchoolScheduleInput, ScheduleEntry
from src.services.emergency_occurrences import schedule_of, snapshot_occurrences
from src.services.emergency_pupil_coverage import build_pupil_coverage, emergency_minimum_overrides
from src.services.emergency_validation import validate_day_candidate
from src.services.emergency_workflow import generate_emergency, accept_emergency


class MemoryManager:
    def __init__(self,data): self.data=data;self.saves=0
    def save_data(self,data): self.data=data.model_copy(deep=True);self.saves+=1
    def load_data(self): return self.data.model_copy(deep=True)


def fixture(split=False, support=False):
    reqs=[];entries=[]
    sections=[dict(id='A',name='Α1',grade='Α',count=25)]
    if split:
        for gid,name,count in [('GA','Α1 Α',13),('GB','Α1 Β',12)]:
            sections.append(dict(id=gid,name=name,grade='Α',count=count,is_teaching_group=True,
                member_section_ids=['A'],member_student_counts={'A':count},parallel_group_id='STEM',
                group_subject_ids=['IT','TECH'],rotation=dict(primary_subject_id='IT',subject_hours={'IT':1,'TECH':1},separate_primary_hours=True)))
        for p in range(1,5):
            reqs.append(dict(id=f'C{p}',teacher_id='T0',subject_id='SH',section_id='A',hours_per_week=2,room_id='R1'))
            for day in ['Monday','Tuesday']:
                entries.append(ScheduleEntry(assignment_id=f'C{p}',teacher_id='T0',subject_id='SH',section_id='A',room_id='R1',slot=dict(day=day,period=p)))
        for day,rows in [('Monday',[('GA','IT','T1'),('GB','TECH','T2')]),('Tuesday',[('GA','TECH','T2'),('GB','IT','T1')])]:
            for gid,subject,teacher in rows:
                rid=gid+subject;room='R1' if gid=='GA' else 'R2'
                reqs.append(dict(id=rid,teacher_id=teacher,subject_id=subject,section_id=gid,hours_per_week=1,room_id=room))
                entries.append(ScheduleEntry(assignment_id=rid,teacher_id=teacher,subject_id=subject,section_id=gid,room_id=room,slot=dict(day=day,period=5)))
    else:
        for p in range(1,6):
            teacher='T1' if p in [1,3] else 'T2';rid=f'C{p}'
            reqs.append(dict(id=rid,teacher_id=teacher,co_teacher_id='EAE' if support else None,
                is_co_teaching=support,subject_id='SH',section_id='A',hours_per_week=2,room_id='R1'))
            for day in ['Monday','Tuesday']:
                entries.append(ScheduleEntry(assignment_id=rid,teacher_id=teacher,co_teacher_id='EAE' if support else None,subject_id='SH',section_id='A',room_id='R1',slot=dict(day=day,period=p)))
    d=SchoolScheduleInput.model_validate(dict(schedule_frame=dict(days=['Monday','Tuesday'],periods_per_day=7),
        teachers=[dict(id=t,name=t,max_hours_per_week=30) for t in ['T0','T1','T2','EAE']],
        subjects=[dict(id=s,name=s) for s in ['SH','IT','TECH']],sections=sections,
        rooms=[dict(id=r,name=r,capacity=25) for r in ['R1','R2']],teaching_requirements=reqs,
        constraints=[dict(id='MIN5',scope='global',constraint_type='school_early_finish',max_period=6,min_days=1,min_daily_periods=5,is_hard=True)],
        solver_rules=dict(solver_workers=1,solver_time_budget_seconds=2,enforce_max_continuous=False,enforce_teacher_daily_presence=False,enforce_different_days_for_short_subjects=False),
        base_schedule=schedule_of(entries).model_dump(mode='json')))
    d.sync_legacy_from_core();return d


def generate(manager, absent=(), closed=()):
    return generate_emergency(dict(day='Monday',absent_teacher_ids=list(absent),unavailable_room_ids=list(closed),time_budget_seconds=2),manager)


def unfilled_home_economics_fixture():
    sections = [
        dict(id='B', name='Β1', grade='Β', count=24),
        dict(id='GA', name='Β1 Οικιακή', grade='Β', count=12, is_teaching_group=True,
             member_section_ids=['B'], member_student_counts={'B': 12}, parallel_group_id='ROT',
             group_subject_ids=['IT', 'HOME'],
             rotation=dict(primary_subject_id='IT', subject_hours={'IT': 1, 'HOME': 1}, separate_primary_hours=True)),
        dict(id='GB', name='Β1 Πληροφορική', grade='Β', count=12, is_teaching_group=True,
             member_section_ids=['B'], member_student_counts={'B': 12}, parallel_group_id='ROT',
             group_subject_ids=['IT', 'HOME'],
             rotation=dict(primary_subject_id='IT', subject_hours={'IT': 1, 'HOME': 1}, separate_primary_hours=True)),
    ] + [dict(id=f'X{i}', name=f'Τμήμα απουσίας {i}', grade='Α', count=10) for i in range(1, 4)]
    reqs = [dict(id=f'Q{period}', teacher_id='T0', subject_id='SH', section_id='B', hours_per_week=1, room_id='RB')
            for period in range(1, 4)]
    reqs.append(dict(id='ICT', teacher_id='TICT', subject_id='IT', section_id='GB', hours_per_week=1, room_id='RGB'))
    reqs.extend(dict(id=f'ABS{i}', teacher_id=f'ABSENT{i}', subject_id='SH', section_id=f'X{i}',
                     hours_per_week=1, room_id=f'RX{i}') for i in range(1, 4))
    entries = [ScheduleEntry(assignment_id=f'Q{period}', teacher_id='T0', subject_id='SH',
                             section_id='B', room_id='RB', slot=dict(day='Monday', period=period))
               for period in range(1, 4)]
    entries.append(ScheduleEntry(assignment_id='ICT', teacher_id='TICT', subject_id='IT',
                                 section_id='GB', room_id='RGB', slot=dict(day='Monday', period=4)))
    entries.extend(ScheduleEntry(assignment_id=f'ABS{i}', teacher_id=f'ABSENT{i}', subject_id='SH',
                                 section_id=f'X{i}', room_id=f'RX{i}', slot=dict(day='Monday', period=i))
                   for i in range(1, 4))
    data = SchoolScheduleInput.model_validate(dict(
        schedule_frame=dict(days=['Monday'], periods_per_day=7),
        teachers=[dict(id=teacher, name=teacher, max_hours_per_week=30)
                  for teacher in ['T0', 'TICT', 'THOME', 'TIT2', 'THOME2', 'ABSENT1', 'ABSENT2', 'ABSENT3']],
        subjects=[dict(id='SH', name='Κοινό'), dict(id='IT', name='Πληροφορική'),
                  dict(id='HOME', name='Οικιακή Οικονομία')],
        sections=sections,
        rooms=[dict(id='RB', name='Β1', capacity=24),
               dict(id='RGA', name='Οικιακή', capacity=12),
               dict(id='RGB', name='Πληροφορική', capacity=12)]
              + [dict(id=f'RX{i}', name=f'Αίθουσα {i}', capacity=10) for i in range(1, 4)],
        teaching_requirements=reqs,
        constraints=[dict(id='MIN5', scope='global', constraint_type='school_early_finish',
                          max_period=7, min_days=1, min_daily_periods=5, is_hard=True)],
        solver_rules=dict(solver_workers=1, solver_time_budget_seconds=2,
                          enforce_max_continuous=False, enforce_teacher_daily_presence=False,
                          enforce_different_days_for_short_subjects=False),
        base_schedule=schedule_of(entries).model_dump(mode='json')))
    data.sync_legacy_from_core()
    return data


def fully_staff_home_economics(data):
    raw = data.model_dump(mode='json')
    raw.pop('assignments', None)
    additions = [
        ('GA_HOME', 'THOME', 'HOME', 'GA', 'RGA', 4),
        ('GA_IT', 'TIT2', 'IT', 'GA', 'RGA', 5),
        ('GB_HOME', 'THOME2', 'HOME', 'GB', 'RGB', 5),
    ]
    for rid, teacher, subject, section, room, period in additions:
        raw['teaching_requirements'].append(dict(id=rid, teacher_id=teacher, subject_id=subject,
                                                 section_id=section, hours_per_week=1, room_id=room))
        raw['base_schedule']['scheduled_assignments'].append(dict(requirement_id=rid, entries=[dict(
            assignment_id=rid, teacher_id=teacher, subject_id=subject, section_id=section,
            room_id=room, slot=dict(day='Monday', period=period))]))
    result = SchoolScheduleInput.model_validate(raw)
    result.sync_legacy_from_core()
    return result


def test_two_cancelled_lessons_allow_three_hour_day_with_no_gaps_and_verified_save():
    manager=MemoryManager(fixture());before=manager.data.model_dump(mode='json')
    result=generate(manager,['T1']);assert result['status']=='ok',result
    plan=result['emergency_plan'];rows=plan['repaired_schedule']['scheduled_assignments']
    assert sorted(e['slot']['period'] for r in rows for e in r['entries'])==[1,2,3]
    assert plan['validation']['daily_minimum_adjustments'][0]['effective_minimum']==3
    assert any('από 5 σε 3' in w for w in result['warnings'])
    assert manager.data.model_dump(mode='json')==before and manager.saves==0
    accepted=accept_emergency(dict(emergency_plan=plan),manager)
    assert accepted['saved'],accepted
    assert manager.data.base_schedule.model_dump(mode='json')==before['base_schedule']
    assert manager.data.constraints[0].min_daily_periods==5


def test_partial_rotation_adapts_only_absent_teachers_group_and_ends_at_actual_fifth():
    manager=MemoryManager(fixture(split=True));result=generate(manager,['T1'])
    assert result['status']=='ok',result
    plan=result['emergency_plan'];changes=plan['validation']['daily_minimum_adjustments']
    assert [(r['name'],r['effective_minimum']) for r in changes]==[('Α1 Α',4)]
    last=[e for r in plan['repaired_schedule']['scheduled_assignments'] for e in r['entries'] if e['section_id']=='GB']
    assert len(last)==1 and last[0]['slot']['period']==5
    assert all(r['violation_units']==0 for r in plan['validation']['rules'] if r['is_hard'])


def test_lost_eae_does_not_lower_pupil_minimum_or_cancel_primary_lessons():
    result=generate(MemoryManager(fixture(support=True)),['EAE']);assert result['status']=='ok',result
    plan=result['emergency_plan']
    assert not plan['validation']['daily_minimum_adjustments']
    assert sum(len(r['entries']) for r in plan['repaired_schedule']['scheduled_assignments'])==5


def test_complete_cancelled_rotation_adapts_all_pupils_with_another_declared_partition():
    raw=fixture(split=True).model_dump(mode='json');raw.pop('assignments',None)
    language_groups=[dict(id=gid,name=name,grade='Α',count=count,is_teaching_group=True,
        member_section_ids=['A'],member_student_counts={'A':count},parallel_group_id='LANG')
        for gid,name,count in [('LA','Α1 Γαλλικά',13),('LB','Α1 Γερμανικά',12)]]
    raw['sections'][1:1]=language_groups
    manager=MemoryManager(SchoolScheduleInput.model_validate(raw))
    result=generate(manager,['T1','T2']);assert result['status']=='ok',result
    plan=result['emergency_plan']
    adjustments=plan['validation']['daily_minimum_adjustments']
    assert {r['cohort_id'] for r in adjustments}=={'A:LANG:LA','A:LANG:LB'}
    assert {r['effective_minimum'] for r in adjustments}=={4}
    assert sorted(e['slot']['period'] for r in plan['repaired_schedule']['scheduled_assignments'] for e in r['entries'])==[1,2,3,4]
    assert all(r['violation_units']==0 for r in plan['validation']['rules'] if r['is_hard'])
    assert manager.saves==0 and manager.data.constraints[0].min_daily_periods==5


def test_all_cancelled_selected_day_permits_zero_without_inventing_instruction():
    manager=MemoryManager(fixture());result=generate(manager,closed=['R1'])
    assert result['status']=='ok',result
    assert result['emergency_plan']['repaired_schedule']['scheduled_assignments']==[]
    assert result['emergency_plan']['validation']['daily_minimum_adjustments'][0]['effective_minimum']==0
    assert len(manager.data.base_schedule.entries())==10


def test_no_cancelled_lesson_keeps_five_hour_minimum():
    result=generate(MemoryManager(fixture()))
    assert result['status']=='ok',result
    assert not result['emergency_plan']['validation']['daily_minimum_adjustments']


def test_absence_never_lowers_fixed_other_day_minimum():
    d=fixture();raw=d.model_dump(mode='json');raw.pop('assignments',None)
    for row in raw['base_schedule']['scheduled_assignments']:
        row['entries']=[e for e in row['entries'] if not(e['slot']['day']=='Tuesday' and e['slot']['period']==5)]
    manager=MemoryManager(SchoolScheduleInput.model_validate(raw));result=generate(manager,['T1'])
    assert result['solver_status']=='INFEASIBLE',result
    assert any('Τρίτη' in e for e in result['errors'])
    assert manager.saves==0


def test_three_absences_keep_ict_and_allow_unfilled_home_group_to_leave_after_third_hour():
    manager = MemoryManager(unfilled_home_economics_fixture())
    result = generate(manager, ['ABSENT1', 'ABSENT2', 'ABSENT3'])
    assert result['status'] == 'ok', result
    plan = result['emergency_plan']
    entries = [entry for assignment in plan['repaired_schedule']['scheduled_assignments']
               for entry in assignment['entries']]
    assert sorted(entry['slot']['period'] for entry in entries if entry['section_id'] == 'B') == [1, 2, 3]
    assert [(entry['subject_id'], entry['slot']['period']) for entry in entries if entry['section_id'] == 'GB'] == [('IT', 4)]
    assert not [entry for entry in entries if entry['section_id'] == 'GA']
    by_cohort = {row['cohort_id']: row for row in plan['validation']['daily_minimum_adjustments']
                 if row['cohort_id'].startswith('B:ROT:')}
    assert by_cohort['B:ROT:GA']['effective_minimum'] == 3
    assert by_cohort['B:ROT:GB']['effective_minimum'] == 4
    assert all('unfilled_complementary_staffing' in row['reasons'] for row in by_cohort.values())
    assert any('Β1 Οικιακή' in warning and 'σε 3 ώρες' in warning for warning in result['warnings'])
    assert all(row['violation_units'] == 0 for row in plan['validation']['rules'] if row['is_hard'])
    assert manager.saves == 0


def test_unfilled_home_minimum_adapter_counts_each_actual_cohort_without_solving():
    absent = ['ABSENT1', 'ABSENT2', 'ABSENT3']
    data = unfilled_home_economics_fixture()
    snapshot = snapshot_occurrences(data, 'Monday', absent, [])
    coverage = build_pupil_coverage(data, snapshot.surviving, snapshot.bundles)
    overrides, adjustments = emergency_minimum_overrides(data, snapshot, coverage)
    assert overrides['MIN5', 'B:ROT:GA', 'Monday'] == 3
    assert overrides['MIN5', 'B:ROT:GB', 'Monday'] == 4
    assert {row['effective_minimum'] for row in adjustments
            if row['cohort_id'].startswith('B:ROT:')} == {3, 4}

    staffed = fully_staff_home_economics(data)
    staffed_snapshot = snapshot_occurrences(staffed, 'Monday', absent, [])
    staffed_coverage = build_pupil_coverage(staffed, staffed_snapshot.surviving, staffed_snapshot.bundles)
    staffed_overrides, staffed_adjustments = emergency_minimum_overrides(
        staffed, staffed_snapshot, staffed_coverage)
    assert ('MIN5', 'B:ROT:GA', 'Monday') not in staffed_overrides
    assert not [row for row in staffed_adjustments if row['cohort_id'].startswith('B:ROT:')]


def test_staffing_home_economics_restores_normal_minimum_for_both_groups():
    manager = MemoryManager(fully_staff_home_economics(unfilled_home_economics_fixture()))
    result = generate(manager, ['ABSENT1', 'ABSENT2', 'ABSENT3'])
    assert result['status'] == 'ok', result
    b_adjustments = [row for row in result['emergency_plan']['validation']['daily_minimum_adjustments']
                     if row['cohort_id'].startswith('B:ROT:')]
    assert not b_adjustments
    entries = [entry for assignment in result['emergency_plan']['repaired_schedule']['scheduled_assignments']
               for entry in assignment['entries']]
    assert {entry['slot']['period'] for entry in entries if entry['section_id'] in ['GA', 'GB']} == {4, 5}


def test_selected_day_uses_its_own_pupil_family_when_other_day_has_a_different_partition():
    groups = [
        dict(id=gid, name=gid, grade='Α', count=12, is_teaching_group=True,
             member_section_ids=['A'], member_student_counts={'A': 12}, parallel_group_id=family,
             group_subject_ids=[subject])
        for gid, family, subject in [('SA', 'STEM', 'IT'), ('SB', 'STEM', 'IT'),
                                     ('LA', 'LANG', 'FR'), ('LB', 'LANG', 'DE')]
    ]
    reqs = [dict(id=f'Q{period}', teacher_id='T0', subject_id='SH', section_id='A',
                 hours_per_week=2, room_id='R') for period in range(1, 4)]
    reqs += [
        dict(id='STEM_ONE', teacher_id='T1', subject_id='IT', section_id='SB', hours_per_week=1, room_id='RS'),
        dict(id='LANG_ONE', teacher_id='T2', subject_id='FR', section_id='LA', hours_per_week=1, room_id='RL'),
    ]
    entries = []
    for day in ['Monday', 'Tuesday']:
        entries.extend(ScheduleEntry(assignment_id=f'Q{period}', teacher_id='T0', subject_id='SH',
                                     section_id='A', room_id='R', slot=dict(day=day, period=period))
                       for period in range(1, 4))
    entries += [
        ScheduleEntry(assignment_id='STEM_ONE', teacher_id='T1', subject_id='IT', section_id='SB',
                      room_id='RS', slot=dict(day='Monday', period=4)),
        ScheduleEntry(assignment_id='LANG_ONE', teacher_id='T2', subject_id='FR', section_id='LA',
                      room_id='RL', slot=dict(day='Tuesday', period=4)),
    ]
    data = SchoolScheduleInput.model_validate(dict(
        schedule_frame=dict(days=['Monday', 'Tuesday'], periods_per_day=7),
        teachers=[dict(id=teacher, name=teacher, max_hours_per_week=30) for teacher in ['T0', 'T1', 'T2']],
        subjects=[dict(id=subject, name=subject) for subject in ['SH', 'IT', 'FR', 'DE']],
        sections=[dict(id='A', name='Α1', grade='Α', count=24)] + groups,
        rooms=[dict(id='R', name='Α1', capacity=24), dict(id='RS', name='STEM', capacity=12),
               dict(id='RL', name='Γλώσσες', capacity=12)],
        teaching_requirements=reqs,
        solver_rules=dict(enforce_max_continuous=False, enforce_teacher_daily_presence=False,
                          enforce_different_days_for_short_subjects=False),
        base_schedule=schedule_of(entries).model_dump(mode='json')))
    data.sync_legacy_from_core()
    monday = schedule_of([entry.model_copy(deep=True) for entry in entries if entry.slot.day.value == 'Monday'])
    audit = validate_day_candidate(data, 'Monday', [], [], monday)
    assert not audit['errors'], audit
