"""Tests για ICS και FET exports."""
import unittest
from datetime import date
from xml.etree import ElementTree as ET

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
from src.services.calendar_export import build_fet_xml, build_ics_calendar
from src.solver_engine import SchoolScheduler, apply_solution_to_input


def _solved_input() -> SchoolScheduleInput:
    data = SchoolScheduleInput(
        school_name="7ο Γυμνάσιο Παραδείγματος",
        teachers=[Teacher(id="T1", name="Παπαδόπουλος", max_weekly_hours=20)],
        subjects=[Subject(id="MATH", name="Μαθηματικά")],
        sections=[Section(id="A1", name="Α1", grade="1")],
        rooms=[Room(id="R1", name="Αίθουσα 1", room_type=RoomType.CLASSROOM)],
        assignments=[
            Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=2),
        ],
        constraints=[],
        days=[Day.MONDAY, Day.TUESDAY],
        periods_per_day=4,
    )
    result = SchoolScheduler(data).solve()
    assert result.feasible, result.diagnostics
    apply_solution_to_input(data, result, overwrite=True)
    # Ο περιορισμός προστίθεται μετά το solve: χρειάζεται μόνο για το
    # FET ConstraintTeacherNotAvailableTimes, όχι για τη λύση.
    data.constraints = [
        TeacherConstraint(
            teacher_id="T1",
            constraint_type=ConstraintType.UNAVAILABLE,
            day=Day.MONDAY,
            period=1,
            is_hard=True,
        )
    ]
    data.sync_core_from_legacy()
    return data


class TestICSExport(unittest.TestCase):
    def test_full_calendar_contains_weekly_events(self):
        data = _solved_input()
        ics_text, event_count = build_ics_calendar(data, scope="all", anchor_day=date(2026, 6, 8))
        self.assertEqual(event_count, 2)
        self.assertIn("BEGIN:VCALENDAR", ics_text)
        self.assertIn("RRULE:FREQ=WEEKLY;BYDAY=", ics_text)
        self.assertIn("Μαθηματικά", ics_text)
        self.assertIn("END:VCALENDAR", ics_text)

    def test_teacher_scope_filters_events(self):
        data = _solved_input()
        _, event_count = build_ics_calendar(data, scope="teacher", target_id="T1", anchor_day=date(2026, 6, 8))
        self.assertEqual(event_count, 2)
        _, none_count = build_ics_calendar(data, scope="teacher", target_id="MISSING", anchor_day=date(2026, 6, 8))
        self.assertEqual(none_count, 0)

    def test_invalid_scope_rejected(self):
        data = _solved_input()
        with self.assertRaises(ValueError):
            build_ics_calendar(data, scope="room")
        with self.assertRaises(ValueError):
            build_ics_calendar(data, scope="teacher")


class TestFETExport(unittest.TestCase):
    def test_fet_xml_structure(self):
        data = _solved_input()
        fet_text, activity_count = build_fet_xml(data)
        self.assertEqual(activity_count, 2)
        self.assertTrue(fet_text.startswith('<?xml version="1.0" encoding="UTF-8"?>'))

        root = ET.fromstring(fet_text.split("<!DOCTYPE fet>\n", 1)[1])
        self.assertEqual(root.tag, "fet")
        self.assertEqual(root.findtext("Institution_Name"), "7ο Γυμνάσιο Παραδείγματος")
        self.assertEqual(root.findtext("Days_List/Number_of_Days"), "2")
        self.assertEqual(len(root.findall("Activities_List/Activity")), 2)

        first_activity = root.find("Activities_List/Activity")
        self.assertEqual(first_activity.findtext("Teacher"), "Παπαδόπουλος")
        self.assertEqual(first_activity.findtext("Students"), "Α1")
        self.assertEqual(first_activity.findtext("Total_Duration"), "2")

        unavailable = root.find("Time_Constraints_List/ConstraintTeacherNotAvailableTimes")
        self.assertIsNotNone(unavailable)
        self.assertEqual(unavailable.findtext("Teacher"), "Παπαδόπουλος")
        self.assertEqual(unavailable.findtext("Not_Available_Time/Day"), "Δευτέρα")
        self.assertEqual(unavailable.findtext("Not_Available_Time/Hour"), "1")

        rooms = root.findall("Rooms_List/Room")
        self.assertEqual(len(rooms), 1)
        self.assertEqual(rooms[0].findtext("Name"), "Αίθουσα 1")


if __name__ == "__main__":
    unittest.main()
