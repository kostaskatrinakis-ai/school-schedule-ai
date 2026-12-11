import unittest

from src.services.section_identity import generate_section_id, prepare_section_rows
from src.state_manager import StateManager


class TestSectionIdentity(unittest.TestCase):
    def test_generate_section_id_from_name_and_grade(self):
        generated = generate_section_id("Α1 ΓΕΝΙΚΗΣ", "1", existing_ids=set())
        self.assertEqual(generated, "A1")

    def test_generate_split_language_suffix_from_name(self):
        generated = generate_section_id("A1 ΓΑΛΛΙΚΑ", "1", existing_ids={"A1"})
        self.assertEqual(generated, "A1_FR")

    def test_prepare_section_rows_keeps_existing_ids_and_generates_missing(self):
        rows = prepare_section_rows(
            [
                {"id": "A1", "name": "Α1 ΓΕΝΙΚΗΣ", "grade": "1", "count": 24},
                {"id": "", "name": "Α2 ΓΕΝΙΚΗΣ", "grade": "1", "count": 23},
            ]
        )
        self.assertEqual(rows[0]["id"], "A1")
        self.assertEqual(rows[1]["id"], "A2")

    def test_prepare_section_rows_infers_teaching_group_from_group_fields(self):
        rows = prepare_section_rows(
            [
                {
                    "id": "GRP_A1_A2_FR_GYM_A1_A2_ΓΑΛΛΙΚΑ",
                    "name": "A1+A2 ΓΑΛΛΙΚΑ",
                    "grade": "1",
                    "count": 24,
                    "is_teaching_group": False,
                    "member_section_ids": "A1, A2",
                    "parallel_group_id": "LANG_A1_A2",
                    "group_subject_ids": "FR_GYM",
                }
            ]
        )

        self.assertTrue(rows[0]["is_teaching_group"])
        self.assertEqual(rows[0]["member_section_ids"], ["A1", "A2"])
        self.assertEqual(rows[0]["group_subject_ids"], ["FR_GYM"])

    def test_prepare_section_rows_infers_teaching_group_from_generated_id(self):
        rows = prepare_section_rows(
            [
                {
                    "id": "GRP_A1_A2_FR_GYM_A1_A2_ΓΑΛΛΙΚΑ",
                    "name": "A1+A2 ΓΑΛΛΙΚΑ",
                    "grade": "1",
                    "count": 24,
                },
                {
                    "id": "GRP_A1_A2_DE_GYM_A1_A2_ΓΕΡΜΑΝΙΚΑ",
                    "name": "A1+A2 ΓΕΡΜΑΝΙΚΑ",
                    "grade": "1",
                    "count": 23,
                    "is_teaching_group": False,
                },
            ]
        )

        self.assertTrue(all(row["is_teaching_group"] for row in rows))
        self.assertTrue(all(row["member_section_ids"] == ["A1", "A2"] for row in rows))
        self.assertEqual([row["group_subject_ids"] for row in rows], [["FR_GYM"], ["DE_GYM"]])
        self.assertEqual({row["parallel_group_id"] for row in rows}, {"LANG_A1_A2"})

    def test_state_manager_update_sections_blocks_new_legacy_split_authoring(self):
        manager = StateManager()
        original_sections = list(manager.data.sections)
        try:
            with self.assertRaises(ValueError):
                manager.update_sections_from_dicts(
                    [
                        {"id": "", "name": "Α1 ΓΕΝΙΚΗΣ", "grade": "1", "count": 25},
                        {"id": "", "name": "Α1 ΓΑΛΛΙΚΑ", "grade": "1", "count": 12},
                    ]
                )
            section_ids = [section.id for section in manager.data.sections]
            self.assertNotIn("A1_FR", section_ids)
        finally:
            manager.data.sections = original_sections
            manager.save_data(manager.data)


if __name__ == "__main__":
    unittest.main()
