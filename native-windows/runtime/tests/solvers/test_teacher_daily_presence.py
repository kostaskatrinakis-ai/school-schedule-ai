from collections import Counter
import pytest
from src.data_models import Assignment, Teacher, Subject, Section, SchoolScheduleInput, TeacherConstraint, SolverRules
from src.solvers.ortools_adapter import ORToolsSolverAdapter

@pytest.mark.parametrize('kind,hours,expected_days', [
    ('none',5,5), ('pinned',5,4), ('pinned',4,4),
    ('full_slots',5,4), ('partial',5,5), ('soft',5,5),
])
def test_daily_presence_respects_only_declared_full_hard_unavailability(kind,hours,expected_days):
    constraints=[]
    if kind in {'pinned','soft'}:
        constraints=[TeacherConstraint(id='OFF',teacher_id='T',constraint_type='teacher_day_off',day='Friday',is_hard=kind=='pinned')]
    elif kind in {'full_slots','partial'}:
        constraints=[TeacherConstraint(id='OFF',teacher_id='T',constraint_type='unavailable',day='Friday',periods=list(range(1,8 if kind=='full_slots' else 7)),is_hard=True)]
    data=SchoolScheduleInput(teachers=[Teacher(id='T',name='Teacher',max_weekly_hours=hours)],subjects=[Subject(id='S',name='Subject')],sections=[Section(id='C',name='Class',grade='1',count=25)],assignments=[Assignment(id='R',teacher_id='T',subject_id='S',section_id='C',hours_per_week=hours)],constraints=constraints,solver_rules=SolverRules(enforce_teacher_daily_presence=True,avoid_student_gaps=False))
    # Isolate teacher presence from the separately tested subject-spread rule:
    # five hours over four available days contradicts that general hard rule.
    data.solver_rules.enforce_different_days_for_short_subjects=False
    before=data.model_dump_json()
    result=ORToolsSolverAdapter().solve(data,max_time_seconds=4,random_seed=1)
    assert result.feasible,result.diagnostics
    entries=result.schedule.entries()
    assert len(entries)==hours
    days=Counter(e.slot.day.value for e in entries)
    assert len(days)==expected_days
    if kind in {'pinned','full_slots'}:assert 'Friday' not in days
    if kind=='partial':assert all(e.slot.period==7 for e in entries if e.slot.day.value=='Friday')
    assert data.model_dump_json()==before


def test_inactive_teacher_has_no_max_period_violation():
    from src.data_models import WeeklySchedule
    from src.services.constraint_compliance import evaluate_constraint_compliance
    data=SchoolScheduleInput(teachers=[Teacher(id='T',name='Teacher')],constraints=[TeacherConstraint(id='LIMIT',teacher_id='T',constraint_type='teacher_max_period',max_period=5,is_hard=True)])
    result=evaluate_constraint_compliance(data,WeeklySchedule())
    assert len(result)==1 and result[0].percentage==100


def test_optimization_timeout_keeps_complete_hard_feasible_incumbent(monkeypatch):
    from src.solvers.ortools_adapter import cp_model
    monkeypatch.setenv('SCHOOL_SCHEDULE_SOLVER_WORKERS','1')
    original=cp_model.CpSolver.Solve
    calls=[]
    def staged_solve(solver,model,*args,**kwargs):
        calls.append(True)
        return original(solver,model,*args,**kwargs) if len(calls)==1 else cp_model.UNKNOWN
    monkeypatch.setattr(cp_model.CpSolver,'Solve',staged_solve)
    data=SchoolScheduleInput(teachers=[Teacher(id='T',name='Teacher',max_weekly_hours=5)],subjects=[Subject(id='S',name='Subject')],sections=[Section(id='C',name='Class',grade='1',count=25)],assignments=[Assignment(id='R',teacher_id='T',subject_id='S',section_id='C',hours_per_week=5)],solver_rules=SolverRules(enforce_teacher_daily_presence=True,avoid_student_gaps=False))
    result=ORToolsSolverAdapter().solve(data,max_time_seconds=4,random_seed=1)
    assert len(calls)==2
    assert result.feasible and len(result.schedule.entries())==5
    assert any('retained the complete hard-feasible' in d for d in result.diagnostics)
