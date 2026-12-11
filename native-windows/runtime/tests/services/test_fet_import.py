"""Tests για FET import — roundtrip με τον δικό μας exporter."""
import tempfile
import unittest
from pathlib import Path

from src.data_models import (
    Assignment,
    ConstraintType,
    Day,
    Room,
    RoomType,
    SchoolScheduleInput,
    Section,
    Subject,
    Teacher,
    TeacherConstraint,
)
from src.services.calendar_export import build_fet_xml
from src.services.fet_import import parse_fet_file


def _sample_input() -> SchoolScheduleInput:
    return SchoolScheduleInput(
        school_name="7ο Γυμνάσιο Παραδείγματος",
        teachers=[
            Teacher(id="T1", name="Παπαδόπουλος", max_weekly_hours=20),
            Teacher(id="T2", name="Νικολάου", max_weekly_hours=18),
        ],
        subjects=[Subject(id="MATH", name="Μαθηματικά"), Subject(id="PHYS", name="Φυσική")],
        sections=[
            Section(id="A1", name="Α1", grade="1", student_count=22),
            Section(id="A2", name="Α2", grade="1", student_count=21),
        ],
        rooms=[Room(id="R1", name="Αίθουσα 1", room_type=RoomType.CLASSROOM, capacity=25)],
        assignments=[
            Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=3),
            Assignment(id="ASN2", teacher_id="T2", subject_id="PHYS", section_id="A2", hours_per_week=2),
        ],
        constraints=[
            TeacherConstraint(
                teacher_id="T1",
                constraint_type=ConstraintType.UNAVAILABLE,
                day=Day.MONDAY,
                periods=[1, 2],
                is_hard=True,
            )
        ],
        days=[Day.MONDAY, Day.TUESDAY, Day.WEDNESDAY],
        periods_per_day=6,
    )


class TestFETRoundtrip(unittest.TestCase):
    def test_export_then_import_preserves_structure(self):
        data = _sample_input()
        data.sync_core_from_legacy()
        fet_text, _ = build_fet_xml(data)

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "school.fet"
            path.write_text(fet_text, encoding="utf-8")
            imported = parse_fet_file(path)

        self.assertEqual(imported.school_name, "7ο Γυμνάσιο Παραδείγματος")
        self.assertEqual(imported.days, ["Monday", "Tuesday", "Wednesday"])
        self.assertEqual(imported.periods_per_day, 6)
        self.assertEqual(len(imported.teachers), 2)
        self.assertEqual(len(imported.subjects), 2)
        self.assertEqual(len(imported.sections), 2)
        self.assertEqual(len(imported.rooms), 1)

        # Τα ids διατηρούνται μέσω των Comments του exporter.
        self.assertEqual({t["id"] for t in imported.teachers}, {"T1", "T2"})
        self.assertEqual({s["id"] for s in imported.sections}, {"A1", "A2"})

        # Οι αναθέσεις αθροίζονται σωστά σε ώρες/εβδομάδα.
        hours_by_pair = {
            (row["teacher_id"], row["section_id"]): row["hours_per_week"]
            for row in imported.assignments
        }
        self.assertEqual(hours_by_pair[("T1", "A1")], 3)
        self.assertEqual(hours_by_pair[("T2", "A2")], 2)

        # Ο περιορισμός μη-διαθεσιμότητας επέστρεψε.
        self.assertEqual(len(imported.constraints), 1)
        constraint = imported.constraints[0]
        self.assertEqual(constraint["teacher_id"], "T1")
        self.assertEqual(constraint["day"], "Monday")
        self.assertEqual(constraint["periods"], [1, 2])
        self.assertTrue(constraint["is_hard"])

    def test_invalid_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "junk.fet"
            path.write_text("<html>not fet</html>", encoding="utf-8")
            with self.assertRaises(ValueError):
                parse_fet_file(path)

    def test_missing_file_raises(self):
        with self.assertRaises(ValueError):
            parse_fet_file("/nonexistent/path/file.fet")


if __name__ == "__main__":
    unittest.main()
