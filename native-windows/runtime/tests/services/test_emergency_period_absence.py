import unittest
from src.data_models import EmergencyPlan
from src.services.emergency_workflow import generate_emergency, checked_plan, accept_emergency, refine_emergency
from src.services.emergency_validation import validate_day_candidate
from tests.services.test_emergency_day_repair import fixture, MemoryManager, EmergencyDayRepairTests


class PeriodAbsenceTests(unittest.TestCase):
    def test_moves_original_lessons_to_sixth_and_seventh_without_losing_hours(self):
        data = fixture()
        data.schedule_frame.periods_per_day = 7
        entries = data.base_schedule.entries()
        # Same teacher has two lessons in the selected day and returns at period 6.
        entries[1].slot.day = entries[0].slot.day
        entries[1].slot.period = 2
        data.sync_legacy_from_core()
        before = data.model_dump(mode='json')
        manager = MemoryManager(data)
        result = generate_emergency(dict(day='Monday', target_date='2026-10-19',
            absent_teacher_periods={'T1': [1, 2, 3, 4, 5]}, allow_day_extension=True,
            solver_workers=1, time_budget_seconds=3), manager)
        self.assertEqual(result['status'], 'ok', result)
        plan = EmergencyPlan.model_validate(result['emergency_plan'])
        self.assertEqual(sorted(e.slot.period for e in plan.repaired_schedule.entries() if e.teacher_id == 'T1'), [6, 7])
        self.assertEqual(len(plan.repaired_schedule.entries()), 3)
        self.assertEqual(data.model_dump(mode='json'), before)
        self.assertEqual(plan.target_date, '2026-10-19')
        self.assertEqual(checked_plan(data, plan).absent_teacher_periods, {'T1': [1, 2, 3, 4, 5]})
        self.assertTrue(accept_emergency({'emergency_plan': plan.model_dump(mode='json')}, manager)['saved'])
        renewed = refine_emergency({'emergency_plan': plan.model_dump(mode='json'), 'feedback': 'νέα αναζήτηση'}, manager)
        self.assertEqual(renewed['emergency_plan']['absent_teacher_periods'], plan.absent_teacher_periods)
        self.assertTrue(renewed['emergency_plan']['allow_day_extension'])

    def test_first_two_periods_remain_absent_and_every_occurrence_survives(self):
        manager = MemoryManager(fixture())
        result = generate_emergency(dict(day='Monday', absent_teacher_periods={'T1': [1, 2]}, time_budget_seconds=2), manager)
        self.assertEqual(result['status'], 'ok', result)
        plan = EmergencyPlan.model_validate(result['emergency_plan'])
        self.assertEqual(len(plan.repaired_schedule.entries()), 2)
        lesson = next(e for e in plan.repaired_schedule.entries() if e.teacher_id == 'T1')
        self.assertEqual(lesson.slot.period, 3)
        lesson.slot.period = 1
        with self.assertRaisesRegex(ValueError, 'απουσίας'):
            checked_plan(manager.data, plan)

    def test_invalid_absence_and_date_are_rejected(self):
        for extra in [dict(absent_teacher_periods={'T1': []}), dict(absent_teacher_periods={'T1': [0]}),
                      dict(absent_teacher_periods={'T1': [True]}), dict(absent_teacher_periods={'UNKNOWN': [1]}),
                      dict(absent_teacher_periods={'T1': [1]}, absent_teacher_ids=['T1']),
                      dict(target_date='2026-10-20'), dict(allow_day_extension='yes')]:
            result = generate_emergency(dict(day='Monday', **extra), MemoryManager(fixture()))
            self.assertEqual(result['solver_status'], 'INVALID_INPUT', extra)

    def test_insufficient_hours_reports_infeasible_without_cancelling_partial_absence(self):
        result = generate_emergency(dict(day='Monday', absent_teacher_periods={'T1': [1, 2, 3, 4]},
            allow_day_extension=True, time_budget_seconds=2), MemoryManager(fixture()))
        self.assertEqual(result['solver_status'], 'INFEASIBLE', result)
        self.assertNotIn('emergency_plan', result)

    def test_partial_co_teacher_absence_keeps_primary_lesson(self):
        data = fixture()
        for entry in data.base_schedule.entries():
            if entry.teacher_id == 'T1': entry.co_teacher_id = 'EAE'
        data.sync_legacy_from_core()
        result = generate_emergency(dict(day='Monday', absent_teacher_periods={'EAE': [1, 2]}, time_budget_seconds=2), MemoryManager(data))
        self.assertEqual(result['status'], 'ok', result)
        entry = next(e for a in result['emergency_plan']['repaired_schedule']['scheduled_assignments'] for e in a['entries'] if e['teacher_id'] == 'T1')
        self.assertEqual((entry['co_teacher_id'], entry['slot']['period']), (None, 1))

    def test_uncovered_complement_has_exact_name_period_and_count(self):
        data = EmergencyDayRepairTests().grouped_fixture()
        result = generate_emergency(dict(day='Monday', absent_teacher_ids=['T1'], time_budget_seconds=2), MemoryManager(data))
        self.assertEqual(result['status'], 'ok', result)
        gaps = result['emergency_plan']['supervision_gaps']
        self.assertTrue(any(g['group_name'] == 'Α1 ομάδα13' and g['student_count'] == 13 and g['period'] == 1 for g in gaps), gaps)


if __name__ == '__main__': unittest.main()
