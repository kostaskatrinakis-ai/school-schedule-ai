from types import SimpleNamespace

import pytest
from ortools.sat.python import cp_model
from pydantic import ValidationError

from src.data_models import SchoolScheduleInput
from src.domain.constraints import TeacherConstraint
from src.domain.enums import ConstraintType
from src.services.teacher_gap_preferences import set_teacher_gap_preference
from src.solvers.gap_policies import add_gap_policies
from src.solvers.ortools_adapter import ORToolsSolverAdapter


def data(hard=True, limit=1):
    return SchoolScheduleInput.model_validate({
        "schedule_frame": {"days": ["Monday", "Tuesday"], "periods_per_day": 5},
        "teachers": [{"id": "T1", "name": "One"}, {"id": "T2", "name": "Two"}],
        "subjects": [{"id": "S", "name": "Subject"}],
        "sections": [{"id": "C", "name": "Class", "grade": "1", "count": 20}],
        "teaching_requirements": [{"id": "R", "teacher_id": "T1", "co_teacher_id": "T2",
            "is_co_teaching": True, "subject_id": "S", "section_id": "C", "hours_per_week": 4}],
        "solver_rules": {"enforce_teacher_daily_presence": False, "avoid_student_gaps": False,
                         "enforce_different_days_for_short_subjects": False},
        "constraints": [{"id": "WEEK", "scope": "teacher", "teacher_id": "T2",
            "constraint_type": "max_gaps_per_week", "max_weekly_gaps": limit,
            "is_hard": hard, "weight": 30}]})


def test_weekly_hard_and_soft_count_both_days():
    for hard in (True, False):
        payload = data(hard)
        model = cp_model.CpModel()
        working = {(tid, di, pi): int(pi in (0, 2)) for tid in ("T1", "T2")
                   for di in range(2) for pi in range(5)}
        ctx = SimpleNamespace(model=model, payload=payload, teacher_working=working,
            num_days=2, num_periods=5, teacher_ids=["T1", "T2"], gap_teacher_ids=None)
        model.Minimize(sum(add_gap_policies(ctx)))
        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = 2
        solver.parameters.num_search_workers = 1
        status = solver.Solve(model)
        if hard:
            assert status == cp_model.INFEASIBLE
        else:
            assert status == cp_model.OPTIMAL
            assert solver.ObjectiveValue() == 30


@pytest.mark.parametrize("weight, hard_cap, expected_late", [(1, False, 0), (10, False, 1), (100, True, 0)])
def test_weight_changes_fairness_tradeoff_and_preserves_hard_limit(weight, hard_cap, expected_late):
    payload = data(limit=0)
    payload.constraints = payload.constraints if hard_cap else []
    payload.solver_rules.optimize_gap_fairness = True
    payload.solver_rules.gap_fairness_weight = weight
    model = cp_model.CpModel()
    late = model.NewBoolVar("late")
    working = {("T1", 0, 0): 1, ("T1", 0, 1): 0, ("T1", 0, 2): 1,
               ("T2", 0, 0): 1, ("T2", 0, 1): 1-late, ("T2", 0, 2): late}
    ctx = SimpleNamespace(model=model, payload=payload, teacher_working=working,
        num_days=1, num_periods=3, teacher_ids=["T1", "T2"], gap_teacher_ids=None)
    model.Minimize(400 * (1 + late) + sum(add_gap_policies(ctx)))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 2
    solver.parameters.num_search_workers = 1
    assert solver.Solve(model) == cp_model.OPTIMAL
    assert solver.Value(late) == expected_late


def test_regular_solver_respects_weekly_coteacher_limit():
    payload = data()
    payload.constraints += [TeacherConstraint(teacher_id="T1", constraint_type=ConstraintType.UNAVAILABLE,
                                              periods=[2, 4, 5])]
    before = payload.model_dump_json()
    hard = ORToolsSolverAdapter().solve(payload=payload, max_time_seconds=2)
    assert not hard.feasible and hard.status == "INFEASIBLE"
    assert payload.model_dump_json() == before
    payload.constraints[0].is_hard = False
    soft_input = payload.model_dump_json()
    soft = ORToolsSolverAdapter().solve(payload=payload, max_time_seconds=2)
    assert soft.feasible, soft.diagnostics
    assert len(soft.assignment_slots["R"]) == 4
    assert payload.model_dump_json() == soft_input


@pytest.mark.parametrize("hard", [True, False])
def test_emergency_weekly_limit_includes_fixed_other_day(hard):
    from src.domain.scheduling import ScheduleEntry
    from src.services.emergency_occurrences import schedule_of
    from src.services.emergency_workflow import generate_emergency
    payload = data(hard)
    payload.constraints.append(TeacherConstraint(teacher_id="T1", constraint_type=ConstraintType.UNAVAILABLE,
                                                periods=[2, 4, 5]))
    payload.base_schedule = schedule_of([ScheduleEntry(assignment_id="R", teacher_id="T1", co_teacher_id="T2",
        subject_id="S", section_id="C", slot={"day": day, "period": period})
        for day in ("Monday", "Tuesday") for period in (1, 3)])
    payload.sync_legacy_from_core()
    manager = SimpleNamespace(data=payload)
    before = payload.model_dump_json()
    result = generate_emergency({"day": "Monday", "time_budget_seconds": 2}, manager, save=False)
    assert payload.model_dump_json() == before
    if hard:
        assert result["solver_status"] == "INFEASIBLE", result
    else:
        assert result["status"] == "ok", result
        plan = result["emergency_plan"]
        from src.data_models import EmergencyPlan
        restored = EmergencyPlan.model_validate(plan)
        from src.services.emergency_occurrences import weekly_overlay
        full_week = weekly_overlay(payload, "Monday", restored.repaired_schedule.entries())
        fixed = [(e.slot.period, e.co_teacher_id) for e in full_week.entries()
                 if e.slot.day.value == "Tuesday"]
        assert fixed == [(1, "T2"), (3, "T2")]


def test_emergency_can_improve_day_to_meet_weekly_limit_and_excludes_absent_coteacher():
    from src.domain.scheduling import ScheduleEntry
    from src.services.emergency_occurrences import schedule_of
    from src.services.emergency_workflow import generate_emergency
    from src.services.emergency_rule_audit import audit_registered_rules
    from src.data_models import EmergencyPlan
    payload = data()
    payload.base_schedule = schedule_of([ScheduleEntry(assignment_id="R", teacher_id="T1", co_teacher_id="T2",
        subject_id="S", section_id="C", slot={"day": day, "period": period})
        for day in ("Monday", "Tuesday") for period in (1, 3)])
    payload.sync_legacy_from_core()
    for absent in ([], ["T2"]):
        before = payload.model_dump_json()
        result = generate_emergency({"day": "Monday", "absent_teacher_ids": absent,
                                     "time_budget_seconds": 2}, SimpleNamespace(data=payload), save=False)
        assert result["status"] == "ok", result
        from src.services.emergency_occurrences import weekly_overlay
        repaired_day = EmergencyPlan.model_validate(result["emergency_plan"]).repaired_schedule
        schedule = weekly_overlay(payload, "Monday", repaired_day.entries())
        fixed = [(e.slot.period, e.co_teacher_id) for e in schedule.entries() if e.slot.day.value == "Tuesday"]
        assert fixed == [(1, "T2"), (3, "T2")]
        if absent:
            assert all(e.co_teacher_id is None for e in schedule.entries() if e.slot.day.value == "Monday")
        audit = next(r for r in audit_registered_rules(payload, schedule) if r["rule_id"] == "WEEK")
        assert audit["violation_units"] == 0
        assert payload.model_dump_json() == before


def test_preferences_keep_zero_and_independent_daily_weekly_limits():
    original = data()
    original.constraints = []
    daily, _ = set_teacher_gap_preference(original, {"teacher_id": "T1", "mode": "max_gaps", "max_per_day": 0})
    weekly, _ = set_teacher_gap_preference(daily, {"teacher_id": "T1", "mode": "max_weekly_gaps", "value": 2})
    assert len(weekly.constraints) == 2
    assert weekly.constraints[0].desired_gaps == 0
    assert weekly.constraints[1].max_weekly_gaps == 2
    again, _ = set_teacher_gap_preference(weekly, {"teacher_id": "T1", "mode": "max_weekly_gaps", "value": 1})
    assert again.constraints[1].id == weekly.constraints[1].id
    assert original.constraints == []
    with pytest.raises(ValueError):
        set_teacher_gap_preference(original, {"teacher_id": "MISSING", "mode": "max_gaps"})


def test_weekly_rule_requires_limit_and_rejects_daily_shape():
    with pytest.raises(ValidationError):
        TeacherConstraint(teacher_id="T1", constraint_type=ConstraintType.MAX_GAPS_PER_WEEK)
    with pytest.raises(ValidationError):
        TeacherConstraint(teacher_id="T1", constraint_type=ConstraintType.MAX_GAPS_PER_WEEK,
                          max_weekly_gaps=1, day="Monday")
