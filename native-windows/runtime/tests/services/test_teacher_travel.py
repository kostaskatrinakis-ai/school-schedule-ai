"""Explicit journeys protect time but never manufacture teaching hours."""
import pytest
from ortools.sat.python import cp_model
from src.data_models import SchoolScheduleInput, TeacherConstraint
from src.domain.external_school import TeacherTravel
from src.services.external_school_calendar import external_input_errors, external_overview, external_schedule_errors
from src.services.external_school_service import apply_external_action, external_school_command
from src.services.schedule_quality import hard_schedule_errors, schedule_quality
from tests.services.test_external_school import school, external, solve


def travel(data, periods=(2,), day='Monday', teacher='T', rid='TR'):
    data.teacher_travel.append(TeacherTravel(id=rid,teacher_id=teacher,day=day,periods=list(periods)))


def test_manual_travel_protects_slot_and_is_not_teaching_or_avoidable_gap():
    data=school(); travel(data)
    data.constraints=[TeacherConstraint(id='ONLY',teacher_id='T',constraint_type='unavailable',day='Monday',periods=[4,5,6,7],is_hard=True),
        TeacherConstraint(id='GAPS',teacher_id='T',constraint_type='teacher_max_gaps',desired_gaps=0,is_hard=True)]
    result=solve(data)
    assert sorted(e.slot.period for e in result.entries())==[1,3]
    assert len(result.entries())==2 and data.teachers[0].max_weekly_hours==2
    row=external_overview(data,schedule=result)['teachers'][0]
    assert (row['local_hours'],row['external_hours'],row['total_hours'])==(2,0,2)
    assert row['days'][0]['manual_travel_periods']==[2]
    assert row['days'][0]['travel_periods']==[2] and row['days'][0]['gaps']==[]
    assert schedule_quality(data,result)['teacher_gap_periods']==0
    assert not hard_schedule_errors(data,result)
    result.entries()[0].slot.period=2
    assert external_schedule_errors(data,result) and hard_schedule_errors(data,result)


def test_manual_travel_only_counts_inside_real_teaching_span_in_reports_and_cp():
    from src.solvers.external_school_constraints import add_external_occupancy,add_teacher_transit
    from src.solvers.emergency_teacher_gaps import teacher_gap_objectives
    data=school(); travel(data,[1,3,6])
    data.assignments[0].schedule_entries=[{'day':'Monday','period':p} for p in [2,4]]
    data.sync_core_from_legacy()
    row=external_overview(data)['teachers'][0]['days'][0]
    assert row['reserved_travel_periods']==[1,3,6]
    assert row['manual_travel_periods']==[1,3,6]
    assert row['travel_periods']==[3] and row['teaching_hours']==2 and row['gaps']==[]
    model=cp_model.CpModel()
    working=add_external_occupancy(model,data,{('T',0,p):int(p in [1,3]) for p in range(7)})
    transit=add_teacher_transit(model,data,working)
    gap=teacher_gap_objectives(model,data.teachers,working,0,7,transit)
    solver=cp_model.CpSolver();solver.parameters.num_search_workers=1
    assert solver.Solve(model)==cp_model.OPTIMAL
    assert solver.Value(gap.total)==0
    assert {p+1 for (tid,di,p),v in transit.items() if solver.Value(v)}=={3}


def test_manual_and_automatic_travel_union_without_double_subtraction():
    data=school();external(data,periods=[4],travel=1);travel(data,[3,6])
    data.assignments[0].schedule_entries=[{'day':'Monday','period':p} for p in [1,2]];data.sync_core_from_legacy()
    row=external_overview(data)['teachers'][0]['days'][0]
    assert row['reserved_travel_periods']==[3,5,6]
    assert row['travel_periods']==[3] and row['gaps']==[] and row['teaching_hours']==3


@pytest.mark.parametrize('kind', ['teacher','day','frame','duplicate','external','unknown_all_day'])
def test_manual_travel_validation_rejects_invalid_or_overlapping_input(kind):
    data=school();travel(data)
    if kind=='teacher': data.teacher_travel[0].teacher_id='missing'
    elif kind=='day': data.teacher_travel[0].day=__import__('src.domain.enums',fromlist=['Day']).Day.TUESDAY
    elif kind=='frame': data.teacher_travel[0].periods=[8]
    elif kind=='duplicate': travel(data,rid='TR2')
    elif kind=='external': external(data,periods=[2],travel=0)
    else: external(data,periods=[],travel=0,all_day=True,teaching_hours_known=False)
    assert external_input_errors(data)


def test_manual_travel_crud_roundtrip_grid_preservation_and_fingerprints():
    from tests.services.test_emergency_day_repair import MemoryManager
    from src.services.timetable_agent_control import set_availability_grid_payload
    from src.services.solver_continuation import input_fingerprint
    from src.services.emergency_occurrences import source_digest
    from src.solvers.fet_capabilities import fet_capabilities
    data=school();old=(input_fingerprint(data),source_digest(data))
    manager=MemoryManager(data)
    saved=external_school_command('save-teacher-travel',{'travel':{'id':'TR','teacher_id':'T','day':'Monday','periods':[2]}},state_manager=manager)
    assert saved['saved']
    restored=SchoolScheduleInput.model_validate_json(manager.data.model_dump_json())
    assert restored.teacher_travel[0].periods==[2]
    assert old!=(input_fingerprint(restored),source_digest(restored))
    assert not fet_capabilities(restored,probe=False)['supported']
    assert set_availability_grid_payload({'scope':'teacher','target_id':'T','grid':{},'clear':True},state_manager=manager)['status']=='ok'
    assert len(manager.data.teacher_travel)==1
    deleted=external_school_command('delete-teacher-travel',{'id':'TR'},state_manager=manager)
    assert deleted['saved'] and manager.data.teacher_travel==[]


@pytest.mark.parametrize('partial',[False,True])
def test_emergency_preserves_manual_travel_and_other_weekdays(partial):
    from tests.services.test_emergency_day_repair import fixture,MemoryManager
    from src.services.emergency_workflow import generate_emergency,checked_plan
    from src.data_models import EmergencyPlan
    data=fixture();travel(data,[1],teacher='T2')
    before=data.model_dump_json()
    request={'day':'Monday','time_budget_seconds':3,'solver_workers':1}
    request.update({'absent_teacher_periods':{'T2':[3]}} if partial else {'absent_teacher_ids':['T1']})
    response=generate_emergency(request,MemoryManager(data))
    assert response['status']=='ok',response
    plan=EmergencyPlan.model_validate(response['emergency_plan']);checked_plan(data,plan)
    own=[e for e in plan.repaired_schedule.entries() if e.teacher_id=='T2']
    assert [e.slot.period for e in own]==[2]
    assert data.model_dump_json()==before
