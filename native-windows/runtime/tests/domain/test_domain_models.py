import unittest

from src.data_models import Assignment, Day, EmergencyPlan, SchoolScheduleInput, SolveResult, TeachingRequirement


class _ExternalWeeklySchedule:
    def __init__(self):
        self._payload = {
            "scheduled_assignments": [
                {
                    "requirement_id": "ASN1",
                    "entries": [
                        {
                            "assignment_id": "ASN1",
                            "teacher_id": "T1",
                            "subject_id": "SUB1",
                            "section_id": "A1",
                            "slot": {"day": "Monday", "period": 1},
                        }
                    ],
                }
            ]
        }

    def model_dump(self, mode="json"):
        return dict(self._payload)


class TestDomainModels(unittest.TestCase):
    def test_teaching_requirement_validates_co_teaching(self):
        with self.assertRaises(ValueError):
            TeachingRequirement(
                id="REQ1",
                teacher_id="T1",
                subject_id="SUB1",
                section_id="A1",
                hours_per_week=2,
                is_co_teaching=True,
            )

    def test_school_schedule_input_migrates_legacy_assignments(self):
        data = SchoolScheduleInput(
            teachers=[],
            subjects=[],
            sections=[],
            assignments=[
                Assignment(
                    id="ASN1",
                    teacher_id="T1",
                    subject_id="SUB1",
                    section_id="A1",
                    hours_per_week=2,
                    schedule_entries=[{"day": "Monday", "period": 1}, {"day": "Tuesday", "period": 2}],
                )
            ],
            constraints=[],
            days=[Day.MONDAY, Day.TUESDAY],
            periods_per_day=3,
        )

        data.sync_core_from_legacy()

        self.assertEqual(len(data.teaching_requirements), 1)
        self.assertEqual(data.teaching_requirements[0].id, "ASN1")
        self.assertEqual(len(data.base_schedule.entries_for_assignment("ASN1")), 2)

    def test_legacy_room_id_flows_into_typed_schedule_entries(self):
        data = SchoolScheduleInput(
            teachers=[],
            subjects=[],
            sections=[],
            assignments=[
                Assignment(
                    id="ASN1",
                    teacher_id="T1",
                    subject_id="SUB1",
                    section_id="A1",
                    hours_per_week=1,
                    room_id="R101",
                    schedule_entries=[{"day": "Monday", "period": 1}],
                )
            ],
            constraints=[],
            days=[Day.MONDAY],
            periods_per_day=3,
        )

        data.sync_core_from_legacy()

        self.assertEqual(data.base_schedule.entries_for_assignment("ASN1")[0].room_id, "R101")

    def test_emergency_plan_keeps_legacy_assignment_slots(self):
        plan = EmergencyPlan(
            id="EM1",
            day=Day.MONDAY,
            assignment_slots={"ASN1": [{"day": "Monday", "period": 1}]},
        )
        self.assertIn("ASN1", plan.assignment_slots)

    def test_emergency_plan_accepts_schedule_like_payloads(self):
        plan = EmergencyPlan(
            id="EM2",
            day=Day.MONDAY,
            repaired_schedule=_ExternalWeeklySchedule(),
        )

        self.assertEqual(plan.repaired_schedule.scheduled_assignments[0].requirement_id, "ASN1")

    def test_solve_result_accepts_schedule_like_payloads(self):
        result = SolveResult(
            status="CURRENT",
            feasible=True,
            schedule=_ExternalWeeklySchedule(),
        )

        self.assertEqual(result.schedule.scheduled_assignments[0].requirement_id, "ASN1")


if __name__ == "__main__":
    unittest.main()
