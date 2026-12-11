import unittest

from src.data_models import Assignment, Day, SchoolScheduleInput, Section, Subject, Teacher
from src.services.schedule_entry_editor import apply_manual_schedule_move


class TestScheduleEntryEditor(unittest.TestCase):
    def test_manual_move_swaps_conflicting_entry_and_syncs_core(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T1", name="Teacher 1"),
                Teacher(id="T2", name="Teacher 2"),
            ],
            subjects=[
                Subject(id="SUB1", name="Math"),
                Subject(id="SUB2", name="History"),
            ],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(
                    id="ASN1",
                    teacher_id="T1",
                    subject_id="SUB1",
                    section_id="A1",
                    hours_per_week=1,
                    schedule_entries=[{"day": Day.MONDAY.value, "period": 1}],
                ),
                Assignment(
                    id="ASN2",
                    teacher_id="T2",
                    subject_id="SUB2",
                    section_id="A1",
                    hours_per_week=1,
                    schedule_entries=[{"day": Day.TUESDAY.value, "period": 1}],
                ),
            ],
            constraints=[],
            days=[Day.MONDAY, Day.TUESDAY],
            periods_per_day=2,
        )

        changed = apply_manual_schedule_move(
            input_data=data,
            assignment_id="ASN2",
            entry_idx=0,
            day_key=Day.MONDAY.value,
            period=1,
            scope="section",
            visible_section_ids={"A1"},
        )

        self.assertTrue(changed)
        self.assertEqual(data.assignments[1].schedule_entries[0]["day"], Day.MONDAY.value)
        self.assertEqual(data.assignments[0].schedule_entries[0]["day"], Day.TUESDAY.value)
        self.assertEqual(len(data.base_schedule.entries_for_assignment("ASN2")), 1)
        self.assertEqual(data.base_schedule.entries_for_assignment("ASN2")[0].slot.day, Day.MONDAY)
        self.assertEqual(data.base_schedule.entries_for_assignment("ASN1")[0].slot.day, Day.TUESDAY)


if __name__ == "__main__":
    unittest.main()
