import unittest

from src.data_models import Assignment, Section
from src.teaching_group_logic import build_section_name_by_id, build_sections_by_id, effective_section_hours


class TestTeachingGroupLogic(unittest.TestCase):
    def test_effective_section_hours_counts_parallel_teaching_groups_once_per_base_section(self):
        sections = [
            Section(id="A1", name="A1", grade="1", count=24),
            Section(id="A2", name="A2", grade="1", count=24),
            Section(
                id="GRP_A1_A2_FR",
                name="A1+A2 Γαλλικά",
                grade="1",
                count=12,
                is_teaching_group=True,
                member_section_ids=["A1", "A2"],
                parallel_group_id="LANG_A1A2",
                group_subject_ids=["2LANG_GYM"],
            ),
            Section(
                id="GRP_A1_A2_DE",
                name="A1+A2 Γερμανικά",
                grade="1",
                count=12,
                is_teaching_group=True,
                member_section_ids=["A1", "A2"],
                parallel_group_id="LANG_A1A2",
                group_subject_ids=["2LANG_GYM"],
            ),
        ]
        assignments = [
            Assignment(id="A1_CORE", teacher_id="T1", subject_id="CORE", section_id="A1", hours_per_week=31),
            Assignment(id="FR", teacher_id="T2", subject_id="2LANG_GYM", section_id="GRP_A1_A2_FR", hours_per_week=2),
            Assignment(id="DE", teacher_id="T3", subject_id="2LANG_GYM", section_id="GRP_A1_A2_DE", hours_per_week=2),
        ]

        self.assertEqual(
            effective_section_hours(
                "A1",
                assignments,
                sections_by_id=build_sections_by_id(sections),
                section_name_by_id=build_section_name_by_id(sections),
            ),
            33,
        )
        self.assertEqual(
            effective_section_hours(
                "A2",
                assignments,
                sections_by_id=build_sections_by_id(sections),
                section_name_by_id=build_section_name_by_id(sections),
            ),
            2,
        )


if __name__ == "__main__":
    unittest.main()
