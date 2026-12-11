import json
from pathlib import Path
import pytest
from src.data_models import Assignment,Teacher,Subject,Section,SchoolScheduleInput,TeacherConstraint,ReplanningRequest
from src.solvers.quality_objective import interior_gap
from src.solvers.ortools_adapter import cp_model,ORToolsSolverAdapter
from src.solver_engine import default_solver_max_time_seconds,SchoolScheduler
from src.services.schedule_quality import schedule_quality,hard_schedule_errors,improves_incumbent
from src.services.schedule_entry_editor import apply_manual_schedule_move

@pytest.mark.parametrize('pattern,expected', [([1,0,0,1,0,0,0],2),([0,0,1,0,1,0,0],1),([1,1,1,0,0,0,0],0),([0,1,0,0,0,1,0],3)])
def test_all_interior_gaps_including_long_runs(pattern,expected):
 m=cp_model.CpModel();xs=[m.NewBoolVar(f'x{i}') for i in range(len(pattern))]
 for x,v in zip(xs,pattern):m.Add(x==v)
 gaps=[interior_gap(m,xs,i,f'g{i}') for i in range(1,len(pattern)-1)];solver=cp_model.CpSolver();solver.parameters.num_workers=1
 assert solver.Solve(m)==cp_model.OPTIMAL;assert sum(solver.Value(g) for g in gaps)==expected

def fixture():
 return SchoolScheduleInput(teachers=[Teacher(id='T1',name='One'),Teacher(id='T2',name='Two')],subjects=[Subject(id='S1',name='Math'),Subject(id='S2',name='History')],sections=[Section(id='C',name='Class',grade='1')],assignments=[Assignment(id='R1',teacher_id='T1',subject_id='S1',section_id='C',hours_per_week=1,schedule_entries=[{'day':'Monday','period':1}]),Assignment(id='R2',teacher_id='T2',subject_id='S2',section_id='C',hours_per_week=1,schedule_entries=[{'day':'Tuesday','period':1}])],days=['Monday','Tuesday'],periods_per_day=2)

def test_runtime_minimum_180_and_saved_300(monkeypatch):
 assert default_solver_max_time_seconds(env={},python_version=(3,12))==180
 assert default_solver_max_time_seconds(env={'SCHOOL_SCHEDULE_SOLVER_MAX_SECONDS':'60'})==180
 monkeypatch.delenv('SCHOOL_SCHEDULE_SOLVER_MAX_SECONDS',raising=False);d=fixture();d.solver_rules.solver_time_budget_seconds=300;assert SchoolScheduler(d).max_time_seconds==300
 d.solver_rules.solver_time_budget_seconds=60;assert SchoolScheduler(d).max_time_seconds==60

def test_manual_swap_preserves_entries():
 d=fixture();assert apply_manual_schedule_move(d,'R2',0,'Monday',1,'section',{'C'});assert len(d.base_schedule.entries())==2;assert not hard_schedule_errors(d,d.base_schedule)
 assert d.base_schedule.entries_for_assignment('R1')[0].slot.day.value=='Tuesday'

def test_move_does_not_delete_other_teacher_conflicts():
 d=fixture();d.assignments[1].teacher_id='T1';d.assignments[1].section_id='D';d.sections.append(Section(id='D',name='Other',grade='1'));d.sync_core_from_legacy()
 assert apply_manual_schedule_move(d,'R2',0,'Monday',1,'section',{'C','D'});assert len(d.base_schedule.entries())==2
 assert 'Σύγκρουση εκπαιδευτικού.' in hard_schedule_errors(d,d.base_schedule)

def test_hard_day_off_rejected_without_data_mutation(tmp_path,monkeypatch):
 import src.state_manager as sm
 from src.services.timetable_agent_control import move_schedule_entry_payload
 d=fixture();d.constraints=[TeacherConstraint(id='OFF',teacher_id='T2',constraint_type='teacher_day_off',day='Monday',is_hard=True)]
 p=tmp_path/'school_data.json';p.write_text(d.model_dump_json());monkeypatch.setattr(sm,'DATA_FILE',str(p));monkeypatch.setattr(sm,'MEMORY_FILE',str(tmp_path/'memory.json'));monkeypatch.setattr(sm,'PROGRAM_MEMORY_FILE',str(tmp_path/'program.json'))
 manager=sm.StateManager();before=p.read_bytes();state=manager.data.model_dump_json()
 result=move_schedule_entry_payload({'assignment_id':'R2','entry_index':0,'day':'Monday','period':1,'scope':'section'},state_manager=manager)
 assert result['status']=='error' and not result['saved'];assert p.read_bytes()==before;assert manager.data.model_dump_json()==state

def test_manual_save_and_sqlite_reload(tmp_path,monkeypatch):
 import src.state_manager as sm
 from src.services.timetable_agent_control import move_schedule_entry_payload
 p=tmp_path/'school_data.json';p.write_text(fixture().model_dump_json());monkeypatch.setattr(sm,'DATA_FILE',str(p));monkeypatch.setattr(sm,'MEMORY_FILE',str(tmp_path/'memory.json'));monkeypatch.setattr(sm,'PROGRAM_MEMORY_FILE',str(tmp_path/'program.json'))
 result=move_schedule_entry_payload({'assignment_id':'R2','entry_index':0,'day':'Monday','period':1,'scope':'section'},state_manager=sm.StateManager())
 assert result['saved'];loaded=sm.StateManager();assert len(loaded.data.base_schedule.entries())==2;assert not hard_schedule_errors(loaded.data,loaded.data.base_schedule)

def test_pin_honored_by_bounded_preview():
 d=fixture();locked=d.base_schedule.entries_for_assignment('R1')[0]
 result=ORToolsSolverAdapter().solve(d,replanning_request=ReplanningRequest(base_schedule=d.base_schedule,affected_day="Monday",locked_entries=[locked]),max_time_seconds=3,random_seed=1)
 assert result.feasible;entry=result.schedule.entries_for_assignment('R1')[0];assert entry.slot==locked.slot

def test_incumbent_not_silently_worsened():
 before={'student_days_below_five':2,'teacher_gap_periods':20,'student_load_range_sum':8,'student_square_load':100}
 after=dict(before,student_days_below_five=1,teacher_gap_periods=25)
 assert not improves_incumbent(before,after);assert improves_incumbent(before,dict(before,teacher_gap_periods=19))

def test_native_slot_payload_validation_and_stale_snapshot(tmp_path,monkeypatch):
 import src.state_manager as sm
 from src.services.timetable_agent_control import accept_schedule_candidate_payload
 p=tmp_path/'school_data.json';p.write_text(fixture().model_dump_json());monkeypatch.setattr(sm,'DATA_FILE',str(p));monkeypatch.setattr(sm,'MEMORY_FILE',str(tmp_path/'memory.json'));monkeypatch.setattr(sm,'PROGRAM_MEMORY_FILE',str(tmp_path/'program.json'))
 manager=sm.StateManager();raw={'scheduled_assignments':[{'requirement_id':'R1','entries':[{'slot':{'day':'Tuesday','period':1}}]},{'requirement_id':'R2','entries':[{'slot':{'day':'Monday','period':1}}]}]}
 result=accept_schedule_candidate_payload({'base_schedule':raw},state_manager=manager);assert result['saved'];assert not hard_schedule_errors(manager.data,manager.data.base_schedule)
 old=manager.data.model_dump(mode='json');manager.data.teachers[0].name='Edited by user';manager.save_data(manager.data);before=p.read_bytes()
 result=accept_schedule_candidate_payload({'base_schedule':raw,'candidate_data':old},state_manager=manager);assert not result['saved'] and result['status']=='error';assert p.read_bytes()==before

def test_accept_candidate_cannot_bypass_hard_rules(tmp_path,monkeypatch):
 import src.state_manager as sm
 from src.services.timetable_agent_control import accept_schedule_candidate_payload
 d=fixture();d.constraints=[TeacherConstraint(id='OFF',teacher_id='T2',constraint_type='teacher_day_off',day='Monday',is_hard=True)]
 p=tmp_path/'school_data.json';p.write_text(d.model_dump_json());monkeypatch.setattr(sm,'DATA_FILE',str(p));monkeypatch.setattr(sm,'MEMORY_FILE',str(tmp_path/'memory.json'));monkeypatch.setattr(sm,'PROGRAM_MEMORY_FILE',str(tmp_path/'program.json'))
 m=sm.StateManager();before=p.read_bytes();raw={'scheduled_assignments':[{'requirement_id':'R1','entries':[{'slot':{'day':'Tuesday','period':1}}]},{'requirement_id':'R2','entries':[{'slot':{'day':'Monday','period':1}}]}]}
 result=accept_schedule_candidate_payload({'base_schedule':raw},state_manager=m);assert result['status']=='error' and not result['saved'];assert p.read_bytes()==before

def test_bounded_local_swaps_reduce_gaps_without_fake_lessons():
 import time
 from src.services.schedule_local_improvement import improve_schedule_locally
 d=SchoolScheduleInput(teachers=[Teacher(id='T1',name='One'),Teacher(id='T2',name='Two')],subjects=[Subject(id='S1',name='Math'),Subject(id='S2',name='History')],sections=[Section(id='C',name='Class',grade='1')],assignments=[Assignment(id='R1',teacher_id='T1',subject_id='S1',section_id='C',hours_per_week=2,schedule_entries=[{'day':'Monday','period':1},{'day':'Monday','period':3}]),Assignment(id='R2',teacher_id='T2',subject_id='S2',section_id='C',hours_per_week=1,schedule_entries=[{'day':'Monday','period':2}])],days=['Monday'],periods_per_day=3)
 d.solver_rules.enforce_different_days_for_short_subjects=False
 before=schedule_quality(d,d.base_schedule);improved,info=improve_schedule_locally(d,d.base_schedule,time.monotonic()+2)
 assert info['accepted']>=1;assert schedule_quality(d,improved)['teacher_gap_periods']==0;assert before['teacher_gap_periods']==1
 assert len(improved.entries())==3;assert not hard_schedule_errors(d,improved)
 unchanged,info=improve_schedule_locally(d,d.base_schedule,time.monotonic()-1);assert unchanged==d.base_schedule and info['accepted']==0
