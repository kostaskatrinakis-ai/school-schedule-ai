import unittest

from src.data_models import EmergencyPlan
from src.domain.external_school import TeacherWorkloadTarget
from src.services.emergency_workflow import generate_emergency, accept_emergency
from tests.services.test_emergency_fixed_daily_rules import fixture, MemoryManager


class EmergencyPreferencePolicyTests(unittest.TestCase):
    def generate(self, data, **changes):
        return generate_emergency(dict(day='Monday', solver_workers=1, time_budget_seconds=2, **changes), MemoryManager(data))

    def test_full_and_partial_absence_suspend_every_soft_rule_without_editing_regular_rules(self):
        for changes in [dict(absent_teacher_ids=['OTHER']), dict(absent_teacher_periods={'T': [1]})]:
            data = fixture(dict(constraint_type='teacher_start_period', period=1))
            data.constraints[0].is_hard = False
            original = data.model_dump_json()
            result = self.generate(data, **changes)
            self.assertEqual(result['status'], 'ok', result.get('errors'))
            self.assertEqual([r['rule_id'] for r in result['emergency_plan']['validation']['ignored_preferences']], ['DAILY'])
            self.assertFalse(result['emergency_plan']['validation']['rules'])
            self.assertEqual(data.model_dump_json(), original)
            plan = result['emergency_plan']; plan['validation'] = {}; plan['diagnostics'] = []
            manager = MemoryManager(data)
            accepted = accept_emergency(dict(emergency_plan=plan), manager)
            self.assertTrue(accepted['saved'], accepted.get('errors'))
            self.assertEqual([r['rule_id'] for r in accepted['emergency_plan']['validation']['ignored_preferences']], ['DAILY'])
            self.assertTrue(any('παρακάμφθηκαν' in m for m in accepted['emergency_plan']['diagnostics']))
            self.assertEqual(manager.data.constraints, data.constraints)

    def test_no_teacher_absence_keeps_preferences_in_the_day_search(self):
        data = fixture(dict(constraint_type='teacher_start_period', period=1))
        data.constraints[0].is_hard = False
        result = self.generate(data)
        self.assertEqual(result['status'], 'ok', result.get('errors'))
        audit = result['emergency_plan']['validation']
        self.assertFalse(audit['ignored_preferences'])
        self.assertEqual(audit['rules'][0]['rule_id'], 'DAILY')
        self.assertFalse(audit['rules'][0]['is_hard'])

    def test_hard_rules_cannot_be_disguised_as_ignored_preferences(self):
        data = fixture(dict(constraint_type='teacher_start_period', period=1))
        result = self.generate(data, absent_teacher_periods={'T': [1]})
        self.assertEqual(result['solver_status'], 'INFEASIBLE')
        self.assertNotIn('emergency_plan', result)

    def test_unsupported_soft_form_does_not_block_an_absence_repair(self):
        data = fixture(dict(constraint_type='teacher_section_day', section_id='A', day='Tuesday'))
        data.constraints[0].is_hard = False
        result = self.generate(data, absent_teacher_ids=['OTHER'])
        self.assertEqual(result['status'], 'ok', result.get('errors'))
        self.assertEqual(self.generate(data)['solver_status'], 'INVALID_INPUT')

    def test_external_daily_workload_preference_is_suspended_but_hard_target_is_not(self):
        data = fixture(); data.constraints = []
        data.teacher_workload_targets = [TeacherWorkloadTarget(teacher_id='T', daily_hours=3, hard=False)]
        result = self.generate(data, absent_teacher_ids=['OTHER'])
        self.assertEqual(result['status'], 'ok', result.get('errors'))
        self.assertEqual(result['emergency_plan']['validation']['ignored_preferences'][0]['kind'], 'daily_workload_target')
        self.assertEqual(len(EmergencyPlan.model_validate(result['emergency_plan']).repaired_schedule.entries()), 2)
        data.teacher_workload_targets[0].hard = True
        self.assertEqual(self.generate(data, absent_teacher_ids=['OTHER'])['solver_status'], 'INFEASIBLE')


if __name__ == '__main__': unittest.main()
