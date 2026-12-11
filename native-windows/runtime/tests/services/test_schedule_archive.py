import os
import tempfile
import unittest

from src.data_models import (
    Day,
    EmergencyPlan,
    ScheduleEntry,
    ScheduledAssignment,
    SchoolScheduleInput,
    Section,
    Subject,
    Teacher,
    TeachingRequirement,
    TimeSlot,
    WeeklySchedule,
)
from src.services.schedule_archive import (
    archive_base_schedule,
    archive_emergency_plan,
    delete_schedule_archive,
    list_schedule_archives,
    read_archive_payload,
    resolve_archive_path,
    restore_base_schedule_archive,
    restore_emergency_plan_archive,
    ScheduleArchiveError,
)


class TestScheduleArchive(unittest.TestCase):
    def _schedule(self, day: Day = Day.MONDAY, period: int = 1) -> WeeklySchedule:
        return WeeklySchedule(
            scheduled_assignments=[
                ScheduledAssignment(
                    requirement_id="REQ_MATH",
                    entries=[
                        ScheduleEntry(
                            assignment_id="REQ_MATH",
                            teacher_id="T_MATH",
                            subject_id="MATH",
                            section_id="A1",
                            slot=TimeSlot(day=day, period=period),
                            room_id="R1",
                        )
                    ],
                )
            ]
        )

    def _data(self, *, schedule=None, emergency_plans=None) -> SchoolScheduleInput:
        return SchoolScheduleInput(
            school_name="Test School",
            sections=[Section(id="A1", name="A1", grade="1", count=24)],
            subjects=[Subject(id="MATH", name="Μαθηματικά")],
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
            teaching_requirements=[
                TeachingRequirement(
                    id="REQ_MATH",
                    teacher_id="T_MATH",
                    subject_id="MATH",
                    section_id="A1",
                    hours_per_week=1,
                    room_id="R1",
                )
            ],
            base_schedule=schedule if schedule is not None else self._schedule(),
            emergency_plans=emergency_plans or [],
        )

    def test_base_schedule_archive_round_trips_from_xlsx(self):
        data = self._data()

        with tempfile.TemporaryDirectory() as temp_dir:
            record = archive_base_schedule(
                data,
                action="accepted_base_schedule",
                archive_root=temp_dir,
            )

            self.assertIsNotNone(record)
            self.assertTrue(record.path.exists())
            self.assertIn("regular_", record.filename)

            listed = list_schedule_archives(kind="base", archive_root=temp_dir)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0].entry_count, 1)

            payload = read_archive_payload(record.path)
            self.assertEqual(payload["kind"], "base")
            self.assertEqual(payload["metadata"]["school_name"], "Test School")

            restored = restore_base_schedule_archive(self._data(schedule=WeeklySchedule()), record.path)
            self.assertEqual(len(restored.base_schedule.entries()), 1)
            entry = restored.base_schedule.entries()[0]
            self.assertEqual(entry.slot.day, Day.MONDAY)
            self.assertEqual(entry.slot.period, 1)
            self.assertEqual(restored.assignments[0].schedule_entries[0]["room_id"], "R1")

    def test_emergency_plan_archive_restores_and_replaces_by_id(self):
        plan = EmergencyPlan(
            id="EMG_TEST",
            day=Day.TUESDAY,
            repaired_schedule=self._schedule(day=Day.TUESDAY, period=2),
        )
        data = self._data(emergency_plans=[plan])

        with tempfile.TemporaryDirectory() as temp_dir:
            record = archive_emergency_plan(
                data,
                plan,
                action="accepted_emergency_schedule",
                archive_root=temp_dir,
            )

            self.assertIsNotNone(record)
            self.assertTrue(record.path.exists())
            self.assertIn("emergency_", record.filename)

            listed = list_schedule_archives(kind="emergency", archive_root=temp_dir)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0].plan_id, "EMG_TEST")

            restored, restored_plan = restore_emergency_plan_archive(self._data(emergency_plans=[]), record.path)
            self.assertEqual(restored_plan.id, "EMG_TEST")
            self.assertEqual(len(restored.emergency_plans), 1)
            self.assertEqual(restored.emergency_plans[0].repaired_schedule.entries()[0].slot.period, 2)

            old_plan = EmergencyPlan(
                id="EMG_TEST",
                day=Day.MONDAY,
                repaired_schedule=self._schedule(day=Day.MONDAY, period=1),
            )
            replaced, _ = restore_emergency_plan_archive(self._data(emergency_plans=[old_plan]), record.path)
            self.assertEqual(len(replaced.emergency_plans), 1)
            self.assertEqual(replaced.emergency_plans[0].day, Day.TUESDAY)
            self.assertEqual(replaced.emergency_plans[0].repaired_schedule.entries()[0].slot.period, 2)

    def test_delete_schedule_archive_is_limited_to_archive_root(self):
        data = self._data()

        with tempfile.TemporaryDirectory() as temp_dir:
            record = archive_base_schedule(
                data,
                action="accepted_base_schedule",
                archive_root=temp_dir,
            )

            deleted = delete_schedule_archive(record.path, archive_root=temp_dir)
            self.assertEqual(deleted.filename, record.filename)
            self.assertFalse(record.path.exists())
            self.assertEqual(list_schedule_archives(archive_root=temp_dir), [])

            outside_path = tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False)
            outside_path.close()
            try:
                with self.assertRaises(ScheduleArchiveError):
                    resolve_archive_path(outside_path.name, archive_root=temp_dir)
            finally:
                os.unlink(outside_path.name)


if __name__ == "__main__":
    unittest.main()
