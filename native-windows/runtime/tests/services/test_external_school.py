"""External teaching never becomes a local lesson or local workload declaration."""
from types import SimpleNamespace
import pytest
from pydantic import ValidationError
from ortools.sat.python import cp_model
from src.data_models import SchoolScheduleInput, Teacher, Subject, Section, Assignment, TeacherConstraint
from src.domain.external_school import ExternalSchool, ExternalTeaching, TeacherWorkloadTarget
from src.services.external_school_calendar import external_calendar, external_input_errors, external_overview, external_schedule_errors
from src.services.external_school_service import apply_external_action, external_school_command
from src.services.schedule_quality import hard_schedule_errors, schedule_quality
from src.services.teacher_load_balance import teacher_load_report
from src.solvers.ortools_adapter import ORToolsSolverAdapter


def school(hours=2, days=('Monday',), periods=7):
    data = SchoolScheduleInput(teachers=[Teacher(id='T', name='Εκπαιδευτικός', max_weekly_hours=hours)],
        subjects=[Subject(id='S',name='Μάθημα')], sections=[Section(id='C',name='Α1',grade='1')],
        assignments=[Assignment(id='R',teacher_id='T',subject_id='S',section_id='C',hours_per_week=hours)],
        days=list(days),periods_per_day=periods)
    data.solver_rules.enforce_different_days_for_short_subjects = False
    data.solver_rules.enforce_max_continuous = False
    data.solver_rules.avoid_student_gaps = False
    data.solver_rules.enforce_teacher_daily_presence = False
    return data


def external(data, day='Monday', periods=(4,), travel=1, **fields):
    if not data.external_schools:
        data.external_schools = [ExternalSchool(id='OTHER',name='Άλλο σχολείο',co_located=travel==0,travel_periods=travel)]
    data.external_teaching.append(ExternalTeaching(id='E'+str(len(data.external_teaching)),teacher_id='T',school_id='OTHER',day=day,periods=list(periods),**fields))


def solve(data):
    result = ORToolsSolverAdapter().solve(data, max_time_seconds=8,random_seed=1)
    assert result.feasible, result
    return result.schedule


def test_sixteen_local_plus_four_external_exactly_four_daily():
    data = school(16, ('Monday','Tuesday','Wednesday','Thursday','Friday'))
    external(data,'Tuesday',[4],travel=0)
    external(data,'Thursday',[1,2],travel=0)
    external(data,'Friday',[2],travel=0)
    data.teacher_workload_targets=[TeacherWorkloadTarget(teacher_id='T',daily_hours=4,hard=True)]
    result = solve(data)
    assert len(result.entries()) == 16
    assert data.teachers[0].max_weekly_hours == 16
    assert data.teaching_requirements[0].hours_per_week == 16
    report = external_overview(data,schedule=result)['teachers'][0]
    assert (report['local_hours'],report['external_hours'],report['total_hours']) == (16,4,20)
    assert [d['teaching_hours'] for d in report['days']] == [4]*5
    assert not hard_schedule_errors(data,result)
    load = teacher_load_report(data,result)[0]
    assert load['assigned_hours'] == 16 and load['total_hours'] == 20 and load['target_per_day']==4


def test_travel_between_two_local_hours_and_external_hour_is_not_idle_gap():
    data = school()
    external(data, periods=[4], travel=1)
    data.constraints=[TeacherConstraint(id='OFF',teacher_id='T',constraint_type='unavailable',day='Monday',periods=[6,7],is_hard=True),
        TeacherConstraint(id='GAP',teacher_id='T',constraint_type='teacher_no_gaps',is_hard=True)]
    result = solve(data)
    assert sorted(e.slot.period for e in result.entries()) == [1,2]
    report = external_overview(data,schedule=result)['teachers'][0]['days'][0]
    assert report['travel_periods']==[3] and report['reserved_travel_periods']==[3,5]
    assert report['gaps']==[] and report['teaching_hours']==3
    assert schedule_quality(data,result)['teacher_gap_periods']==0
    assert not hard_schedule_errors(data,result)
    result.entries()[0].slot.period=3
    assert external_schedule_errors(data,result)
    assert hard_schedule_errors(data,result)


def test_full_day_elsewhere_unknown_blocks_without_inventing_hours():
    data=school(2,('Monday','Tuesday'))
    external(data, periods=[],travel=0,all_day=True,teaching_hours_known=False)
    result=solve(data)
    assert {e.slot.day.value for e in result.entries()} == {'Tuesday'}
    report=external_overview(data,schedule=result)['teachers'][0]
    assert report['external_hours']==0 and report['total_hours']==2 and not report['load_complete']
    assert report['days'][0]['blocked_periods']==list(range(1,8))
    data.teacher_workload_targets=[TeacherWorkloadTarget(teacher_id='T',daily_hours=2,hard=True)]
    assert any('ακριβείς' in s for s in external_input_errors(data))


def test_colocated_can_teach_immediately_after_external_block():
    data=school()
    external(data,periods=[1,2],travel=0)
    data.constraints=[TeacherConstraint(id='LATE',teacher_id='T',constraint_type='teacher_max_period',max_period=4,is_hard=True)]
    result=solve(data)
    assert sorted(e.slot.period for e in result.entries())==[3,4]
    assert not hard_schedule_errors(data,result)


def test_rejects_overlap_invalid_teacher_and_impossible_external_transfer():
    data=school()
    external(data,periods=[2],travel=1)
    data.external_schools.append(ExternalSchool(id='THIRD',name='Τρίτο',co_located=False,travel_periods=1))
    data.external_teaching.append(ExternalTeaching(id='SECOND',teacher_id='T',school_id='THIRD',day='Monday',periods=[3]))
    assert any('μετακίνησης' in e for e in external_input_errors(data))
    data.external_teaching[1].periods=[2]
    assert any('συμπίπτουν' in e for e in external_input_errors(data))
    data.external_teaching[1].teacher_id='UNKNOWN'
    assert any('Δεν βρέθηκε ο εκπαιδευτικός' in e for e in external_input_errors(data))


def test_explicit_replacement_removes_only_selected_old_blocked_slots():
    data=school()
    data.constraints=[TeacherConstraint(id='OLD',teacher_id='T',constraint_type='unavailable',day='Monday',periods=[1,2,5],is_hard=True)]
    apply_external_action(data,'save-external-school',{'school':{'id':'X','name':'Άλλο'}})
    apply_external_action(data,'save-external-teaching',{'commitment':{'id':'Y','school_id':'X','teacher_id':'T','day':'Monday','periods':[1,2]},'replace_unavailability':True})
    assert data.constraints[0].periods==[5]
    assert data.teachers[0].max_weekly_hours==2
    restored=SchoolScheduleInput.model_validate_json(data.model_dump_json())
    assert restored.external_teaching==data.external_teaching
    assert restored.external_schools==data.external_schools


def test_old_data_defaults_and_unknown_schema_rejected():
    assert SchoolScheduleInput().external_teaching==[]
    with pytest.raises(ValidationError):
        ExternalTeaching(id='E',teacher_id='T',school_id='X',day='Monday',periods=[1,1])
    with pytest.raises(ValidationError):
        ExternalTeaching(id='E',teacher_id='T',school_id='X',day='Monday',periods=[],all_day=True)
    with pytest.raises(ValidationError):
        ExternalSchool(id='X',name='Other',co_located=True,travel_periods=1)


def test_external_edits_invalidate_regular_and_emergency_candidates():
    from src.services.emergency_occurrences import source_digest
    from src.services.solver_continuation import input_fingerprint
    data=school(); old=(source_digest(data),input_fingerprint(data))
    external(data)
    assert source_digest(data)!=old[0] and input_fingerprint(data)!=old[1]


def test_invalid_service_action_does_not_save_or_mutate_manager():
    class Manager:
        data=school()
        def save_data(self,data):
            pytest.fail('Invalid action must not save')
    manager=Manager()
    result=external_school_command('save-external-teaching',{'commitment':{'teacher_id':'T','school_id':'missing','day':'Monday','periods':[1]}},state_manager=manager)
    assert result['status']=='error' and not manager.data.external_teaching


def test_fet_refuses_external_workload_instead_of_losing_it():
    from src.solvers.fet_capabilities import fet_capabilities
    data=school();external(data)
    assert not fet_capabilities(data,probe=False)['supported']


def test_emergency_gap_model_counts_travel_separately():
    from src.solvers.external_school_constraints import add_external_occupancy,add_teacher_transit
    from src.solvers.emergency_teacher_gaps import teacher_gap_objectives
    data=school();external(data)
    model=cp_model.CpModel()
    local={('T',0,p):int(p in (0,1)) for p in range(7)}
    working=add_external_occupancy(model,data,local,active_day='Monday')
    gaps=teacher_gap_objectives(model,data.teachers,working,0,7,add_teacher_transit(model,data,working))
    solver=cp_model.CpSolver();solver.parameters.num_search_workers=1
    assert solver.Solve(model)==cp_model.OPTIMAL
    assert solver.Value(gaps.total)==0


def test_two_lessons_at_same_external_campus_do_not_hide_idle_time_as_travel():
    from src.solvers.external_school_constraints import add_external_occupancy,add_teacher_transit
    from src.solvers.emergency_teacher_gaps import teacher_gap_objectives
    data=school(1,('Monday','Tuesday'))
    external(data,periods=[1,5],travel=2)
    model=cp_model.CpModel()
    local={('T',di,p):0 for di in range(2) for p in range(7)}
    work=add_external_occupancy(model,data,local)
    travel=add_teacher_transit(model,data,work)
    gaps=teacher_gap_objectives(model,data.teachers,work,0,7,travel)
    solver=cp_model.CpSolver();solver.parameters.num_search_workers=1
    assert solver.Solve(model)==cp_model.OPTIMAL
    assert solver.Value(gaps.total)==3
    row=external_overview(data)['teachers'][0]['days'][0]
    assert row['gaps']==[2,3,4] and row['travel_periods']==[]


@pytest.mark.parametrize('partial', [False,True])
def test_emergency_honors_external_commitment_and_preserves_other_weekdays(partial):
    from tests.services.test_emergency_day_repair import fixture,MemoryManager
    from src.services.emergency_workflow import generate_emergency,checked_plan
    from src.data_models import EmergencyPlan
    data=fixture()
    data.external_schools=[ExternalSchool(id='OTHER',name='Άλλο')]
    data.external_teaching=[ExternalTeaching(id='E',teacher_id='T2',school_id='OTHER',day='Monday',periods=[1])]
    before=data.model_dump_json()
    request={'day':'Monday','time_budget_seconds':3,'solver_workers':1}
    request.update({'absent_teacher_periods':{'T2':[3]}} if partial else {'absent_teacher_ids':['T1']})
    response=generate_emergency(request,MemoryManager(data))
    assert response['status']=='ok',response
    plan=EmergencyPlan.model_validate(response['emergency_plan'])
    checked_plan(data,plan)
    own=[e for e in plan.repaired_schedule.entries() if e.teacher_id=='T2']
    assert [e.slot.period for e in own]==[2]
    assert data.model_dump_json()==before
    assert plan.validation['teacher_gap_periods']==0


def test_availability_grid_save_and_clear_never_delete_external_teaching():
    from tests.services.test_emergency_day_repair import MemoryManager
    from src.services.timetable_agent_control import set_availability_grid_payload
    data=school();external(data,periods=[1,2],travel=0)
    manager=MemoryManager(data)
    result=set_availability_grid_payload({'scope':'teacher','target_id':'T','grid':{'Monday':{'3':'blocked'}}},state_manager=manager)
    assert result['status']=='ok' and len(manager.data.external_teaching)==1
    result=set_availability_grid_payload({'scope':'teacher','target_id':'T','grid':{},'clear':True},state_manager=manager)
    assert result['status']=='ok' and len(manager.data.external_teaching)==1
    before=manager.data.model_dump_json()
    result=set_availability_grid_payload({'scope':'teacher','target_id':'T','grid':{'Monday':{'1':'typo'}}},state_manager=manager)
    assert result['status']=='error' and manager.data.model_dump_json()==before


def test_atomic_store_rejects_orphan_without_losing_saved_external_data(tmp_path,monkeypatch):
    import src.state_manager as sm
    data=school();external(data)
    path=tmp_path/'school_data.json';path.write_text(data.model_dump_json())
    monkeypatch.setattr(sm,'DATA_FILE',str(path))
    monkeypatch.setattr(sm,'MEMORY_FILE',str(tmp_path/'memory.json'))
    monkeypatch.setattr(sm,'PROGRAM_MEMORY_FILE',str(tmp_path/'program.json'))
    manager=sm.StateManager();before=path.read_bytes()
    candidate=manager.data.model_copy(deep=True);candidate.teachers=[]
    with pytest.raises(ValueError,match='Δεν αποθηκεύτηκαν'):
        manager.save_data(candidate)
    assert path.read_bytes()==before
    restored=sm.StateManager()
    assert restored.data.external_teaching==data.external_teaching
    from src.services.school_data_store import SchoolDataStore,SchoolDataError
    store=SchoolDataStore(path);payload,revision=store.read()
    payload['schedule_frame']['periods_per_day']=2
    with pytest.raises(SchoolDataError,match='εκτός σχολικού ωραρίου'):
        store.write(payload,revision)
    assert path.read_bytes()==before


def test_two_external_campuses_reserve_conservative_transfer_via_local_school():
    data=school()
    external(data,periods=[1],travel=1)
    data.external_schools.append(ExternalSchool(id='THIRD',name='Τρίτο',co_located=False,travel_periods=1))
    data.external_teaching.append(ExternalTeaching(id='SECOND',teacher_id='T',school_id='THIRD',day='Monday',periods=[4]))
    assert not external_input_errors(data)
    row=external_overview(data)['teachers'][0]['days'][0]
    assert row['travel_periods']==[2,3] and row['gaps']==[]
    data.external_teaching[1].periods=[3]
    assert any('μετακίνησης' in error for error in external_input_errors(data))


@pytest.mark.parametrize('kind,fields,monday', [
    ('teacher_no_gaps',{},[1,3]),('teacher_max_gaps',{'desired_gaps':0},[1,3]),
    ('teacher_desired_gaps',{'desired_gaps':0},[1,3]),('max_daily_hours',{'max_hours':2},[1,2,3]),
    ('min_daily_hours',{'min_hours':2},[1])])
def test_daily_gap_and_load_requests_apply_only_to_the_requested_weekday(kind,fields,monday):
    from src.solvers.registered_teacher_rules import add_teacher_rules
    from src.services.constraint_compliance import evaluate_constraint_compliance
    from src.services.emergency_rule_audit import audit_registered_rules
    data=school(len(monday)+2,('Monday','Tuesday'),periods=4)
    data.assignments[0].schedule_entries=[{'day':'Monday','period':p} for p in monday]+[{'day':'Tuesday','period':p} for p in [1,2]]
    data.sync_core_from_legacy()
    data.constraints=[TeacherConstraint(id='TARGET',teacher_id='T',constraint_type=kind,day='Tuesday',is_hard=True,**fields)]
    model=cp_model.CpModel()
    working={('T',di,p):int(p+1 in periods) for di,periods in enumerate([monday,[1,2]]) for p in range(4)}
    ctx=SimpleNamespace(model=model,payload=data,teacher_working=working,section_working={},
        teacher_daily_loads={('T',0):len(monday),('T',1):2},lessons=[],lesson_vars={},lesson_options={},
        requirement_slot_vars={},requirement_day_active=None,requirement_period_active=None,
        shadow_ids=set(),day_values=['Monday','Tuesday'],num_days=2,num_periods=4,teacher_ids=['T'])
    add_teacher_rules(ctx)
    solver=cp_model.CpSolver();solver.parameters.num_search_workers=1
    assert solver.Solve(model)==cp_model.OPTIMAL
    assert evaluate_constraint_compliance(data,data.base_schedule)[0].percentage==100
    assert audit_registered_rules(data,data.base_schedule)[0]['violation_units']==0


def test_stale_external_save_returns_readable_error_without_mutating_manager():
    from src.services.school_data_store import SchoolDataError
    class Manager:
        data = school()
        def save_data(self, candidate):
            raise SchoolDataError("Τα δεδομένα άλλαξαν από άλλη ενέργεια.")
    manager = Manager()
    response = external_school_command('save-external-school', {'school': {'id':'OTHER','name':'Άλλο'}}, state_manager=manager)
    assert response['status']=='error' and not response['saved']
    assert 'άλλαξαν' in response['errors'][0]
    assert not manager.data.external_schools
