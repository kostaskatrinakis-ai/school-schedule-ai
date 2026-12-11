import unittest

from src.split_language_logic import FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID
from src.ui.subjects_page import (
    _build_second_language_editor_rows,
    _merge_specific_subject_rows,
    _merge_subject_rows,
    _partition_subject_rows,
)


class TestSubjectsPageHelpers(unittest.TestCase):
    def test_partition_subject_rows_separates_selected_grade_and_custom(self):
        rows = [
            {"id": "REL_GYM", "name": "Θρησκευτικά", "is_lab": False},
            {"id": "ODYSSEY_GYM", "name": "Οδύσσεια", "is_lab": False},
            {"id": "ILIAD_GYM", "name": "Ιλιάδα", "is_lab": False},
            {"id": "MOD_LANG_GYM", "name": "Νεοελληνική Γλώσσα", "is_lab": False},
            {"id": "CUSTOM_GYM", "name": "Όμιλος Ρομποτικής", "is_lab": False},
        ]

        grade_rows, custom_rows, hidden_rows = _partition_subject_rows(rows, "gymnasium", "A")

        self.assertEqual([row["id"] for row in grade_rows], ["REL_GYM", "ODYSSEY_GYM", "MOD_LANG_GYM"])
        self.assertEqual([row["id"] for row in custom_rows], ["CUSTOM_GYM"])
        self.assertEqual([row["id"] for row in hidden_rows], ["ILIAD_GYM"])

    def test_merge_subject_rows_preserves_hidden_grade_subjects(self):
        all_rows = [
            {"id": "REL_GYM", "name": "Θρησκευτικά", "is_lab": False},
            {"id": "ODYSSEY_GYM", "name": "Οδύσσεια", "is_lab": False},
            {"id": "ILIAD_GYM", "name": "Ιλιάδα", "is_lab": False},
            {"id": "CUSTOM_GYM", "name": "Όμιλος Ρομποτικής", "is_lab": False},
        ]
        original_grade_rows = [
            {"id": "REL_GYM", "name": "Θρησκευτικά", "is_lab": False},
            {"id": "ODYSSEY_GYM", "name": "Οδύσσεια", "is_lab": False},
        ]
        updated_grade_rows = [
            {"id": "REL_GYM", "name": "Θρησκευτικά Νέα", "is_lab": False},
            {"id": "ODYSSEY_GYM", "name": "Οδύσσεια", "is_lab": False},
        ]
        original_custom_rows = [
            {"id": "CUSTOM_GYM", "name": "Όμιλος Ρομποτικής", "is_lab": False},
        ]
        updated_custom_rows = [
            {"id": "CUSTOM_GYM", "name": "Όμιλος Ρομποτικής", "is_lab": False},
            {"id": "CUSTOM_GYM_2", "name": "Project Lab", "is_lab": False},
        ]

        merged_rows = _merge_subject_rows(
            all_rows,
            original_grade_rows,
            updated_grade_rows,
            original_custom_rows,
            updated_custom_rows,
        )

        merged_names_by_id = {row["id"]: row["name"] for row in merged_rows}
        self.assertEqual(merged_names_by_id["REL_GYM"], "Θρησκευτικά Νέα")
        self.assertEqual(merged_names_by_id["ILIAD_GYM"], "Ιλιάδα")
        self.assertEqual(merged_names_by_id["CUSTOM_GYM"], "Όμιλος Ρομποτικής")
        self.assertEqual(merged_names_by_id["CUSTOM_GYM_2"], "Project Lab")

    def test_partition_subject_rows_hides_second_language_variants_from_custom(self):
        rows = [
            {"id": "REL_GYM", "name": "Θρησκευτικά", "is_lab": False},
            {"id": FRENCH_LANGUAGE_SUBJECT_ID, "name": "Γαλλικά", "is_lab": False},
            {"id": GERMAN_LANGUAGE_SUBJECT_ID, "name": "Γερμανικά", "is_lab": False},
            {"id": "CUSTOM_GYM", "name": "Όμιλος Ρομποτικής", "is_lab": False},
        ]

        grade_rows, custom_rows, hidden_rows = _partition_subject_rows(rows, "gymnasium", "A")

        self.assertEqual([row["id"] for row in grade_rows], ["REL_GYM"])
        self.assertEqual([row["id"] for row in custom_rows], ["CUSTOM_GYM"])
        self.assertEqual(
            [row["id"] for row in hidden_rows],
            [FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID],
        )

    def test_build_second_language_editor_rows_defaults_to_both_variants(self):
        rows = []

        editor_rows = _build_second_language_editor_rows(rows, "BOTH")

        self.assertEqual(
            [row["id"] for row in editor_rows],
            [FRENCH_LANGUAGE_SUBJECT_ID, GERMAN_LANGUAGE_SUBJECT_ID],
        )

    def test_merge_specific_subject_rows_replaces_language_rows_without_touching_others(self):
        all_rows = [
            {"id": "REL_GYM", "name": "Θρησκευτικά", "is_lab": False},
            {"id": FRENCH_LANGUAGE_SUBJECT_ID, "name": "Γαλλικά", "is_lab": False},
        ]
        updated_rows = [
            {"id": FRENCH_LANGUAGE_SUBJECT_ID, "name": "Γαλλικά Νέα", "is_lab": False},
            {"id": GERMAN_LANGUAGE_SUBJECT_ID, "name": "Γερμανικά", "is_lab": False},
        ]

        merged_rows = _merge_specific_subject_rows(all_rows, updated_rows)
        names_by_id = {row["id"]: row["name"] for row in merged_rows}

        self.assertEqual(names_by_id["REL_GYM"], "Θρησκευτικά")
        self.assertEqual(names_by_id[FRENCH_LANGUAGE_SUBJECT_ID], "Γαλλικά Νέα")
        self.assertEqual(names_by_id[GERMAN_LANGUAGE_SUBJECT_ID], "Γερμανικά")


if __name__ == "__main__":
    unittest.main()
