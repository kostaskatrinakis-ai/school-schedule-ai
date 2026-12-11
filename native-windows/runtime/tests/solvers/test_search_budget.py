"""Synthetic deadline checks; no long-running search or production data."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from src.data_models import SolveResult
from src.solver_engine import SchoolScheduler
from tests.solvers.test_quality_upgrade import fixture


class Clock:
    def __init__(self): self.now = 0.0
    def monotonic(self): return self.now


@pytest.mark.parametrize('seconds', [180, 300, 600, 2])
@pytest.mark.parametrize('workers', [1, 2, 4, 8])
def test_saved_duration_is_authoritative_and_workers_independent(seconds, workers, monkeypatch):
    monkeypatch.setenv('SCHOOL_SCHEDULE_SOLVER_MAX_SECONDS', '3600')
    data = fixture()
    data.solver_rules.solver_time_budget_seconds = seconds
    data.solver_rules.solver_workers = workers
    before = data.model_dump_json()
    assert SchoolScheduler(data).max_time_seconds == seconds
    assert data.model_dump_json() == before


def test_legacy_automatic_duration_uses_displayed_default_not_hidden_override(monkeypatch):
    monkeypatch.setenv('SCHOOL_SCHEDULE_SOLVER_MAX_SECONDS', '3600')
    data = fixture(); data.solver_rules.solver_time_budget_seconds = 0
    assert SchoolScheduler(data).max_time_seconds == 180


def test_seeds_and_adapters_share_remaining_deadline_without_minimum_restart(monkeypatch):
    import src.solver_engine as module
    clock = Clock(); calls = []
    monkeypatch.setattr(module, 'time', clock)
    monkeypatch.setenv('SCHOOL_SCHEDULE_SOLVER_SEEDS', '5')
    class Adapter:
        name = 'ortools'
        def solve(self, **kwargs):
            budget = kwargs['max_time_seconds']
            calls.append((clock.now, budget))
            clock.now += budget + 0.2  # Model/selection overhead also uses time.
            return SolveResult(status='UNKNOWN', feasible=False, candidate_id=self.name)
    class NeverCalled:
        name = 'greedy'
        def solve(self, **kwargs): pytest.fail('No adapter may restart an expired budget')
    scheduler = SchoolScheduler(fixture(), max_time_seconds=1)
    monkeypatch.setattr(scheduler, '_candidate_adapters', lambda: [Adapter(), NeverCalled()])
    assert not scheduler.solve().feasible
    assert len(calls) == 3
    assert all(0 < budget <= 1 - elapsed for elapsed, budget in calls)
    assert sum(budget for _, budget in calls) < 1


@pytest.mark.parametrize('strict', [True, False])
def test_cp_sat_stages_never_get_a_fresh_minimum_budget(strict, monkeypatch):
    import src.solvers.ortools_adapter as module
    clock = Clock(); calls = []
    monkeypatch.setattr(module, 'time', clock)
    monkeypatch.delenv('SCHOOL_SCHEDULE_SOLVER_WORKERS', raising=False)
    monkeypatch.delenv('SCHOOL_SCHEDULE_WORKER_CHILD', raising=False)
    original = module.cp_model.CpSolver.Solve
    def solve(solver, model, callback=None):
        limit = solver.parameters.max_time_in_seconds
        calls.append((clock.now, limit, solver.parameters.num_workers))
        status = original(solver, model, callback)
        clock.now += limit + 0.02
        return status
    monkeypatch.setattr(module.cp_model.CpSolver, 'Solve', solve)
    data = fixture(); data.solver_rules.enforce_assignment_coverage = strict
    data.solver_rules.solver_workers = 1
    result = module.ORToolsSolverAdapter().solve(data, max_time_seconds=0.2)
    assert calls
    assert all(0 <= limit <= max(0, 0.2 - elapsed) + 1e-8 for elapsed, limit, _ in calls)
    assert all(workers == 1 for _, _, workers in calls)
    assert calls[-1][1] == 0
    # A previously verified feasible incumbent may survive an expired optimization.
    assert result.status in ['FEASIBLE', 'UNKNOWN', 'OPTIMAL']


def test_emergency_four_phases_share_one_budget_and_keep_actual_workers(monkeypatch):
    import src.services.emergency_workflow as module
    clock = Clock(); calls = []
    monkeypatch.setattr(module, 'time', clock)
    model = module.cp_model.CpModel(); x = model.NewIntVar(0, 0, 'x')
    built = SimpleNamespace(model=model, pupil_gap_total=x, pupil_end_total=x, movement_total=x, secondary_cost=x)
    original = module.cp_model.CpSolver.Solve
    def solve(solver, model):
        limit = solver.parameters.max_time_in_seconds
        calls.append((clock.now, limit, solver.parameters.num_search_workers))
        status = original(solver, model)
        clock.now += limit
        return status
    monkeypatch.setattr(module.cp_model.CpSolver, 'Solve', solve)
    solved = module.optimize_day_model(built, 1, workers=1, deadline=0.6)
    assert len(calls) == 4 and solved.status_name == 'OPTIMAL'
    assert all(0 < limit <= 0.6 - elapsed + 1e-8 for elapsed, limit, _ in calls)
    assert sum(limit for _, limit, _ in calls) == pytest.approx(0.6)
    assert all(workers == 1 for _, _, workers in calls)


def test_emergency_preparation_uses_same_deadline_and_timeout_does_not_save(monkeypatch):
    import src.services.emergency_workflow as module
    from tests.services.test_emergency_day_repair import fixture as day_fixture, MemoryManager
    clock = Clock(); monkeypatch.setattr(module, 'time', clock)
    build = module.build_day_model
    def slow_build(*args, **kwargs):
        built = build(*args, **kwargs); clock.now = 2.1; return built
    monkeypatch.setattr(module, 'build_day_model', slow_build)
    monkeypatch.setattr(module.cp_model.CpSolver, 'Solve', lambda *args: pytest.fail('Expired search must not run'))
    manager = MemoryManager(day_fixture()); before = manager.data.model_dump_json()
    result = module.generate_emergency({'day':'Monday', 'absent_teacher_ids':['T1'], 'solver_workers':8, 'time_budget_seconds':2}, manager)
    assert result['solver_status'] == 'UNKNOWN' and 'emergency_plan' not in result
    assert result['solver_execution']['time_budget_seconds'] == 2
    assert result['solver_execution']['configured_workers'] == 8
    assert result['solver_execution']['cp_sat_calls'] == 0
    assert manager.saves == 0 and manager.data.model_dump_json() == before


def test_parallel_child_receives_only_time_remaining_after_startup(tmp_path, monkeypatch):
    import src.solvers.worker_process as module
    import src.solvers.ortools_adapter as adapter
    clock = Clock(); clock.now = 0.8; captured = []
    monkeypatch.setattr(module, 'time', clock)
    (tmp_path/'request.json').write_text(json.dumps(dict(payload=fixture().model_dump(mode='json'), replanning_request=None,
        preference_profile=None, seconds=600, deadline=1, seed=1)))
    monkeypatch.setattr(module.sys, 'argv', ['worker', str(tmp_path)])
    class Adapter:
        def solve(self, *args, **kwargs):
            captured.append(kwargs['max_time_seconds'])
            return SolveResult(status='UNKNOWN', feasible=False)
    monkeypatch.setattr(adapter, 'ORToolsSolverAdapter', Adapter)
    module.main()
    assert captured == pytest.approx([0.2])
    assert (tmp_path/'result.json').exists()


def test_greedy_fallback_obeys_expired_budget():
    from src.solvers.greedy_adapter import GreedySolverAdapter
    result = GreedySolverAdapter().solve(fixture(), max_time_seconds=0)
    assert not result.feasible and result.status == 'UNKNOWN'
