from datetime import date
import unittest
from unittest.mock import patch
from src.services.emergency_request import prepare_emergency_request
from src.services.timetable_agent_skills import selected_skills, skill_instructions
from tests.services.test_emergency_day_repair import fixture


class EmergencyRequestTests(unittest.TestCase):
    def setUp(self):
        self.data = fixture()
        self.data.teachers[0].name = 'Κατρινάκης Κωνσταντίνος'

    def parse(self, text, today=date(2026, 10, 18)):
        return prepare_emergency_request(self.data, {'text': text}, today=today)

    def test_exact_user_phrase_and_greek_number_variants(self):
        for hours in ['της 2 πρωτες ωρες', 'τις δύο πρώτες ώρες', 'την 1η και 2η ώρα', 'από 1η μέχρι την 2η ώρα']:
            result = self.parse('αυριο θα λειπει ο κατρινακης ' + hours + ' βγαλε ενα εκτακτο προγραμμα')
            self.assertEqual(result['status'], 'ok', result)
            self.assertEqual(result['payload']['day'], 'Monday')
            self.assertEqual(result['payload']['target_date'], '2026-10-19')
            self.assertEqual(result['payload']['absent_teacher_ids'], [])
            self.assertEqual(result['payload']['absent_teacher_periods'], {'T1': [1, 2]})
            self.assertTrue(result['payload']['allow_day_extension'])
            self.assertFalse(result['saved'])

    def test_ambiguous_hours_or_name_do_not_start_a_solver(self):
        for text in ['αύριο δεν θα λείπει ο Κατρινάκης', 'αύριο Κατρινάκης 1η ώρα και απουσία τμήματος Α1', 'αύριο Κατρινάκης λίγες ώρες', 'Κατρινάκης τις 2 πρώτες ώρες', 'αύριο Κατρινάκης 8η ώρα']:
            self.assertNotIn('payload', self.parse(text), text)
        self.data.teachers[1].name = 'Κατρινάκης Νίκος'
        self.assertNotIn('payload', self.parse('αύριο Κατρινάκης 1η ώρα'))

    def test_weekend_not_silently_mapped_to_monday(self):
        self.assertNotIn('payload', self.parse('αύριο Κατρινάκης 1η ώρα', date(2026, 10, 16)))

    def test_invalid_period_ranges_are_rejected_before_allocation(self):
        maximum = self.data.schedule_frame.periods_per_day
        invalid_hours = [
            'τις 1000000000 πρώτες ώρες',
            'από 1 έως 1000000000 ώρα',
            'τις 0 πρώτες ώρες',
            'από 0 έως 2 ώρα',
            'από 3 έως 1 ώρα',
            f'από 1 έως {maximum + 1} ώρα',
            'τις ' + '9' * 5000 + ' πρώτες ώρες',
        ]
        # A regression must fail safely instead of allocating the enormous list.
        with patch('src.services.emergency_request.range', create=True,
                   side_effect=AssertionError('Invalid hours must not allocate a range')):
            for hours in invalid_hours:
                with self.subTest(hours=hours[:80]):
                    result = self.parse('αύριο Κατρινάκης ' + hours)
                    self.assertEqual(result['status'], 'needs_clarification')
                    self.assertNotIn('payload', result)
                    self.assertFalse(result['saved'])

    def test_last_valid_period_is_included_in_bounded_ranges(self):
        maximum = self.data.schedule_frame.periods_per_day
        for hours, expected in [
            (f'τις {maximum} πρώτες ώρες', list(range(1, maximum + 1))),
            (f'από {maximum} έως {maximum} ώρα', [maximum]),
        ]:
            with self.subTest(hours=hours):
                result = self.parse('αύριο Κατρινάκης ' + hours)
                self.assertEqual(result['status'], 'ok', result)
                self.assertEqual(result['payload']['absent_teacher_periods'], {'T1': expected})

    def test_full_day_remains_distinct(self):
        result = self.parse('αύριο Κατρινάκης όλη την ημέρα')
        self.assertEqual(result['payload']['absent_teacher_ids'], ['T1'])
        self.assertEqual(result['payload']['absent_teacher_periods'], {})

    def test_skills_are_routed_and_loaded_for_the_users_phrase(self):
        names = selected_skills('αύριο θα λείπει ο Κατρινάκης τις 2 πρώτες ώρες βγάλε έκτακτο')
        self.assertIn('school-emergency', names)
        self.assertIn('school-reasoning', names)
        instructions = skill_instructions(names)
        self.assertIn('absent_teacher_periods', instructions)
        self.assertIn('Critic', instructions)
        self.assertIn('prepare-emergency-request', instructions)

    def test_real_cli_accepts_request_and_reads_its_payload(self):
        import tempfile, pathlib, shutil, subprocess, sys, json
        runtime = pathlib.Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            (root / 'scripts').mkdir()
            shutil.copy2(runtime / 'scripts/timetable_agent_control.py', root / 'scripts/timetable_agent_control.py')
            # A scoped code copy works on both macOS and Windows without symlink privileges.
            shutil.copytree(runtime / 'src', root / 'src', ignore=shutil.ignore_patterns('__pycache__'))
            (root / 'school_data.json').write_text(self.data.model_dump_json(), encoding='utf-8')
            result = subprocess.run([sys.executable, '-X', 'utf8', '-B', str(root / 'scripts/timetable_agent_control.py'), 'prepare-emergency-request'],
                input=json.dumps({'text': '2026-10-19 Κατρινάκης τις 2 πρώτες ώρες'}, ensure_ascii=False), text=True,
                encoding='utf-8', capture_output=True, timeout=30)
            self.assertTrue(result.stdout.strip(), f"{result.returncode}: {result.stderr}")
            value = json.loads(result.stdout)
            self.assertEqual(value['payload']['absent_teacher_periods'], {'T1': [1, 2]}, value)
            self.assertFalse(value['saved'])
