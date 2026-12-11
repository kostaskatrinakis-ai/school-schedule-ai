"""Cancelled-only rule projection preserves remaining and fixed-day obligations."""
from src.data_models import SchoolScheduleInput, EmergencyPlan
from src.services.emergency_workflow import generate_emergency, checked_plan
from src.services.emergency_occurrences import snapshot_occurrences
from src.services.emergency_cancelled_rules import cancelled_rule_policy
from tests.services.test_emergency_day_repair import fixture, MemoryManager


def data_with_rules():
    data = fixture()
    for e in data.base_schedule.entries():
        if e.assignment_id == 'Q1':
            e.slot.day = data.schedule_frame.days[0]
            e.slot.period = 1 if e.slot.period == 1 else 2
    q1 = [e for e in data.base_schedule.entries() if e.assignment_id == 'Q1']
    q1[1].slot.period = 2
    data.sync_legacy_from_core()
    data.constraints = SchoolScheduleInput.model_validate(dict(data.model_dump(mode='json'), constraints=[
        dict(id='BLOCK', teacher_id='T1', subject_id='S1', section_id='A', constraint_type='teacher_consecutive_subject', min_consecutive_periods=2),
        dict(id='EARLY', scope='global', constraint_type='school_early_finish', max_period=3, min_days=2)
    ])).constraints
    data.sync_legacy_from_core()
    return data


def test_cancelled_only_block_and_empty_day_generate_without_new_lessons():
    data = data_with_rules(); before = data.model_dump_json()
    result = generate_emergency(dict(day='Monday', absent_section_ids=['A'], time_budget_seconds=3), MemoryManager(data))
    assert result['status'] == 'ok', result
    plan = EmergencyPlan.model_validate(result['emergency_plan'])
    assert plan.repaired_schedule.entries() == []
    checked_plan(data, plan)
    overrides, empty, adjustments = cancelled_rule_policy(data, snapshot_occurrences(data, 'Monday', [], [], ['A']))
    assert overrides == {('BLOCK', 'Q1'): 0}
    assert empty == {'Monday'}
    assert before == data.model_dump_json()


def test_remaining_double_block_and_untargeted_days_remain_required():
    data = data_with_rules()
    for e in data.base_schedule.entries():
        if e.assignment_id == 'Q1': e.slot.day = data.schedule_frame.days[1]
    data.sync_legacy_from_core()
    overrides, _, _ = cancelled_rule_policy(data, snapshot_occurrences(data, 'Monday', [], [], ['A']))
    assert overrides == {}
    data.constraints[0].day = data.schedule_frame.days[1]
    assert cancelled_rule_policy(data, snapshot_occurrences(data, 'Monday', [], [], ['A']))[0] == {}


def test_partial_cancellation_caps_only_the_matching_requirement():
    data = data_with_rules()
    q1 = [e for e in data.base_schedule.entries() if e.assignment_id == 'Q1']
    q1[1].room_id = 'R2'
    snap = snapshot_occurrences(data, 'Monday', [], ['R1'])
    overrides, empty, _ = cancelled_rule_policy(data, snap)
    assert overrides == {('BLOCK', 'Q1'): 1}
    assert not empty
    # A preexisting impossible block without a cancellation is never excused.
    assert cancelled_rule_policy(data, snapshot_occurrences(data, 'Monday', [], []))[0] == {}
