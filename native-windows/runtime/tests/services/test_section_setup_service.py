import unittest
from types import SimpleNamespace

from src.services.section_setup_service import (
    build_custom_teaching_groups,
    build_general_sections_for_grade,
    build_language_teaching_groups,
    build_stem_teaching_groups,
    convert_legacy_language_sections,
)


class TestSectionSetupService(unittest.TestCase):
    def test_build_general_sections_for_grade_distributes_students(self):
        rows = build_general_sections_for_grade(
            grade_num="1",
            total_students=74,
            max_students_per_section=27,
        )

        self.assertEqual([row["id"] for row in rows], ["A1", "A2", "A3"])
        self.assertEqual([row["count"] for row in rows], [25, 25, 24])
        self.assertEqual(sum(row["count"] for row in rows), 74)

    def test_build_language_teaching_groups_from_base_sections(self):
        member_sections = [
            SimpleNamespace(id="A1", grade="1", count=25),
            SimpleNamespace(id="A2", grade="1", count=25),
        ]

        rows = build_language_teaching_groups(
            member_sections,
            french_count=26,
            german_count=24,
        )

        self.assertEqual(len(rows), 2)
        self.assertTrue(all(bool(row.get("is_teaching_group")) for row in rows))
        self.assertTrue(all(row.get("member_section_ids") == ["A1", "A2"] for row in rows))
        self.assertEqual([row.get("group_subject_ids") for row in rows], [["FR_GYM"], ["DE_GYM"]])
        self.assertEqual(sum(int(row.get("count", 0) or 0) for row in rows), 50)
        self.assertEqual(len({str(row.get("parallel_group_id", "") or "") for row in rows}), 1)

    def test_build_language_teaching_groups_names_combined_member_sections(self):
        member_sections = [
            SimpleNamespace(id="Γ1", grade="3", count=25),
            SimpleNamespace(id="Γ2", grade="3", count=25),
        ]

        rows = build_language_teaching_groups(
            member_sections,
            french_count=25,
            german_count=25,
        )

        self.assertEqual([row["name"] for row in rows], ["Γ1+Γ2 (Γαλλικά)", "Γ1+Γ2 (Γερμανικά)"])
        self.assertTrue(all(row["member_section_ids"] == ["Γ1", "Γ2"] for row in rows))
        self.assertEqual([row["group_subject_ids"] for row in rows], [["FR_GYM"], ["DE_GYM"]])
        self.assertEqual({row["parallel_group_id"] for row in rows}, {"LANG_Γ1_Γ2"})

    def test_build_stem_teaching_groups_from_single_base_section(self):
        member_sections = [SimpleNamespace(id="B1", grade="2", count=24)]

        rows = build_stem_teaching_groups(
            member_sections,
            technology_count=12,
            it_count=12,
        )

        self.assertEqual(len(rows), 2)
        self.assertEqual([row["group_subject_ids"] for row in rows], [["IT_GYM", "TECH_GYM"], ["IT_GYM", "TECH_GYM"]])
        self.assertEqual(sum(int(row.get("count", 0) or 0) for row in rows), 24)
        self.assertTrue(all(row.get("member_section_ids") == ["B1"] for row in rows))
        self.assertIn("Α ομάδα", rows[0]["name"])
        self.assertIn("Β ομάδα", rows[1]["name"])

    def test_build_custom_teaching_groups_parallel_split(self):
        member_sections = [SimpleNamespace(id="B1", grade="2", count=24)]

        rows = build_custom_teaching_groups(
            member_sections,
            custom_group_specs=[
                {"subject_id": "MUSIC", "label": "Μουσική"},
                {"subject_id": "ART", "label": "Καλλιτεχνικά"},
            ],
            custom_counts=[10, 14],
            parallel_group_id="SPLIT_B1",
        )

        self.assertEqual(len(rows), 2)
        self.assertEqual([row["group_subject_ids"] for row in rows], [["MUSIC"], ["ART"]])
        self.assertEqual([row["count"] for row in rows], [10, 14])
        self.assertTrue(all(row.get("parallel_group_id") == "SPLIT_B1" for row in rows))
        self.assertTrue(all(row.get("member_section_ids") == ["B1"] for row in rows))

    def test_convert_legacy_language_sections_keeps_rows_without_base_section(self):
        rows, remapped_section_ids, _ = convert_legacy_language_sections(
            [
                {"id": "A1_FR", "name": "A1 Γαλλικά", "grade": "1", "count": 12},
                {"id": "A1_DE", "name": "A1 Γερμανικά", "grade": "1", "count": 13},
            ]
        )

        self.assertEqual(remapped_section_ids, {})
        self.assertEqual({row["id"] for row in rows}, {"A1_FR", "A1_DE"})


if __name__ == "__main__":
    unittest.main()
