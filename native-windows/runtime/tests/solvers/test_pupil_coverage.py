"""Real pupil hours, continuity, and unstaffed complementary rotation positions."""
import copy
import pytest
from ortools.sat.python import cp_model
from src.data_models import SchoolScheduleInput, ReplanningRequest
from src.services.pupil_coverage import pupil_partitions, pupil_schedule_rows, pupil_gap_errors
from src.services.editable_schedule_rules import extended_schedule_errors
from src.services.constraint_compliance import evaluate_constraint_compliance
from src.services.schedule_quality import hard_schedule_errors
from src.services.emergency_occurrences import snapshot_occurrences, schedule_of
from src.services.emergency_rule_audit import audit_registered_rules
from src.services.emergency_validation import validate_day_candidate
from src.solvers.editable_rule_constraints import add_editable_rules
from src.solvers.pupil_constraints import regular_pupil_plan, add_pupil_working, add_pupil_prefix, add_unfilled_rotation_end
from src.solvers.ortools_adapter import ORToolsSolverAdapter
from src.solvers.emergency_day_model import build_day_model


def fixture(shared=(1,3,4,5), ga=6, gb=2, rotation=False, min6=True):
    groups=[dict(id=g,name='Α2 ('+label+' ομάδα)',grade='Α',count=12,is_teaching_group=True,
                 member_section_ids=['B'],member_student_counts={'B':12},parallel_group_id='P',group_subject_ids=['IT','TECH','HOME'])
            for g,label in [('GA','Α'),('GB','Β')]]
    if rotation:
        for group in groups:group['rotation']=dict(primary_subject_id='IT',subject_hours={'IT':2,'TECH':1,'HOME':1},separate_primary_hours=True)
    reqs=[dict(id=f'Q{p}',teacher_id='T0',subject_id=f'S{p}',section_id='B',hours_per_week=1,room_id='R') for p in shared]
    reqs += [dict(id=q,teacher_id=t,subject_id='IT',section_id=g,hours_per_week=1,room_id='R') for q,t,g in [('QA','T1','GA'),('QB','T2','GB')]]
    positions=dict(zip([r['id'] for r in reqs],list(shared)+[ga,gb]))
    data=SchoolScheduleInput.model_validate(dict(schedule_frame=dict(days=['Friday'],periods_per_day=7),
        teachers=[dict(id=t,name=t,max_hours_per_week=30) for t in ['T0','T1','T2']],
        subjects=[dict(id=f'S{p}',name=f'Κοινό {p}') for p in shared]+[dict(id=s,name=s) for s in ['IT','TECH','HOME']],
        sections=[dict(id='B',name='Α2',grade='Α',count=24)]+groups,rooms=[dict(id='R',name='Αίθουσα',capacity=24)],teaching_requirements=reqs,
        constraints=[dict(id='MIN6',scope='global',constraint_type='school_early_finish',max_period=7,min_days=1,min_daily_periods=6,is_hard=True)] if min6 else [],
        solver_rules=dict(solver_workers=1,enforce_teacher_daily_presence=False,enforce_max_continuous=False,enforce_different_days_for_short_subjects=False),
        base_schedule=dict(scheduled_assignments=[dict(requirement_id=r['id'],entries=[dict(assignment_id=r['id'],teacher_id=r['teacher_id'],subject_id=r['subject_id'],section_id=r['section_id'],room_id='R',slot=dict(day='Friday',period=positions[r['id']]))]) for r in reqs])))
    data.sync_legacy_from_core()
    return data


def fixed_model(data, prefix=False, trailing=False):
    m=cp_model.CpModel();slots={(e.section_id,e.slot.period) for e in data.base_schedule.entries()}
    raw={(s.id,0,p):int((s.id,p+1) in slots) for s in data.sections for p in range(7)}
    partitions=pupil_partitions(data);plan={'B':'P'}
    pupils=add_pupil_working(m,data,raw,partitions,plan)
    teacher={(t.id,0,p):int(any(e.teacher_id==t.id and e.slot.period==p+1 for e in data.base_schedule.entries())) for t in data.teachers for p in range(7)}
    add_editable_rules(m,data,teacher,raw,[],{}, {},pupil_daily_working=pupils)
    if prefix:add_pupil_prefix(m,pupils,7)
    if trailing:add_unfilled_rotation_end(m,data,raw,pupils,partitions,plan)
    solver=cp_model.CpSolver();solver.parameters.num_search_workers=1;solver.parameters.max_time_in_seconds=.5
    return solver.Solve(m)


def test_union_six_but_each_cohort_five_rejected_by_solver_and_all_validators():
    d=fixture();rows,errors=pupil_schedule_rows(d,d.base_schedule)
    assert not errors and [len(r['periods']) for r in rows]==[5,5]
    assert len([m for m in extended_schedule_errors(d,d.base_schedule) if '5/6' in m])==2
    report=next(c for c in evaluate_constraint_compliance(d,d.base_schedule) if c.constraint_id.endswith(':daily_minimum'))
    assert report.satisfied==0 and report.total==1
    assert fixed_model(d)==cp_model.INFEASIBLE
    assert audit_registered_rules(d,d.base_schedule)[0]['violation_units']==2


def test_staggered_sixth_lessons_valid_min6_without_six_full_class_periods():
    d=fixture(shared=(1,3,4,5,7));d.solver_rules.avoid_student_gaps=False
    rows,errors=pupil_schedule_rows(d,d.base_schedule)
    assert not errors and [len(r['periods']) for r in rows]==[6,6]
    assert not extended_schedule_errors(d,d.base_schedule)
    assert fixed_model(d)==cp_model.OPTIMAL
    assert audit_registered_rules(d,d.base_schedule)[0]['violation_units']==0


def test_union_prefix_cannot_hide_group_gap_two():
    d=fixture(min6=False);rows,_=pupil_schedule_rows(d,d.base_schedule)
    assert any('Α ομάδα' in e and 'ώρες 2' in e for e in pupil_gap_errors(rows))
    assert any('Α ομάδα' in e and 'ώρες 2' in e for e in hard_schedule_errors(d,d.base_schedule))
    assert fixed_model(d,prefix=True)==cp_model.INFEASIBLE


@pytest.mark.parametrize('shared,ga,gb',[(tuple(range(1,6)),7,6), ((2,3,4,5,6,7),1,7)])
def test_missing_complement_never_allows_return_even_with_gap_toggle_off(shared,ga,gb):
    d=fixture(shared,ga,gb,rotation=True,min6=False);d.solver_rules.avoid_student_gaps=False
    assert fixed_model(d,trailing=True)==cp_model.INFEASIBLE
    assert any('Ακάλυπτη ώρα' in e for e in hard_schedule_errors(d,d.base_schedule))


def only_last_group(d):
    raw=d.model_dump(mode='json');raw.pop('assignments',None)
    raw['teaching_requirements']=[r for r in raw['teaching_requirements'] if r['id']!='QA']
    raw['base_schedule']['scheduled_assignments']=[r for r in raw['base_schedule']['scheduled_assignments'] if r['requirement_id']!='QA']
    d=SchoolScheduleInput.model_validate(raw);d.sync_legacy_from_core();return d


def test_trailing_absence_allows_departure_and_retains_other_group_ict():
    d=only_last_group(fixture(tuple(range(1,6)),7,6,rotation=True,min6=False))
    assert fixed_model(d,trailing=True)==cp_model.OPTIMAL
    assert not hard_schedule_errors(d,d.base_schedule)
    assert len(d.base_schedule.entries_for_assignment('QB'))==1


@pytest.mark.parametrize('shared_hours', [3, 4, 5])
def test_rotation_end_is_relative_to_actual_day_not_sixth_or_seventh(shared_hours):
    d=only_last_group(fixture(tuple(range(1,shared_hours+1)),7,shared_hours+1,rotation=True,min6=False))
    assert fixed_model(d,trailing=True)==cp_model.OPTIMAL
    assert not hard_schedule_errors(d,d.base_schedule)


def test_departing_group_cannot_leave_before_remaining_group_has_later_subject():
    d=only_last_group(fixture(tuple(range(1,6)),7,6,rotation=True,min6=False))
    raw=d.model_dump(mode='json');raw.pop('assignments',None)
    raw['teaching_requirements'].append(dict(id='LATER',teacher_id='T1',subject_id='TECH',section_id='GB',hours_per_week=1,room_id='R'))
    raw['base_schedule']['scheduled_assignments'].append(dict(requirement_id='LATER',entries=[dict(assignment_id='LATER',teacher_id='T1',subject_id='TECH',section_id='GB',room_id='R',slot=dict(day='Friday',period=7))]))
    d=SchoolScheduleInput.model_validate(raw);d.sync_legacy_from_core()
    assert fixed_model(d,trailing=True)==cp_model.INFEASIBLE
    assert any('τελευταία πραγματική ώρα του τμήματος' in e for e in hard_schedule_errors(d,d.base_schedule))


def test_weekly_adapter_rejects_incomplete_rotation_min6_regression():
    d=fixture(rotation=True);result=ORToolsSolverAdapter().solve(d,max_time_seconds=.5,random_seed=1)
    assert result.status=='INFEASIBLE' and not result.feasible
    assert len(d.base_schedule.entries())==6


def test_weekly_adapter_enforces_departure_with_gaps_disabled_and_bad_pins():
    d=fixture(shared=(1,2,3,4,5),ga=7,gb=6,rotation=True,min6=False);d.solver_rules.avoid_student_gaps=False
    pins=ReplanningRequest(base_schedule=d.base_schedule,affected_day='Friday',locked_entries=d.base_schedule.entries())
    result=ORToolsSolverAdapter().solve(d,replanning_request=pins,max_time_seconds=.5,random_seed=1)
    assert result.status=='INFEASIBLE'


def test_weekly_adapter_can_schedule_valid_trailing_absence():
    d=only_last_group(fixture(shared=(1,2,3,4,5),ga=7,gb=6,rotation=True,min6=False))
    result=ORToolsSolverAdapter().solve(d,max_time_seconds=.5,random_seed=2)
    assert result.feasible,result.diagnostics
    assert len(result.schedule.entries_for_assignment('QB'))==1
    assert result.schedule.entries_for_assignment('QB')[0].slot.period==6
    assert not hard_schedule_errors(d,result.schedule)


def add_language(d, both):
    raw=d.model_dump(mode='json');raw.pop('assignments',None);extra=copy.deepcopy(raw['sections'][1:])
    for g,new in zip(extra,['LA','LB']):g.update(id=new,name=new,parallel_group_id='LANG');g.pop('rotation',None)
    raw['sections']+=extra
    for gid,t in [('LA','T1'),('LB','T2')][:2 if both else 1]:
        raw['teaching_requirements'].append(dict(id='Q'+gid,teacher_id=t,subject_id='IT',section_id=gid,hours_per_week=1,room_id='R'))
        raw['base_schedule']['scheduled_assignments'].append(dict(requirement_id='Q'+gid,entries=[dict(assignment_id='Q'+gid,teacher_id=t,subject_id='IT',section_id=gid,room_id='R',slot=dict(day='Friday',period=7))]))
    d=SchoolScheduleInput.model_validate(raw);d.sync_legacy_from_core();return d


def test_unknown_intersections_get_named_diagnostic_and_no_guessed_composition():
    d=add_language(fixture(rotation=True,min6=False),False)
    rows,errors=pupil_schedule_rows(d,d.base_schedule)
    assert errors and 'αντιστοίχιση μαθητών' in errors[0] and rows[0]['uncertain']
    with pytest.raises(ValueError,match='αντιστοίχιση μαθητών'):regular_pupil_plan(d)
    result=ORToolsSolverAdapter().solve(d,max_time_seconds=.5)
    assert result.status=='INVALID_INPUT'


def test_complete_other_partition_counts_for_every_cohort_without_intersections():
    d=add_language(fixture(min6=False),True);rows,errors=pupil_schedule_rows(d,d.base_schedule)
    assert not errors and all(7 in r['periods'] for r in rows) and len(rows)==2


@pytest.mark.parametrize('shared,expected',[((1,3,4,5,7),cp_model.OPTIMAL),((1,3,4,5),cp_model.INFEASIBLE)])
def test_emergency_fixed_day_min6_counts_each_cohort_instead_of_class_intersection(shared,expected):
    d=fixture(shared=shared);raw=d.model_dump(mode='json');raw.pop('assignments',None);raw.pop('days',None)
    raw['schedule_frame']['days']=['Monday','Friday']
    raw['teaching_requirements'][0]['hours_per_week']+=6
    raw['base_schedule']['scheduled_assignments'][0]['entries'] += [dict(assignment_id='Q1',teacher_id='T0',subject_id='S1',section_id='B',room_id='R',slot=dict(day='Monday',period=p)) for p in range(1,7)]
    d=SchoolScheduleInput.model_validate(raw);d.sync_legacy_from_core()
    snapshot=snapshot_occurrences(d,'Monday',[],[]);built=build_day_model(d,snapshot,[],[])
    solver=cp_model.CpSolver();solver.parameters.max_time_in_seconds=.5;solver.parameters.num_search_workers=1
    assert solver.Solve(built.model)==expected
    errors=validate_day_candidate(d,'Monday',[],[],schedule_of(snapshot.surviving))['errors']
    assert bool(errors)==(expected==cp_model.INFEASIBLE)


def test_invalid_min6_candidate_cannot_be_saved_or_mutate_user_snapshot(tmp_path,monkeypatch):
    import src.state_manager as state
    from src.services.timetable_agent_control import accept_schedule_candidate_payload
    path=tmp_path/'school_data.json';d=fixture();path.write_text(d.model_dump_json())
    monkeypatch.setattr(state,'DATA_FILE',str(path))
    monkeypatch.setattr(state,'MEMORY_FILE',str(tmp_path/'memory.json'))
    monkeypatch.setattr(state,'PROGRAM_MEMORY_FILE',str(tmp_path/'program.json'))
    manager=state.StateManager();before=path.read_bytes()
    result=accept_schedule_candidate_payload({'base_schedule':d.base_schedule.model_dump(mode='json')},state_manager=manager)
    assert result['status']=='error' and not result['saved']
    assert path.read_bytes()==before
    assert any('5/6' in message for message in result['errors'])


def staffed_rotation():
    d=fixture(shared=(1,2,3,4,5),rotation=True)
    raw=d.model_dump(mode='json');raw.pop('assignments',None);raw.pop('days',None)
    raw['schedule_frame']['days']=['Monday','Friday']
    raw['teachers'] += [dict(id='TH',name='Οικιακή',max_hours_per_week=30),dict(id='TT',name='Τεχνολογία',max_hours_per_week=30)]
    for req in raw['teaching_requirements']:req['hours_per_week']=2
    for gid in ['GA','GB']:
        for subject,tid in [('HOME','TH'),('TECH','TT')]:
            raw['teaching_requirements'].append(dict(id=gid+subject,teacher_id=tid,subject_id=subject,section_id=gid,hours_per_week=1,room_id=None))
    # Separate rooms allow real simultaneous instruction of the two groups.
    raw['rooms'].append(dict(id='RG',name='Ομάδα',capacity=24))
    for req in raw['teaching_requirements']:
        if req['section_id']=='GB':req['room_id']='RG'
    raw['base_schedule']=dict(scheduled_assignments=[])
    d=SchoolScheduleInput.model_validate(raw);d.sync_legacy_from_core();return d


def test_adding_home_teacher_and_all_actual_assignments_removes_departure_guard():
    from src.services.teaching_rotation import rotation_groups, rotation_assignment_deficits
    from src.services.pupil_coverage import unfilled_rotation_errors
    d=staffed_rotation()
    assert all(not rotation_assignment_deficits(d,groups) for groups in rotation_groups(d).values())
    partitions,plan=regular_pupil_plan(d)
    # The special guard creates no constraints once complement staffing is complete.
    m=cp_model.CpModel();raw={(s.id,di,p):0 for s in d.sections for di in range(2) for p in range(7)}
    working=add_pupil_working(m,d,raw,partitions,plan);before=len(m.Proto().constraints)
    add_unfilled_rotation_end(m,d,raw,working,partitions,plan)
    assert len(m.Proto().constraints)==before
    result=ORToolsSolverAdapter().solve(d,max_time_seconds=.5,random_seed=1)
    assert result.feasible,result.diagnostics
    assert not unfilled_rotation_errors(d,result.schedule,pupil_schedule_rows(d,result.schedule)[0])
    assert not hard_schedule_errors(d,result.schedule)
    assert all(e.section_id in ['GA','GB'] for e in result.schedule.entries() if e.subject_id=='HOME')
    assert len([e for e in result.schedule.entries() if e.subject_id=='HOME'])==2
    # Removing an actual Home assignment restores the special rule on fresh input.
    d.teaching_requirements=[r for r in d.teaching_requirements if r.id!='GAHOME'];d.sync_legacy_from_core()
    assert any(rotation_assignment_deficits(d,groups) for groups in rotation_groups(d).values())
    partitions,plan=regular_pupil_plan(d);m=cp_model.CpModel();working=add_pupil_working(m,d,raw,partitions,plan);before=len(m.Proto().constraints)
    add_unfilled_rotation_end(m,d,raw,working,partitions,plan)
    assert len(m.Proto().constraints)>before


def test_min6_shortfall_is_named_without_solver_probes_or_relaxation(monkeypatch):
    from src.solvers.pupil_constraints import pupil_weekly_capacity_errors
    import src.services.infeasibility_explainer as explanation
    d=fixture(rotation=False)  # Fully declared non-rotation groups retain the hard minimum.
    messages=pupil_weekly_capacity_errors(d)
    assert len(messages)==2 and all('5 ώρες' in m and 'απαιτεί 6' in m for m in messages)
    monkeypatch.setattr(explanation,'_quick_solve_is_feasible',lambda *a,**k:pytest.fail('No probe needed for proven capacity shortfall'))
    assert explanation.explain_infeasibility(d)==messages
    result=ORToolsSolverAdapter().solve(d,max_time_seconds=.5)
    assert result.status=='INFEASIBLE' and result.diagnostics==messages
    assert d.constraints[0].min_daily_periods==6


def test_ui_validation_report_exposes_saved_pupil_faults_without_pre_solve_blocking():
    from src.services.input_validator import validate_school_input
    d=fixture(rotation=True)
    issues=validate_school_input(d)
    saved=[i for i in issues if i.code=='saved_pupil_schedule']
    assert not any('5/6' in i.message for i in saved)  # Missing complementary staffing is a distribution target.
    assert any('κενό μαθητών' in i.message for i in saved)
    assert all(i.severity.value=='warning' for i in saved)
    assert any('Ακάλυπτη ώρα' in i.message for i in saved)
