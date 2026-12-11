import pytest
from src.data_models import SchoolScheduleInput,TeacherConstraint,Day
from src.services.teacher_load_balance import available_teacher_days, teacher_balance_terms
from src.solvers.ortools_adapter import cp_model
from test_quality_upgrade import fixture

@pytest.mark.parametrize('hours,days,expected',[(20,5,[4,4,4,4,4]),(18,3,[6,6,6]),(13,3,[4,4,5])])
def test_target_balances_assigned_hours_without_inventing(hours,days,expected):
 m=cp_model.CpModel();loads=[m.NewIntVar(0,7,f'd{i}') for i in range(days)];m.Add(sum(loads)==hours)
 m.Minimize(sum(teacher_balance_terms(m,loads,hours,7,'teacher',80)))
 s=cp_model.CpSolver();s.parameters.num_workers=1;assert s.Solve(m)==cp_model.OPTIMAL
 assert sorted(s.Value(v) for v in loads)==expected

def test_only_declared_full_day_unavailability_excluded():
 d=fixture();d.schedule_frame.days=[Day.MONDAY,Day.TUESDAY,Day.WEDNESDAY,Day.THURSDAY,Day.FRIDAY]
 d.constraints=[TeacherConstraint(id='off',teacher_id='T1',constraint_type='teacher_day_off',day='Monday',is_hard=True),TeacherConstraint(id='partial',teacher_id='T1',constraint_type='unavailable',day='Thursday',periods=[2],is_hard=True)]
 assert available_teacher_days(d,'T1')==['Tuesday','Wednesday','Thursday','Friday']
 d.constraints.append(TeacherConstraint(id='whole',teacher_id='T1',constraint_type='unavailable',day='Friday',periods=[1,2],is_hard=True))
 assert available_teacher_days(d,'T1')==['Tuesday','Wednesday','Thursday']
