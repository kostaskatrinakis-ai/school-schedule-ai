import unittest

from src.data_models import Assignment
from src.split_language_logic import (
    build_split_groups,
    effective_section_hours,
    get_base_section_id,
    get_split_language_code,
    is_shadow_base_two_lang_assignment,
)


class TestSplitLanguageLogic(unittest.TestCase):
    def test_effective_section_hours_uses_max_split_hours(self):
        assignments = [
            Assignment(id="A1_MATH", teacher_id="T1", subject_id="MATH_GYM", section_id="A1", hours_per_week=31),
            Assignment(id="A1_2LANG_BASE", teacher_id="T2", subject_id="2LANG_GYM", section_id="A1", hours_per_week=2),
            Assignment(id="A1_2LANG_FR", teacher_id="T3", subject_id="2LANG_GYM", section_id="A1_FR", hours_per_week=2),
            Assignment(id="A1_2LANG_DE", teacher_id="T4", subject_id="2LANG_GYM", section_id="A1_DE", hours_per_week=2),
        ]

        self.assertEqual(
            effective_section_hours("A1", assignments, section_name_by_id={"A1_FR": "A1 FR", "A1_DE": "A1 DE"}),
            33,
        )

    def test_shadow_base_two_lang_assignment_detection(self):
        assignments = [
            Assignment(id="BASE", teacher_id="T1", subject_id="2LANG_GYM", section_id="A1", hours_per_week=2),
            Assignment(id="FR", teacher_id="T2", subject_id="2LANG_GYM", section_id="A1_FR", hours_per_week=2),
            Assignment(id="DE", teacher_id="T3", subject_id="2LANG_GYM", section_id="A1_DE", hours_per_week=2),
        ]

        self.assertTrue(is_shadow_base_two_lang_assignment(assignments[0], assignments))
        self.assertFalse(is_shadow_base_two_lang_assignment(assignments[1], assignments))
        self.assertFalse(is_shadow_base_two_lang_assignment(assignments[2], assignments))

    def test_effective_section_hours_with_only_one_split_language(self):
        assignments = [
            Assignment(id="B1_BASE", teacher_id="T1", subject_id="MATH_GYM", section_id="B1", hours_per_week=31),
            Assignment(id="B1_2LANG_BASE", teacher_id="T2", subject_id="2LANG_GYM", section_id="B1", hours_per_week=2),
            Assignment(id="B1_2LANG_FR", teacher_id="T3", subject_id="2LANG_GYM", section_id="B1_FR", hours_per_week=2),
        ]

        self.assertEqual(effective_section_hours("B1", assignments), 33)

    def test_build_split_groups_and_identifiers(self):
        assignments = [
            Assignment(id="FR", teacher_id="T2", subject_id="2LANG_GYM", section_id="A2_FR", hours_per_week=2),
            Assignment(id="DE", teacher_id="T3", subject_id="2LANG_GYM", section_id="A2_DE", hours_per_week=2),
        ]
        groups = build_split_groups(assignments)

        self.assertIn("A2", groups)
        self.assertEqual(len(groups["A2"]["FR"]), 1)
        self.assertEqual(len(groups["A2"]["DE"]), 1)
        self.assertEqual(get_split_language_code("A2_FR"), "FR")
        self.assertEqual(get_base_section_id("A2_FR"), "A2")


if __name__ == "__main__":
    unittest.main()
