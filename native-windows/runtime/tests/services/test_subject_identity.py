import unittest

from src.services.subject_identity import prepare_subject_rows
from src.state_manager import StateManager


class TestSubjectIdentity(unittest.TestCase):
    def test_prepare_subject_rows_generates_missing_ids(self):
        rows = prepare_subject_rows(
            [
                {"id": "", "name": "Μαθηματικά", "is_lab": False},
                {"id": "", "name": "Μαθηματικά", "is_lab": False},
            ],
            school_type="gymnasium",
        )

        self.assertTrue(rows[0]["id"])
        self.assertTrue(rows[1]["id"])
        self.assertNotEqual(rows[0]["id"], rows[1]["id"])
        self.assertTrue(rows[0]["id"].endswith("_GYM"))

    def test_prepare_subject_rows_keeps_existing_ids(self):
        rows = prepare_subject_rows(
            [
                {"id": "MATH_GYM", "name": "Μαθηματικά", "is_lab": False},
            ],
            school_type="gymnasium",
        )

        self.assertEqual(rows[0]["id"], "MATH_GYM")

    def test_state_manager_update_subjects_generates_ids(self):
        manager = StateManager()
        original_subjects = list(manager.data.subjects)
        try:
            manager.update_subjects_from_dicts(
                [
                    {"id": "", "name": "Μαθηματικά", "is_lab": False},
                    {"id": "", "name": "Τεχνολογία", "is_lab": True},
                ]
            )
            subject_ids = [subject.id for subject in manager.data.subjects]
            self.assertEqual(len(subject_ids), 2)
            self.assertTrue(all(subject_id for subject_id in subject_ids))
        finally:
            manager.data.subjects = original_subjects
            manager.save_data(manager.data)


if __name__ == "__main__":
    unittest.main()
