"""Aggregate partitions are safe for every possible composition, without a roster."""
import pytest
from src.data_models import SchoolScheduleInput
from src.domain.scheduling import ScheduleEntry
from src.services.emergency_occurrences import schedule_of
from src.services.emergency_relaxation import relaxation_proposal
from src.services.emergency_workflow import generate_emergency
from tests.services.test_emergency_day_repair import MemoryManager

DAYS=['Monday','Tuesday','Wednesday','Thursday','Friday']


def two_partitions(count,periods):
    groups=[];requirements=[];entries=[]
    for family,sizes,period in [('LANG',[count//2,count-count//2],1),('LAB',[count//3,count-count//3],periods)]:
        for i,size in enumerate(sizes):
            key=family+str(i)
            groups.append(dict(id=key,name=key,grade='A',count=size,is_teaching_group=True,
                member_section_ids=['BASE'],member_student_counts={'BASE':size},parallel_group_id=family))
            requirements.append(dict(id='Q'+key,teacher_id='T'+key,subject_id='S',section_id=key,hours_per_week=5,room_id='R'+str(i)))
            for day in DAYS:
                entries.append(ScheduleEntry(assignment_id='Q'+key,teacher_id='T'+key,subject_id='S',section_id=key,room_id='R'+str(i),slot=dict(day=day,period=period)))
    data=SchoolScheduleInput.model_validate(dict(school_name=f'Partitions {count} {periods}',schedule_frame=dict(days=DAYS,periods_per_day=periods),
        teachers=[dict(id='T'+g['id'],name='Εκπαιδευτικός '+g['id']) for g in groups],subjects=[dict(id='S',name='Μάθημα')],
        sections=[dict(id='BASE',name='Ανεξάρτητο τμήμα',grade='A',count=count)]+groups,
        rooms=[dict(id='R'+str(i),name='Αίθουσα '+str(i),capacity=count) for i in range(2)],
        teaching_requirements=requirements,constraints=[dict(id='FIRST',scope='teacher',constraint_type='teacher_start_period',teacher_id='TLANG0',period=1,is_hard=True)],
        solver_rules=dict(enforce_teacher_daily_presence=False,enforce_max_continuous=False,enforce_different_days_for_short_subjects=False)))
    data.base_schedule=schedule_of(entries);data.sync_legacy_from_core();return data


@pytest.mark.parametrize('day',DAYS)
@pytest.mark.parametrize('count',[18,23,31])
@pytest.mark.parametrize('periods',[5,6,7])
def test_two_partial_families_use_all_possible_paths_without_a_roster(day,count,periods):
    data=two_partitions(count,periods);manager=MemoryManager(data)
    before=data.model_dump_json()
    request=dict(day=day,absent_teacher_ids=['TLANG1','TLAB1'],allow_day_extension=True,time_budget_seconds=3,solver_workers=1)
    result=generate_emergency(request,manager)
    assert result['status']=='ok',result
    plan=result['emergency_plan']
    assert plan['validation']['conservative_pupil_paths']
    entries=[e for r in plan['repaired_schedule']['scheduled_assignments'] for e in r['entries']]
    assert len(entries)==2
    by_group={e['section_id']:e['slot']['period'] for e in entries}
    assert len(set(by_group.values()))==2  # Potentially shared pupils never overlap.
    assert set(by_group.values()) <= set(range(1,periods+1))
    assert data.model_dump_json()==before
    # Exhaust EVERY feasible 2x2 intersection table. No production cohort helper.
    a,b=count//2,count//3
    for shared in range(max(0,a+b-count),min(a,b)+1):
        lang=set(range(a))
        lab=set(range(shared))|set(range(a,a+b-shared))
        pupil_periods=[{by_group[g] for g,members in [('LANG0',lang),('LAB0',lab)] if pupil in members} for pupil in range(count)]
        for hour in range(1,max(by_group.values())+1):
            for kind in ['gap_before_lesson','early_finish']:
                actual=sum(hour not in ps and ((hour>max(ps,default=0))==(kind=='early_finish')) for ps in pupil_periods)
                reports=[g for g in plan['supervision_gaps'] if g['period']==hour and g['kind']==kind]
                assert actual<=sum(g['student_count'] for g in reports)
                assert all(g['student_count']<=count for g in reports)
                assert all(g.get('conservative') for g in reports)
    assert all(not s.member_student_numbers for s in data.sections)


def test_conservative_rejection_does_not_claim_every_actual_composition_is_impossible():
    data=two_partitions(24,7)
    result=generate_emergency(dict(day='Monday',absent_teacher_ids=['TLANG1','TLAB1'],
        absent_teacher_periods={'TLANG0':list(range(2,8)),'TLAB0':list(range(2,8))},
        allow_day_extension=True,time_budget_seconds=3),MemoryManager(data))
    assert result['solver_status']=='INFEASIBLE'
    assert 'ασφαλής για όλους' in result['errors'][0]
    assert 'δεν αποδεικνύει' in result['errors'][0]
