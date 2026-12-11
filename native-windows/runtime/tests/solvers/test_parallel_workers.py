import subprocess,time
import pytest
from src.solvers.ortools_adapter import ORToolsSolverAdapter
from src.services.schedule_quality import hard_schedule_errors
from src.domain.actions import SolverRulesActionPayload
from test_quality_upgrade import fixture

@pytest.mark.parametrize('workers',[2,4,8])
def test_parallel_workers_return_valid_fixture_and_exit(workers, monkeypatch):
 monkeypatch.delenv('SCHOOL_SCHEDULE_SOLVER_WORKERS',raising=False)
 d=fixture();d.solver_rules.solver_workers=workers
 started=time.monotonic();result=ORToolsSolverAdapter().solve(d,max_time_seconds=2,random_seed=1)
 assert result.feasible and not hard_schedule_errors(d,result.schedule)
 assert time.monotonic()-started<7
 assert any('child_exit=0' in message for message in result.diagnostics)

def test_settings_action_preserves_worker_and_budget_fields():
 p=SolverRulesActionPayload.model_validate({'solver_workers':8,'solver_time_budget_seconds':1200})
 assert p.model_dump(exclude_none=True)=={'solver_workers':8,'solver_time_budget_seconds':1200}

def test_supervised_timeout_kills_and_retains_valid_incumbent(monkeypatch):
 import src.solvers.parallel_worker_runner as runner
 class HangingChild:
  returncode=None
  def __init__(self,*args,**kwargs):self.stopped=False;self.killed=False
  def wait(self,timeout=None):
   if not self.killed:raise subprocess.TimeoutExpired('test',timeout)
   self.returncode=-9;return -9
  def poll(self):return self.returncode
  def terminate(self):self.stopped=True
  def kill(self):self.killed=True
 children=[]
 def child(*args,**kwargs):
  p=HangingChild();children.append(p);return p
 monkeypatch.setattr(runner.subprocess,'Popen',child)
 d=fixture();result=runner.solve_parallel(d,None,None,2,1,8)
 assert result.feasible and result.schedule==d.base_schedule
 assert children[0].stopped and children[0].killed and children[0].returncode==-9
 assert any('timed_out=True' in m for m in result.diagnostics)
