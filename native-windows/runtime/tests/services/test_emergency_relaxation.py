"""School-independent exception contract: all weekdays and 5/6/7-period frames."""
from unittest.mock import patch
import pytest
from src.data_models import SchoolScheduleInput, EmergencyPlan
from src.domain.scheduling import ScheduleEntry
from src.services.emergency_occurrences import schedule_of
from src.services.emergency_workflow import generate_emergency, checked_plan, accept_emergency, refine_emergency
from tests.services.test_emergency_day_repair import MemoryManager

DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday']


def school(n, kind):
    periods = list(range(2, n+1)) if kind == 'avoid_first' else list(range(1, n+1)) if kind == 'capacity' else [n] if kind == 'room' else [1]
    rule = dict(id='POLICY', scope='teacher', teacher_id='PRIMARY', is_hard=True)
    if kind == 'avoid_first': rule.update(constraint_type='teacher_avoid_first_period')
    elif kind == 'capacity': rule.update(constraint_type='max_daily_hours', max_hours=n)
    else: rule.update(constraint_type='teacher_start_period', period=1)
    raw = dict(school_name=f'Synthetic {kind} {n}', schedule_frame=dict(days=DAYS, periods_per_day=n),
        teachers=[dict(id='PRIMARY',name='Εκπαιδευτικός δοκιμής')], subjects=[dict(id='SUBJECT',name='Μάθημα δοκιμής')],
        sections=[dict(id='CLASS',name='Τμήμα δοκιμής',grade='A',count=10+n)],
        rooms=[dict(id='ROOM',name='Αίθουσα δοκιμής',capacity=30,availability_enabled=kind=='room',
                    unavailable_slots=[dict(day=d,period=p) for d in DAYS for p in range(1,n)])],
        teaching_requirements=[dict(id='REQ',teacher_id='PRIMARY',subject_id='SUBJECT',section_id='CLASS',room_id='ROOM',hours_per_week=5*len(periods))],
        constraints=[] if kind=='room' else [rule],
        solver_rules=dict(enforce_teacher_daily_presence=False,enforce_max_continuous=False,enforce_different_days_for_short_subjects=False,solver_workers=1))
    data=SchoolScheduleInput.model_validate(raw)
    data.base_schedule=schedule_of([ScheduleEntry(assignment_id='REQ',teacher_id='PRIMARY',subject_id='SUBJECT',section_id='CLASS',room_id='ROOM',slot=dict(day=d,period=p)) for d in DAYS for p in periods])
    data.sync_legacy_from_core()
    return data


def approve(result, ids):
    import json
    proposal=result['relaxation_proposal']
    value=json.loads(proposal['retry_payload_json'])
    value['relaxation_approval']=dict(confirmed=True,source_digest=proposal['source_digest'],request_digest=proposal['request_digest'],selected_ids=ids)
    return value


@pytest.mark.parametrize('day',DAYS)
@pytest.mark.parametrize('n',[5,6,7])
@pytest.mark.parametrize('kind',['avoid_first','start_first','capacity','room'])
def test_generic_policy_retry_all_days_and_frames(day,n,kind):
    data=school(n,kind);manager=MemoryManager(data);before=data.model_dump_json()
    absent=1 if kind=='start_first' else n
    payload=dict(day=day,absent_teacher_periods={'PRIMARY':[absent]},allow_day_extension=True,time_budget_seconds=3,solver_workers=1)
    strict=generate_emergency(payload,manager)
    assert strict['solver_status']=='INFEASIBLE',strict
    assert strict['solver_execution']['cp_sat_calls']==1  # No retry before acknowledgement.
    assert 'emergency_plan' not in strict
    request=approve(strict,['room:ROOM' if kind=='room' else 'rule:POLICY'])
    retry=generate_emergency(request,manager)
    if kind=='capacity':
        # Independent pigeonhole proof: n lessons, n-1 actual available hours.
        assert retry['solver_status']=='INFEASIBLE',retry
    else:
        assert retry['status']=='ok',retry
        plan=checked_plan(data,EmergencyPlan.model_validate(retry['emergency_plan']))
        assert plan.relaxation_approval['confirmed'] is True
        assert plan.validation['exception_messages']
        assert all(e.slot.period!=absent and 1<=e.slot.period<=n for e in plan.repaired_schedule.entries())
        assert all(e.slot.day.value==day for e in plan.repaired_schedule.entries())
        assert plan.validation['other_days_fixed']
        if kind=='avoid_first':
            assert {e.slot.period for e in plan.repaired_schedule.entries()}==set(range(1,n))
            assert retry['solver_phases'][0]['name']=='minimize_approved_rule_exceptions'
        forged=plan.model_copy(deep=True);forged.relaxation_approval=None
        with pytest.raises(ValueError): checked_plan(data,forged)
    assert data.model_dump_json()==before and manager.data.model_dump_json()==before


def test_stale_or_unconfirmed_exception_is_rejected_before_solver_and_acceptance():
    data=school(7,'start_first');manager=MemoryManager(data)
    result=generate_emergency(dict(day='Monday',absent_teacher_periods={'PRIMARY':[1]},allow_day_extension=True,time_budget_seconds=3),manager)
    valid=approve(result,['rule:POLICY'])
    for key,value in [('confirmed',False),('source_digest','stale'),('request_digest','stale'),('selected_ids',['room:missing'])]:
        request={**valid,'relaxation_approval':{**valid['relaxation_approval'],key:value}}
        with patch('src.services.emergency_workflow.optimize_day_model',side_effect=AssertionError('Must not run')):
            assert generate_emergency(request,manager)['solver_status']=='INVALID_INPUT'
    changed={**valid,'absent_teacher_periods':{'PRIMARY':[1,2]}}
    assert generate_emergency(changed,manager)['solver_status']=='INVALID_INPUT'
    retry=generate_emergency(valid,manager)
    plan=EmergencyPlan.model_validate(retry['emergency_plan'])
    accepted=accept_emergency(dict(emergency_plan=plan.model_dump(mode='json')),manager)
    assert accepted['saved'] is True
    assert manager.data.constraints[0].is_hard is True
    assert manager.data.base_schedule==data.base_schedule
    assert checked_plan(manager.data,manager.data.emergency_plans[0]).relaxation_approval
    refined=refine_emergency(dict(emergency_plan=plan.model_dump(mode='json'),feedback='Νέα προσπάθεια'),manager)
    assert refined['status']=='ok',refined
    assert refined['emergency_plan']['relaxation_approval']==retry['emergency_plan']['relaxation_approval']


def test_eighth_period_is_never_an_approved_exception():
    data=school(7,'start_first');data.schedule_frame.periods_per_day=8;data.sync_legacy_from_core()
    with patch('src.services.emergency_workflow.optimize_day_model',side_effect=AssertionError('Must not run')):
        result=generate_emergency(dict(day='Monday',allow_day_extension=True),MemoryManager(data))
    assert result['solver_status']=='INVALID_INPUT'
    assert '7η' in result['errors'][0]
    assert not result.get('relaxation_proposal')


def test_general_continuity_exception_is_prioritized_and_stays_temporary():
    data=school(7,'start_first')
    entries=data.base_schedule.entries()
    extra=[e.model_copy(deep=True) for e in entries]
    for e in extra:e.slot.period=3
    data.base_schedule=schedule_of(entries+extra);data.teaching_requirements[0].hours_per_week=10
    data.solver_rules.enforce_max_continuous=True;data.solver_rules.max_continuous_hours=1
    data.sync_legacy_from_core();manager=MemoryManager(data)
    result=generate_emergency(dict(day='Monday',absent_teacher_periods={'PRIMARY':[3,4,5,6,7]},allow_day_extension=True,time_budget_seconds=3),manager)
    assert result['solver_status']=='INFEASIBLE',result
    retry=generate_emergency(approve(result,['policy:enforce_max_continuous']),manager)
    assert retry['status']=='ok',retry
    assert retry['solver_phases'][0]['name']=='minimize_approved_rule_exceptions'
    assert retry['solver_phases'][0]['objective']==100
    assert data.solver_rules.enforce_max_continuous
    plan=checked_plan(data,EmergencyPlan.model_validate(retry['emergency_plan']))
    assert plan.validation['exception_messages']
