"""General teacher fairness priorities without sacrificing pupil quality."""
from types import SimpleNamespace
from itertools import product
import pytest
from ortools.sat.python import cp_model
from src.services.emergency_workflow import optimize_day_model, generate_emergency, checked_plan
from src.services.emergency_teacher_quality import teacher_gap_metrics
from src.solvers.emergency_teacher_gaps import teacher_gap_objectives
from src.data_models import EmergencyPlan
from src.domain.scheduling import ScheduleEntry
from tests.services.test_emergency_absent_sections import mixed_fixture, Manager


def test_teacher_fairness_precedes_movement_but_preserves_pupil_gaps_and_departure():
    model = cp_model.CpModel()
    choice = model.NewIntVar(0, 5, 'choice')
    keys = ['pupil_gap_total', 'pupil_end_total', 'teacher_gap_maximum', 'teacher_gap_total', 'movement_total']
    values = {key: model.NewIntVar(0, 20, key) for key in keys}
    model.AddAllowedAssignments([choice, *values.values()], [
        [0, 0, 6, 4, 10, 0],  # Keeping the original arrangement has four gaps.
        [1, 0, 6, 2, 6, 5],   # More movement buys a better teacher day.
        [2, 1, 5, 0, 0, 0],   # Never buy improvement with a pupil gap.
        [3, 0, 7, 0, 0, 0],   # Nor with a later pupil departure.
        [4, 0, 6, 2, 8, 0],   # Total teacher gaps precede movement too.
        [5, 0, 6, 3, 3, 0],   # Limit the worst teacher day first.
    ])
    built = SimpleNamespace(model=model, **values, secondary_cost=0, optimize_teacher_gaps=True)
    result = optimize_day_model(built, 3)
    assert result.status_name == 'OPTIMAL'
    assert result.solver.Value(choice) == 1
    assert result.optimization['maximum_teacher_gap_periods_minimum_proven']
    assert result.optimization['teacher_gap_periods'] == 6


@pytest.mark.parametrize('periods', [3, 5, 7])
def test_model_counts_all_internal_empty_periods_and_no_boundary_waiting(periods):
    # Enumerate every presence pattern, including empty and one-lesson days.
    model = cp_model.CpModel()
    teachers = []; working = {}; expected = []
    for index, cells in enumerate(product((0, 1), repeat=periods)):
        teacher = SimpleNamespace(id=str(index)); teachers.append(teacher)
        for p, value in enumerate(cells): working[teacher.id, 0, p] = value
        occupied = [p for p, value in enumerate(cells) if value]
        expected.append(max(occupied)-min(occupied)+1-len(occupied) if occupied else 0)
    result = teacher_gap_objectives(model, teachers, working, 0, periods)
    solver = cp_model.CpSolver()
    solver.parameters.num_search_workers = 1
    solver.parameters.max_time_in_seconds = 5
    assert solver.Solve(model) == cp_model.OPTIMAL
    assert solver.Value(result.total) == sum(expected)
    assert solver.Value(result.maximum) == max(expected)


def test_actual_co_teacher_is_counted_without_inventing_absent_primary():
    entries = [ScheduleEntry(assignment_id='R', teacher_id='ACTUAL', co_teacher_id='SUPPORT',
        subject_id='S', section_id='C', slot=dict(day='Monday', period=p)) for p in [1, 6]]
    metrics = teacher_gap_metrics(entries, 'Monday')
    assert metrics['teacher_gap_periods'] == 8 and metrics['maximum_teacher_gap_periods'] == 4
    assert teacher_gap_metrics(entries, 'Tuesday')['teacher_gap_periods'] == 0
    assert {r['teacher_id'] for r in metrics['teacher_gap_details']} == {'ACTUAL', 'SUPPORT'}


def test_acceptance_recomputes_teacher_gaps_and_rejects_forged_quality():
    data = mixed_fixture()
    response = generate_emergency(dict(day='Monday', absent_section_ids=['A'], time_budget_seconds=5), Manager(data))
    assert response['status'] == 'ok', response
    plan = EmergencyPlan.model_validate(response['emergency_plan'])
    restored = checked_plan(data, plan)
    assert restored.validation['teacher_gap_periods'] == plan.validation['optimization']['teacher_gap_periods']
    plan.validation['optimization']['maximum_teacher_gap_periods'] += 1
    with pytest.raises(ValueError, match='στοιχεία βελτιστοποίησης'):
        checked_plan(data, plan)
