from src.data_models import SchoolScheduleInput,Teacher,Subject,Section,Assignment
from src.services.student_load_balance import student_daily_targets
from src.solvers.quality_objective import student_balance_terms,prioritize_student_days
from src.solvers.ortools_adapter import cp_model
from src.services.schedule_quality import schedule_quality,improves_incumbent


def test_target_uses_assigned_hours_not_missing_curriculum():
 d=SchoolScheduleInput(teachers=[Teacher(id='T',name='T')],subjects=[Subject(id='S',name='S')],sections=[Section(id='C',name='C',grade='1')],assignments=[Assignment(id='R',teacher_id='T',subject_id='S',section_id='C',hours_per_week=13)],days=['Monday','Tuesday','Wednesday'],periods_per_day=7)
 assert student_daily_targets(d)=={'C':4}
 d.assignments[0].hours_per_week=2;d.sync_core_from_legacy();assert student_daily_targets(d)=={'C':0}


def test_parallel_groups_count_once():
 d=SchoolScheduleInput(teachers=[Teacher(id='T1',name='T1'),Teacher(id='T2',name='T2')],subjects=[Subject(id='S',name='S')],sections=[Section(id='C',name='C',grade='1'),Section(id='G1',name='G1',grade='1',is_teaching_group=True,member_section_ids=['C'],parallel_group_id='P'),Section(id='G2',name='G2',grade='1',is_teaching_group=True,member_section_ids=['C'],parallel_group_id='P')],assignments=[Assignment(id='R1',teacher_id='T1',subject_id='S',section_id='G1',hours_per_week=6),Assignment(id='R2',teacher_id='T2',subject_id='S',section_id='G2',hours_per_week=6)],days=['Monday','Tuesday'],periods_per_day=7)
 assert student_daily_targets(d)=={'C':3}


def test_short_day_priority_outweighs_all_secondary_preferences():
 m=cp_model.CpModel();loads=[m.NewIntVar(0,7,'load'+str(i)) for i in range(5)];m.Add(sum(loads)==31)
 secondary,primary=student_balance_terms(m,loads,7,'C',1,6)
 # Secondary deliberately rewards an extreme short day by a million points.
 m.Minimize(sum(prioritize_student_days(m,[*secondary,loads[0]*1000000],primary)))
 solver=cp_model.CpSolver();solver.parameters.num_workers=1
 assert solver.Solve(m)==cp_model.OPTIMAL
 assert sorted(solver.Value(x) for x in loads)==[6,6,6,6,7]


def test_acceptance_rejects_moving_shortfall_to_another_class():
 b={'student_days_below_five':1,'teacher_gap_periods':83,'student_load_range_sum':14,'teacher_load_deviation':27.4,'student_shortfall_squared':9,'student_coverage_balance':[{'id':'C1','shortfall_squared':9},{'id':'C2','shortfall_squared':0}]}
 a=dict(b,student_shortfall_squared=2,teacher_gap_periods=80,student_coverage_balance=[{'id':'C1','shortfall_squared':1},{'id':'C2','shortfall_squared':1}])
 assert not improves_incumbent(b,a)
