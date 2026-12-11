"""Emergency cover by the existing co-teacher preserves lessons and constraints."""
from src.data_models import EmergencyPlan
from src.services.emergency_workflow import generate_emergency, checked_plan
from tests.services.test_emergency_day_repair import fixture, MemoryManager
import pytest


def data_with_cover():
    data = fixture()
    data.teaching_requirements[0].is_co_teaching = True
    data.teaching_requirements[0].co_teacher_id = 'EAE'
    for entry in data.base_schedule.entries():
        if entry.assignment_id == 'Q1': entry.co_teacher_id = 'EAE'
    data.sync_legacy_from_core()
    return data


def generate(data, **options):
    return generate_emergency(dict(day='Monday', absent_teacher_ids=['T1'],
        time_budget_seconds=3, **options), MemoryManager(data))


def test_replacement_obeys_own_partial_absence_and_cannot_be_tampered():
    data = data_with_cover()
    result = generate(data, absent_teacher_periods={'EAE': [1, 2]})
    assert result['status'] == 'ok', result
    plan = EmergencyPlan.model_validate(result['emergency_plan'])
    entry = next(e for e in plan.repaired_schedule.entries() if e.assignment_id == 'Q1')
    assert (entry.teacher_id, entry.co_teacher_id, entry.slot.period) == ('EAE', None, 3)
    checked_plan(data, plan)
    entry.teacher_id = 'T2'
    with pytest.raises(ValueError): checked_plan(data, plan)


def test_unavailable_replacement_cannot_generate_an_unsafe_plan():
    result = generate(data_with_cover(), absent_teacher_periods={'EAE': [1, 2, 3, 4]})
    assert result['solver_status'] == 'INFEASIBLE'


def test_both_absent_or_room_closed_still_cancel():
    for options in [dict(absent_teacher_ids=['T1', 'EAE']),
                    dict(absent_teacher_ids=['T1'], unavailable_room_ids=['R1'])]:
        result = generate_emergency(dict(day='Monday', time_budget_seconds=3, **options), MemoryManager(data_with_cover()))
        assert result['status'] == 'ok', result
        plan = EmergencyPlan.model_validate(result['emergency_plan'])
        assert all(e.assignment_id != 'Q1' for e in plan.repaired_schedule.entries())


def test_replacement_conflicts_with_own_other_lesson():
    data = data_with_cover()
    data.teaching_requirements[1].teacher_id = 'EAE'
    for e in data.base_schedule.entries():
        if e.assignment_id == 'Q2': e.teacher_id = 'EAE'
    data.sync_legacy_from_core()
    result = generate(data)
    assert result['status'] == 'ok', result
    entries = EmergencyPlan.model_validate(result['emergency_plan']).repaired_schedule.entries()
    assert len(entries) == 2
    assert len({e.slot.period for e in entries}) == 2
    assert all(e.teacher_id == 'EAE' for e in entries)
