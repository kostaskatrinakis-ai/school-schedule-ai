"""An immutable weekday must not make an otherwise valid day repair impossible."""
import copy
import unittest

from src.data_models import SchoolScheduleInput, EmergencyPlan
from src.domain.scheduling import ScheduleEntry
from src.services.emergency_occurrences import schedule_of
from src.services.emergency_rule_audit import audit_registered_rules
from src.services.emergency_validation import validate_day_candidate
from src.services.emergency_workflow import generate_emergency, accept_emergency


def fixture(rule=None):
    data = SchoolScheduleInput.model_validate(dict(
        schedule_frame=dict(days=['Monday', 'Tuesday'], periods_per_day=4),
        teachers=[dict(id=t, name=t) for t in ['T', 'OTHER']],
        sections=[dict(id='A', name='A', grade='1', count=20)],
        subjects=[dict(id='S', name='S'), dict(id='O', name='O')],
        teaching_requirements=[dict(id='Q', teacher_id='T', section_id='A', subject_id='S', hours_per_week=4),
                               dict(id='R', teacher_id='OTHER', section_id='A', subject_id='O', hours_per_week=2)],
        constraints=[dict(id='DAILY', scope='teacher', teacher_id='T', is_hard=True,
                          **(rule or dict(constraint_type='teacher_max_gaps', max_gaps=0)))],
        solver_rules=dict(enforce_teacher_daily_presence=False, enforce_max_continuous=False,
                          enforce_different_days_for_short_subjects=False, solver_workers=1)))
    data.base_schedule = schedule_of([
        ScheduleEntry(assignment_id=q, teacher_id=t, subject_id=s, section_id='A', slot=dict(day=d, period=p))
        for d in ['Monday', 'Tuesday'] for q, t, s, p in
        [('Q', 'T', 'S', 1), ('R', 'OTHER', 'O', 2), ('Q', 'T', 'S', 3)]])
    data.sync_legacy_from_core()
    return data


class MemoryManager:
    def __init__(self, data): self.data = data; self.saves = 0
    def load_data(self): return self.data.model_copy(deep=True)
    def save_data(self, data): self.data = data.model_copy(deep=True); self.saves += 1


def generate(data):
    return generate_emergency(dict(day='Monday', absent_teacher_ids=['OTHER'],
                                   time_budget_seconds=2, solver_workers=1), MemoryManager(data))


class FixedDailyRulesTests(unittest.TestCase):
    def test_gap_on_fixed_tuesday_is_reported_while_monday_is_repaired(self):
        data = fixture(); original = data.model_dump_json()
        result = generate(data)
        self.assertEqual(result['status'], 'ok', result.get('errors'))
        plan = EmergencyPlan.model_validate(result['emergency_plan'])
        self.assertEqual(sorted(e.slot.period for e in plan.repaired_schedule.entries()), [1, 2])
        evidence = plan.validation['fixed_daily_rule_adjustments']
        self.assertEqual([(r['rule_id'], r['day'], r['original_violation_units']) for r in evidence], [('DAILY', 'Tuesday', 1)])
        self.assertEqual(audit_registered_rules(data, data.base_schedule)[0]['violation_units'], 2)
        self.assertEqual(data.model_dump_json(), original)
        # A receipt cannot suppress the evidence: acceptance recomputes it.
        receipt = copy.deepcopy(result['emergency_plan']); receipt['validation'] = {}; receipt['diagnostics'] = []
        manager = MemoryManager(data)
        accepted = accept_emergency(dict(emergency_plan=receipt), manager)
        self.assertTrue(accepted['saved'], accepted.get('errors'))
        self.assertEqual(manager.data.base_schedule, data.base_schedule)
        self.assertEqual(accepted['emergency_plan']['validation']['fixed_daily_rule_adjustments'], evidence)

    def test_selected_day_gap_remains_hard_and_cannot_be_hidden_by_a_forged_receipt(self):
        data = fixture(); result = generate(data)
        plan = EmergencyPlan.model_validate(result['emergency_plan'])
        plan.repaired_schedule.entries()[-1].slot.period = 3
        errors = validate_day_candidate(data, 'Monday', ['OTHER'], [], plan.repaired_schedule)['errors']
        self.assertTrue(any('υποχρεωτικός κανόνας' in error for error in errors), errors)
        plan.validation = {}; manager = MemoryManager(data)
        refused = accept_emergency(dict(emergency_plan=plan.model_dump(mode='json')), manager)
        self.assertFalse(refused['saved']); self.assertEqual(manager.saves, 0)

    def test_only_the_selected_day_is_subject_to_daily_time_bounds(self):
        for rule in [dict(constraint_type='teacher_start_period', period=2),
                     dict(constraint_type='teacher_avoid_first_period'),
                     dict(constraint_type='avoid_first_period')]:
            with self.subTest(rule=rule):
                data = fixture(rule); result = generate(data)
                self.assertEqual(result['status'], 'ok', result.get('errors'))
                entries = EmergencyPlan.model_validate(result['emergency_plan']).repaired_schedule.entries()
                self.assertEqual(sorted(e.slot.period for e in entries), [2, 3])
                self.assertTrue(result['emergency_plan']['validation']['fixed_daily_rule_adjustments'])
        data = fixture(dict(constraint_type='teacher_start_period', period=3))
        self.assertEqual(generate(data)['solver_status'], 'INFEASIBLE')  # Two hours cannot fit the original horizon.

    def test_specific_other_day_rule_cannot_leak_into_selected_day(self):
        for kind in ['teacher_avoid_first_period', 'avoid_first_period', 'avoid_last_period']:
            data = fixture(dict(constraint_type=kind, day='Tuesday'))
            result = generate(data)
            self.assertEqual(result['status'], 'ok', result.get('errors'))
            self.assertEqual(sorted(e.slot.period for e in EmergencyPlan.model_validate(result['emergency_plan']).repaired_schedule.entries()), [1, 2])

    def test_weekly_frequency_and_any_day_target_keep_the_whole_week_context(self):
        data = fixture(dict(constraint_type='teacher_max_period', max_period=2, min_days=2))
        self.assertEqual(generate(data)['solver_status'], 'INFEASIBLE')  # Fixed Tuesday still ends at 3.
        data = fixture(dict(constraint_type='teacher_daily_hours_target', target_hours=2))
        # Monday now has one hour, but Tuesday already satisfies the any-day target.
        entries = data.base_schedule.entries()
        data.base_schedule = schedule_of([e for e in entries if not (e.slot.day.value == 'Monday' and e.slot.period == 3)])
        data.sync_legacy_from_core()
        self.assertEqual(generate(data)['status'], 'ok')
        data.constraints[0].day = data.schedule_frame.days[0]
        self.assertEqual(generate(data)['solver_status'], 'INFEASIBLE')

    def test_max_continuous_policy_does_not_require_repairing_an_immutable_day(self):
        data = fixture(); data.constraints = []
        data.solver_rules.enforce_max_continuous = True; data.solver_rules.max_continuous_hours = 1
        for entry in data.base_schedule.entries():
            if entry.slot.day.value == 'Tuesday':
                if entry.assignment_id == 'Q' and entry.slot.period == 3: entry.slot.period = 2
                elif entry.assignment_id == 'R': entry.slot.period = 3
        data.sync_legacy_from_core()
        result = generate(data)
        self.assertEqual(result['status'], 'ok', result.get('errors'))
        self.assertEqual(sorted(e.slot.period for e in EmergencyPlan.model_validate(result['emergency_plan']).repaired_schedule.entries()), [1, 3])
        self.assertTrue(any(r.get('policy') == 'enforce_max_continuous' and r['day'] == 'Tuesday'
                            for r in result['emergency_plan']['validation']['fixed_daily_rule_adjustments']))

    def test_real_hourly_shortage_is_explained_and_extension_can_make_it_feasible(self):
        data = fixture()
        request = dict(day='Monday', absent_teacher_ids=['OTHER'], absent_teacher_periods={'T': [1, 2]},
                       solver_workers=1, time_budget_seconds=2)
        result = generate_emergency(request, MemoryManager(data))
        self.assertEqual(result['solver_status'], 'INFEASIBLE')
        self.assertTrue(any('απομένουν 2 υποχρεωτικές' in e and 'το πολύ 1' in e for e in result['errors']))
        result = generate_emergency(dict(request, allow_day_extension=True), MemoryManager(data))
        self.assertEqual(result['status'], 'ok', result.get('errors'))
        self.assertEqual(sorted(e.slot.period for e in EmergencyPlan.model_validate(result['emergency_plan']).repaired_schedule.entries()), [3, 4])

    def test_required_first_hour_conflicting_with_absence_is_named(self):
        data = fixture(dict(constraint_type='teacher_start_period', period=1))
        request = dict(day='Monday', absent_teacher_ids=['OTHER'], absent_teacher_periods={'T': [1]},
                       solver_workers=1, time_budget_seconds=2)
        result = generate_emergency(request, MemoryManager(data))
        self.assertEqual(result['solver_status'], 'INFEASIBLE')
        self.assertTrue(any('υποχρεωτικός κανόνας απαιτεί έναρξη την 1η ώρα' in e for e in result['errors']))
        # The same rule marked as a preference must not block the emergency.
        data.constraints[0].is_hard = False
        self.assertEqual(generate_emergency(request, MemoryManager(data))['status'], 'ok')


if __name__ == '__main__': unittest.main()
