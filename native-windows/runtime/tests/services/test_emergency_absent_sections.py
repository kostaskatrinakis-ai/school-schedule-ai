# Match the app entry point: initialize solver synchronization before pandas/Arrow.
import src
from collections import Counter
from io import BytesIO
import json
from unittest.mock import patch

import pytest
from openpyxl import load_workbook
from ortools.sat.python import cp_model
from src.data_models import SchoolScheduleInput, EmergencyPlan
from src.domain.scheduling import ScheduleEntry
from src.services.emergency_attendance import present_day_data
from src.services.emergency_occurrences import schedule_of, snapshot_occurrences
from src.services.emergency_workflow import generate_emergency, checked_plan, accept_emergency
from src.services.emergency_excel import export_emergency_plan


def mixed_fixture():
    groups = [dict(id=g, name='Α1+Α2 ('+name+')', grade='Α', count=2*count,
                   is_teaching_group=True, member_section_ids=['A','B'],
                   member_student_counts={'A':count,'B':count}, parallel_group_id='LANG',
                   group_subject_ids=[subject])
              for g,name,count,subject in [('FR','Γαλλικά',13,'F'),('DE','Γερμανικά',12,'D')]]
    requirements = [dict(id=q,teacher_id=t,subject_id=s,section_id=c,hours_per_week=2,room_id=r,
                         co_teacher_id='EAE' if q=='QF' else None,is_co_teaching=q=='QF')
                    for q,t,s,c,r in [('QA','TA','M','A','R1'),('QB','TB','M','B','R2'),
                                      ('QSA','TA','S','A','R1'),('QSB','TB','S','B','R2'),
                                      ('QF','TF','F','FR','R1'),('QD','TD','D','DE','R2')]]
    data=SchoolScheduleInput.model_validate(dict(school_name='Mixed excursion',
        schedule_frame=dict(days=['Monday','Tuesday'],periods_per_day=3),
        teachers=[dict(id=t,name=t) for t in ['TA','TB','TF','TD','EAE']],
        subjects=[dict(id=s,name=s) for s in ['M','S','F','D']],
        sections=[dict(id=c,name=n,grade='Α',count=25) for c,n in [('A','Α1'),('B','Α2')]]+groups,
        rooms=[dict(id=r,name=r,capacity=30) for r in ['R1','R2']],teaching_requirements=requirements,
        solver_rules=dict(enforce_max_continuous=False,solver_workers=1,solver_time_budget_seconds=3)))
    data.base_schedule=schedule_of([ScheduleEntry(assignment_id=r['id'],teacher_id=r['teacher_id'],
        subject_id=r['subject_id'],section_id=r['section_id'],room_id=r['room_id'],
        co_teacher_id=r['co_teacher_id'],slot=dict(day=day,period=1 if r['id'] in ['QA','QB'] else 3 if r['id'] in ['QSA','QSB'] else 2))
        for day in ['Monday','Tuesday'] for r in requirements])
    data.sync_legacy_from_core()
    return data


class Manager:
    def __init__(self,data):self.data=data;self.saves=0
    def save_data(self,data):self.data=data.model_copy(deep=True);self.saves+=1
    def load_data(self):return self.data.model_copy(deep=True)


def test_mixed_classes_keep_present_language_and_support_then_persist_export():
    data=mixed_fixture();before=data.model_dump(mode='json');manager=Manager(data)
    result=generate_emergency(dict(day='Monday',absent_section_ids=['A'],solver_workers=2,time_budget_seconds=3),manager)
    assert result['status']=='ok', result
    plan=EmergencyPlan.model_validate(result['emergency_plan'])
    assert plan.absent_section_ids==['A'] and plan.solver_workers==2
    entries=plan.repaired_schedule.entries()
    assert Counter(e.assignment_id for e in entries)==Counter(['QB','QSB','QF','QD'])
    assert next(e for e in entries if e.assignment_id=='QF').co_teacher_id=='EAE'
    assert not plan.validation['errors'] and plan.validation['pupil_gap_periods']==0
    assert plan.validation['teachers_without_present_pupils']==['TA']
    assert {r['section_id'] for r in plan.pupil_coverage}=={'B'}
    assert all(r['total_students']==25 for r in plan.pupil_coverage)
    assert any(c['present_student_count']==13 for c in plan.changes if c['assignment_id']=='QF')
    assert data.model_dump(mode='json')==before and manager.saves==0
    assert all(p['configured_search_workers']==2 and p['cp_sat_called'] for p in result['solver_phases'])
    accepted=accept_emergency(dict(emergency_plan=plan.model_dump(mode='json')),manager)
    assert accepted['saved'] and manager.saves==1
    restored=SchoolScheduleInput.model_validate_json(manager.data.model_dump_json())
    assert restored.emergency_plans[0].absent_section_ids==['A']
    assert restored.emergency_plans[0].solver_workers==2
    assert restored.base_schedule.model_dump(mode='json')==before['base_schedule']
    book=load_workbook(BytesIO(export_emergency_plan(data,plan)))
    assert 'Αλλαγές και κάλυψη' in book.sheetnames
    assert not any('Α1' in s.title for s in book if s.title!='Αλλαγές και κάλυψη')
    text=[c.value for row in book['Αλλαγές και κάλυψη'] for c in row if isinstance(c.value,str)]
    assert any('Απόντα τμήματα: Α1' in v for v in text)


@pytest.mark.parametrize('absent_teacher',['EAE','TF'])
def test_combined_section_and_teacher_absence_preserves_only_available_participants(absent_teacher):
    manager=Manager(mixed_fixture())
    # The available participant retains the existing lesson.
    result=generate_emergency(dict(day='Monday',absent_section_ids=['A'],absent_teacher_ids=[absent_teacher],time_budget_seconds=3),manager)
    assert result['status']=='ok',result
    plan=EmergencyPlan.model_validate(result['emergency_plan'])
    assert all(e.teacher_id!=absent_teacher and e.co_teacher_id!=absent_teacher for e in plan.repaired_schedule.entries())
    assert 'QF' in [e.assignment_id for e in plan.repaired_schedule.entries()]
    if absent_teacher == 'TF':
        assert next(e for e in plan.repaired_schedule.entries() if e.assignment_id == 'QF').teacher_id == 'EAE'
    assert plan.absent_section_ids==['A'] and manager.saves==0


def test_whole_excursion_cancels_all_selected_day_lessons_and_keeps_weekly_plan():
    manager=Manager(mixed_fixture());before=manager.data.model_dump(mode='json')
    result=generate_emergency(dict(day='Monday',absent_section_ids=['A','B'],solver_workers=4,time_budget_seconds=3),manager)
    assert result['status']=='ok',result
    plan=EmergencyPlan.model_validate(result['emergency_plan'])
    assert not plan.repaired_schedule.entries() and not plan.pupil_coverage
    assert plan.validation['pupil_gap_periods']==0
    assert all(c['kind']=='cancelled' for c in plan.changes)
    assert manager.data.model_dump(mode='json')==before


def test_unknown_group_selection_and_unknown_mixed_counts_rejected_before_solve():
    data=mixed_fixture()
    for absent in [['FR'],['MISSING']]:
        with patch.object(cp_model.CpSolver,'Solve',side_effect=AssertionError('Must validate first')):
            result=generate_emergency(dict(day='Monday',absent_section_ids=absent),Manager(data))
        assert result['solver_status']=='INVALID_INPUT'
    for group in data.sections:
        if group.is_teaching_group:group.member_student_counts={}
    with pytest.raises(ValueError,match='ακριβή πλήθη'):
        present_day_data(data,['A'])


def test_validator_rejects_reintroduced_absent_lesson_and_wrong_absence_selection():
    manager=Manager(mixed_fixture())
    result=generate_emergency(dict(day='Monday',absent_section_ids=['A'],time_budget_seconds=3),manager)
    plan=EmergencyPlan.model_validate(result['emergency_plan'])
    candidate=plan.model_copy(deep=True)
    candidate.repaired_schedule=manager.data.base_schedule.model_copy(deep=True)
    with pytest.raises(ValueError):checked_plan(manager.data,candidate)
    candidate=plan.model_copy(deep=True);candidate.absent_section_ids=[]
    with pytest.raises(ValueError):checked_plan(manager.data,candidate)


@pytest.mark.parametrize('workers',[1,2,4,8])
def test_actual_cp_sat_receives_worker_count_and_shared_phase_budget(workers):
    calls=[];real=cp_model.CpSolver.Solve
    def observe(solver,model,*args,**kwargs):
        calls.append((solver.parameters.num_search_workers,solver.parameters.max_time_in_seconds))
        return real(solver,model,*args,**kwargs)
    with patch.object(cp_model.CpSolver,'Solve',new=observe):
        result=generate_emergency(dict(day='Monday',absent_section_ids=['A'],solver_workers=workers,time_budget_seconds=3),Manager(mixed_fixture()))
    assert result['status']=='ok',result
    assert len(calls)==6 and all(w==workers and 0<t<=3 for w,t in calls)
    assert result['solver_execution']['cp_sat_calls']==6


def test_progress_is_private_atomic_and_zero_budget_is_rejected(tmp_path,monkeypatch):
    import os, stat
    progress=tmp_path/'progress.json'
    monkeypatch.setenv('SCHOOL_SCHEDULE_EMERGENCY_PROGRESS_PATH',str(progress))
    result=generate_emergency(dict(day='Monday',absent_section_ids=['A'],solver_workers=2,time_budget_seconds=3),Manager(mixed_fixture()))
    assert result['status']=='ok'
    assert json.loads(progress.read_text())['state']=='completed'
    if os.name == 'posix':
        assert stat.S_IMODE(progress.stat().st_mode)==0o600
    else:
        # Windows access control is inherited from the per-user directory;
        # st_mode exposes DOS attributes, not POSIX permission bits.
        assert os.access(progress, os.R_OK | os.W_OK)
    assert list(tmp_path.iterdir())==[progress]
    with patch.object(cp_model.CpSolver,'Solve',side_effect=AssertionError('Invalid budget must not solve')):
        rejected=generate_emergency(dict(day='Monday',absent_section_ids=['A'],time_budget_seconds=0),Manager(mixed_fixture()))
    assert rejected['solver_status']=='INVALID_INPUT'
    assert json.loads(progress.read_text())['state']=='failed'


@pytest.mark.parametrize('workers,budget',[(1,60),(2,180),(4,300),(8,600)])
def test_emergency_default_budget_is_independent_of_regular_setting(workers,budget):
    manager=Manager(mixed_fixture())
    manager.data.solver_rules.solver_time_budget_seconds=900
    result=generate_emergency(dict(day='Monday',absent_section_ids=['A'],solver_workers=workers),manager)
    assert result['status']=='ok'
    assert result['solver_execution']['time_budget_seconds']==budget


def test_absent_endpoint_is_projected_out_and_saved_hard_rule_is_unchanged():
    from src.domain.constraints import GlobalConstraint
    manager=Manager(mixed_fixture())
    manager.data.constraints.append(GlobalConstraint(id='ADJ',scope='global',constraint_type='lesson_adjacency',
        day='Monday',is_hard=True,anchor_requirement_id='QA',adjacency_links=[dict(requirement_id='QF',order='either')]))
    before=manager.data.model_dump(mode='json')
    result=generate_emergency(dict(day='Monday',absent_section_ids=['A'],time_budget_seconds=3),manager)
    assert result['solver_status']=='OPTIMAL'
    adjustments=result['emergency_plan']['validation']['adjacency_adjustments']
    assert len(adjustments)==1 and adjustments[0]['anchor_requirement_id']=='QA'
    assert adjustments[0]['target_requirement_id']=='QF'
    assert manager.data.model_dump(mode='json')==before
    assert manager.saves==0
