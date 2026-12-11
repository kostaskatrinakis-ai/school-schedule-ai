import unittest

from src.services.teacher_identity import prepare_teacher_rows
from src.state_manager import StateManager


class TestTeacherIdentity(unittest.TestCase):
    def test_prepare_teacher_rows_generates_missing_ids(self):
        rows = prepare_teacher_rows(
            [
                {"id": "", "name": "Παπαδόπουλος Γιώργος", "specialty": "ΠΕ02", "max_weekly_hours": 23},
                {"id": "", "name": "Παπαδόπουλος Γιώργος", "specialty": "ΠΕ02", "max_weekly_hours": 21},
            ]
        )

        self.assertTrue(rows[0]["id"])
        self.assertTrue(rows[1]["id"])
        self.assertNotEqual(rows[0]["id"], rows[1]["id"])

    def test_prepare_teacher_rows_keeps_existing_ids(self):
        rows = prepare_teacher_rows(
            [
                {"id": "PAPADOPOULOS_G", "name": "Παπαδόπουλος Γιώργος", "specialty": "ΠΕ02", "max_weekly_hours": 23},
            ]
        )

        self.assertEqual(rows[0]["id"], "PAPADOPOULOS_G")

    def test_state_manager_update_teachers_generates_ids(self):
        manager = StateManager()
        original_teachers = list(manager.data.teachers)
        try:
            manager.update_teachers_from_dicts(
                [
                    {"id": "", "name": "Παπαδόπουλος Γιώργος", "specialty": "ΠΕ02", "max_weekly_hours": 23},
                    {"id": "", "name": "Ιωάννου Μαρία", "specialty": "ΠΕ03", "max_weekly_hours": 21},
                ]
            )
            teacher_ids = [teacher.id for teacher in manager.data.teachers]
            self.assertEqual(len(teacher_ids), 2)
            self.assertTrue(all(teacher_id for teacher_id in teacher_ids))
        finally:
            manager.data.teachers = original_teachers
            manager.save_data(manager.data)


if __name__ == "__main__":
    unittest.main()
