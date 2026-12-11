import unittest
from types import SimpleNamespace

from src.services.teaching_group_builder import (
    build_second_language_group_rows,
    build_stem_split_group_rows,
)


class TestTeachingGroupBuilder(unittest.TestCase):
    def test_build_second_language_group_rows_creates_parallel_pair(self):
        sections = [
            SimpleNamespace(id="A1", grade="1", count=24),
            SimpleNamespace(id="A2", grade="1", count=22),
        ]

        rows = build_second_language_group_rows(sections, count_overrides=[20, 26])

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["parallel_group_id"], "LANG_A1_A2")
        self.assertEqual(rows[1]["parallel_group_id"], "LANG_A1_A2")
        self.assertEqual(rows[0]["group_subject_ids"], ["FR_GYM"])
        self.assertEqual(rows[1]["group_subject_ids"], ["DE_GYM"])
        self.assertEqual(rows[0]["count"], 20)
        self.assertEqual(rows[1]["count"], 26)
        self.assertEqual(rows[0]["member_section_ids"], ["A1", "A2"])
        self.assertIn("Γαλλικά", rows[0]["name"])
        self.assertIn("Γερμανικά", rows[1]["name"])

    def test_build_second_language_group_rows_keeps_member_counts(self):
        sections = [
            SimpleNamespace(id="Γ1", grade="3", count=25),
            SimpleNamespace(id="Γ2", grade="3", count=25),
        ]

        rows = build_second_language_group_rows(
            sections,
            member_count_overrides=[
                {"Γ1": 12, "Γ2": 14},
                {"Γ1": 13, "Γ2": 11},
            ],
        )

        self.assertEqual(rows[0]["count"], 26)
        self.assertEqual(rows[1]["count"], 24)
        self.assertEqual(rows[0]["member_student_counts"], {"Γ1": 12, "Γ2": 14})
        self.assertEqual(rows[1]["member_student_counts"], {"Γ1": 13, "Γ2": 11})

    def test_build_stem_split_group_rows_uses_stem_subjects(self):
        sections = [SimpleNamespace(id="A1", grade="1", count=24)]

        rows = build_stem_split_group_rows(sections)

        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["parallel_group_id"], "STEM_A1")
        self.assertEqual(rows[1]["parallel_group_id"], "STEM_A1")
        self.assertEqual(rows[0]["group_subject_ids"], ["IT_GYM", "TECH_GYM", "HOME_ECON_GYM"])
        self.assertEqual(rows[1]["group_subject_ids"], ["IT_GYM", "TECH_GYM", "HOME_ECON_GYM"])
        self.assertEqual(rows[0]["count"] + rows[1]["count"], 24)


if __name__ == "__main__":
    unittest.main()
