from __future__ import annotations

import unittest
from datetime import datetime, time
from types import SimpleNamespace

from src.data_models import Day, Room, SchoolScheduleInput, Section, Subject, Teacher
from src.domain.scheduling import (
    ScheduleEntry,
    ScheduleFrame,
    ScheduledAssignment,
    TeachingRequirement,
    TimeSlot,
    WeeklySchedule,
)
from src.ui.live_page import _current_mode_has_active_slot, _current_period, _live_rows


class TestLivePage(unittest.TestCase):
    def _manager(self):
        requirement = TeachingRequirement(
            id="REQ_MATH_A1",
            teacher_id="T1",
            subject_id="MATH",
            section_id="A1",
            hours_per_week=1,
        )
        co_requirement = TeachingRequirement(
            id="REQ_PHYS_A2",
            teacher_id="T1",
            subject_id="PHYS",
            section_id="A2",
            hours_per_week=1,
            is_co_teaching=True,
            co_teacher_id="T2",
        )
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T1", name="Καθηγητής Ένα"),
                Teacher(id="T2", name="Καθηγητής Δύο"),
                Teacher(id="T3", name="Καθηγητής Τρία"),
            ],
            subjects=[
                Subject(id="MATH", name="Μαθηματικά"),
                Subject(id="PHYS", name="Φυσική"),
            ],
            sections=[
                Section(id="A1", name="Α1", grade="A"),
                Section(id="A2", name="Α2", grade="A"),
            ],
            rooms=[Room(id="R1", name="Αίθουσα 101")],
            teaching_requirements=[requirement, co_requirement],
            schedule_frame=ScheduleFrame(days=[Day.MONDAY], periods_per_day=2),
            base_schedule=WeeklySchedule(
                scheduled_assignments=[
                    ScheduledAssignment(
                        requirement_id=requirement.id,
                        entries=[
                            ScheduleEntry(
                                assignment_id=requirement.id,
                                teacher_id=requirement.teacher_id,
                                subject_id=requirement.subject_id,
                                section_id=requirement.section_id,
                                slot=TimeSlot(day=Day.MONDAY, period=1),
                                room_id="R1",
                            )
                        ],
                    ),
                    ScheduledAssignment(
                        requirement_id=co_requirement.id,
                        entries=[
                            ScheduleEntry(
                                assignment_id=co_requirement.id,
                                teacher_id=co_requirement.teacher_id,
                                subject_id=co_requirement.subject_id,
                                section_id=co_requirement.section_id,
                                slot=TimeSlot(day=Day.MONDAY, period=2),
                                room_id="R1",
                                co_teacher_id=co_requirement.co_teacher_id,
                            )
                        ],
                    ),
                ]
            ),
        )
        return SimpleNamespace(data=data)

    def test_live_rows_show_current_teacher_room_subject_and_free_teachers(self):
        rows = _live_rows(self._manager(), Day.MONDAY.value, 1)
        rows_by_teacher = {row["Καθηγητής"]: row for row in rows}

        self.assertEqual(rows_by_teacher["Καθηγητής Ένα"]["Κατάσταση"], "Σε μάθημα")
        self.assertEqual(rows_by_teacher["Καθηγητής Ένα"]["Αίθουσα"], "Αίθουσα 101 (R1)")
        self.assertEqual(rows_by_teacher["Καθηγητής Ένα"]["Τμήμα"], "Α1")
        self.assertEqual(rows_by_teacher["Καθηγητής Ένα"]["Μάθημα"], "Μαθηματικά")
        self.assertEqual(rows_by_teacher["Καθηγητής Δύο"]["Κατάσταση"], "Δεν έχει μάθημα")
        self.assertEqual(rows_by_teacher["Καθηγητής Τρία"]["Κατάσταση"], "Δεν έχει μάθημα")

    def test_live_rows_show_co_teacher_as_active(self):
        rows = _live_rows(self._manager(), Day.MONDAY.value, 2)
        rows_by_teacher = {row["Καθηγητής"]: row for row in rows}

        self.assertEqual(rows_by_teacher["Καθηγητής Ένα"]["Κατάσταση"], "Σε μάθημα")
        self.assertEqual(rows_by_teacher["Καθηγητής Δύο"]["Κατάσταση"], "Σε μάθημα")
        self.assertEqual(rows_by_teacher["Καθηγητής Δύο"]["Σημείωση"], "Συνδιδασκαλία")
        self.assertEqual(rows_by_teacher["Καθηγητής Δύο"]["Μάθημα"], "Φυσική")

    def test_current_period_detects_lesson_and_break(self):
        day, period, label = _current_period(
            datetime(2026, 5, 25, 8, 20),
            [Day.MONDAY.value],
            [1, 2],
            time(8, 15),
            lesson_minutes=45,
            break_minutes=5,
        )
        self.assertEqual(day, Day.MONDAY.value)
        self.assertEqual(period, 1)
        self.assertEqual(label, "08:15 - 09:00")

        _, break_period, break_label = _current_period(
            datetime(2026, 5, 25, 9, 2),
            [Day.MONDAY.value],
            [1, 2],
            time(8, 15),
            lesson_minutes=45,
            break_minutes=5,
        )
        self.assertIsNone(break_period)
        self.assertEqual(break_label, "Διάλειμμα ή κενό ανάμεσα σε διδακτικές ώρες.")

    def test_current_period_uses_seventh_period_bell_time(self):
        day, period, label = _current_period(
            datetime(2026, 5, 25, 13, 50),
            [Day.MONDAY.value],
            [1, 2, 3, 4, 5, 6, 7],
            time(8, 15),
            lesson_minutes=45,
            break_minutes=5,
        )

        self.assertEqual(day, Day.MONDAY.value)
        self.assertEqual(period, 7)
        self.assertEqual(label, "13:30 - 14:10")

        _, closed_period, closed_label = _current_period(
            datetime(2026, 5, 25, 14, 12),
            [Day.MONDAY.value],
            [1, 2, 3, 4, 5, 6, 7],
            time(8, 15),
            lesson_minutes=45,
            break_minutes=5,
        )

        self.assertIsNone(closed_period)
        self.assertEqual(closed_label, "Μετά το τέλος της τελευταίας ώρας (14:10).")

    def test_current_period_returns_closed_on_non_teaching_day(self):
        day, period, label = _current_period(
            datetime(2026, 5, 30, 10, 42),
            [Day.MONDAY.value, Day.TUESDAY.value, Day.WEDNESDAY.value, Day.THURSDAY.value, Day.FRIDAY.value],
            [1, 2],
            time(8, 15),
            lesson_minutes=45,
            break_minutes=5,
        )

        self.assertIsNone(day)
        self.assertIsNone(period)
        self.assertEqual(label, "Σήμερα δεν υπάρχει ημέρα διδασκαλίας στο πρόγραμμα.")
        self.assertFalse(_current_mode_has_active_slot(day, period))

    def test_live_rows_without_current_slot_marks_all_teachers_free(self):
        rows = _live_rows(self._manager(), None, None)

        self.assertEqual(len(rows), 3)
        self.assertTrue(all(row["Κατάσταση"] == "Δεν έχει μάθημα" for row in rows))
        self.assertTrue(all(row["Τμήμα"] == "-" for row in rows))
        self.assertTrue(all(row["Μάθημα"] == "-" for row in rows))
        self.assertEqual(
            {row["Καθηγητής"] for row in rows},
            {"Καθηγητής Ένα", "Καθηγητής Δύο", "Καθηγητής Τρία"},
        )


if __name__ == "__main__":
    unittest.main()
