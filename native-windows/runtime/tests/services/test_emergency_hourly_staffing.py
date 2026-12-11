"""Regressions for actual staffing, not just feasible lesson counts."""
import pytest
from src.data_models import EmergencyPlan
from src.services.emergency_workflow import generate_emergency, checked_plan
from src.services.emergency_occurrences import snapshot_occurrences
from src.services.emergency_staffing import staffed_entry, align_staffed_occurrences
from tests.services.test_emergency_primary_replacement import data_with_cover
from tests.services.test_emergency_day_repair import MemoryManager


def run(data, partial):
    result = generate_emergency(dict(day='Monday', absent_teacher_periods=partial,
        time_budget_seconds=3, solver_workers=1), MemoryManager(data))
    assert result['status'] == 'ok', result
    plan = EmergencyPlan.model_validate(result['emergency_plan'])
    checked_plan(data, plan)
    return plan


def test_hourly_primary_covered_and_support_not_double_booked():
    data = data_with_cover()
    data.teaching_requirements[1].teacher_id = 'EAE'
    for e in data.base_schedule.entries():
        if e.assignment_id == 'Q2': e.teacher_id = 'EAE'
    data.sync_legacy_from_core()
    before = data.model_dump_json()
    plan = run(data, {'T1': [1, 2]})
    rows = plan.repaired_schedule.entries()
    covered = next(e for e in rows if e.assignment_id == 'Q1')
    assert (covered.teacher_id, covered.co_teacher_id, covered.slot.period) == ('EAE', None, 1)
    assert len({e.slot.period for e in rows}) == len(rows)
    assert any(row['kind'] == 'primary_replaced' and row['replacement_teacher_id'] == 'EAE' for row in plan.changes)
    assert before == data.model_dump_json()


def test_primary_returns_when_late_lesson_moves_earlier():
    data = data_with_cover()
    data.schedule_frame.periods_per_day = 7
    for e in data.base_schedule.entries():
        if e.assignment_id == 'Q1' and e.slot.day.value == 'Monday': e.slot.period = 7
    data.sync_legacy_from_core()
    plan = run(data, {'T1': [6, 7]})
    entry = next(e for e in plan.repaired_schedule.entries() if e.assignment_id == 'Q1')
    assert entry.slot.period in [1, 2]
    assert (entry.teacher_id, entry.co_teacher_id) == ('T1', 'EAE')
    entry.teacher_id, entry.co_teacher_id = 'EAE', None
    with pytest.raises(ValueError): checked_plan(data, plan)


def test_both_hourly_absent_moves_to_mutually_available_hour():
    plan = run(data_with_cover(), {'T1': [1, 2], 'EAE': [1, 2]})
    e = next(e for e in plan.repaired_schedule.entries() if e.assignment_id == 'Q1')
    assert (e.teacher_id, e.co_teacher_id, e.slot.period) == ('T1', 'EAE', 3)


def test_hourly_cover_does_not_invent_daily_presence():
    data = data_with_cover()
    data.solver_rules.enforce_teacher_daily_presence = True
    plan = run(data, {'T1': [1, 2, 3, 4]})
    assert all(e.teacher_id != 'T1' and e.co_teacher_id != 'T1' for e in plan.repaired_schedule.entries())


def test_staffing_at_each_period_and_forged_loss_of_available_support():
    data = data_with_cover()
    snap = snapshot_occurrences(data, 'Monday', [], [], absent_teacher_periods={'T1': [1], 'EAE': [2]})
    original = next(e for e in snap.surviving if e.assignment_id == 'Q1')
    assert staffed_entry(original, 1, snap.absent_teacher_periods).teacher_id == 'EAE'
    assert staffed_entry(original, 2, snap.absent_teacher_periods).co_teacher_id is None
    assert staffed_entry(original, 3, snap.absent_teacher_periods).co_teacher_id == 'EAE'
    rows = [staffed_entry(e, e.slot.period, snap.absent_teacher_periods) for e in snap.surviving]
    assert align_staffed_occurrences(snap, rows) is not None
    rows[0].teacher_id = 'T2'
    assert align_staffed_occurrences(snap, rows) is None


@pytest.mark.parametrize('allow_extension', [False, True])
def test_seven_period_frame_never_adds_an_eighth_lesson_hour(allow_extension):
    data = data_with_cover()
    data.schedule_frame.periods_per_day = 7
    data.sync_legacy_from_core()
    result = generate_emergency(dict(day='Monday', allow_day_extension=allow_extension,
        absent_teacher_periods={'T1': list(range(1, 8)), 'EAE': list(range(1, 8))},
        time_budget_seconds=3, solver_workers=1), MemoryManager(data))
    assert result['solver_status'] == 'INFEASIBLE', result
    assert 'emergency_plan' not in result
    # Even an otherwise valid candidate cannot be accepted with an eighth hour.
    plan = run(data, {'T1': [6, 7]})
    entry = next(e for e in plan.repaired_schedule.entries() if e.assignment_id == 'Q1')
    entry.slot.period = 8
    with pytest.raises(ValueError): checked_plan(data, plan)
