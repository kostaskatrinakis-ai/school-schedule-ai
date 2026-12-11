"""Equivalent repeated lessons must not invalidate a feasible emergency."""
import pytest

from src.data_models import EmergencyPlan
from src.services import emergency_workflow as workflow
from src.services.emergency_occurrences import schedule_of
from tests.services.test_emergency_day_repair import MemoryManager, fixture


def repeated_fixture():
    data = fixture()
    entries = [entry.model_copy(deep=True) for entry in data.base_schedule.entries()]
    for entry in entries:
        if entry.assignment_id == "Q1" and entry.slot.day.value == "Monday":
            entry.slot.period = 2
    extra = next(entry for entry in entries if entry.assignment_id == "Q2" and entry.slot.day.value == "Monday").model_copy(deep=True)
    extra.slot.period = 1
    entries.append(extra)
    data.teaching_requirements[1].hours_per_week = 3
    data.base_schedule = schedule_of(entries)
    data.sync_legacy_from_core()
    return data


@pytest.mark.parametrize("corrupt_count", [False, True])
def test_repeated_lessons_realign_but_incorrect_solver_counts_are_rejected(monkeypatch, corrupt_count):
    data = repeated_fixture()
    build = workflow.build_day_model
    optimize = workflow.optimize_day_model

    def swapped(*args, **kwargs):
        built = build(*args, **kwargs)
        for i in range(built.fixed_count, len(built.entries)):
            original = built.entries[i].slot.period
            for _, pi, var in built.options[i]:
                built.model.Add(var == int(pi + 1 == 4 - original))
        return built

    def damaged(*args, **kwargs):
        solved = optimize(*args, **kwargs)
        solved.optimization["moved_surviving_lessons"] += 1
        return solved

    monkeypatch.setattr(workflow, "build_day_model", swapped)
    if corrupt_count:
        monkeypatch.setattr(workflow, "optimize_day_model", damaged)
    original = data.model_dump_json()
    response = workflow.generate_emergency(dict(day="Monday", absent_teacher_ids=["T1"], time_budget_seconds=3), MemoryManager(data))
    assert data.model_dump_json() == original
    if corrupt_count:
        assert response["solver_status"] == "VALIDATION_FAILED", response
        return
    assert response["status"] == "ok", response
    plan = EmergencyPlan.model_validate(response["emergency_plan"])
    workflow.checked_plan(data, plan)
    assert sorted(entry.slot.period for entry in plan.repaired_schedule.entries()) == [1, 3]
    assert plan.validation["moved_surviving_lessons"] == 0
    assert plan.validation["optimization"]["moved_surviving_lessons"] == 0
    assert plan.validation["optimization"]["solver_occurrence_movements"] == 2
    assert not plan.validation["optimization"]["movement_minimum_proven"]
