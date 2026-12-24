import unittest

from src.data_models import EmergencyPlan
from src.domain.enums import Day
from src.services.emergency_workflow import generate_emergency
from src.services.input_validator import validate_school_input
from tests.services.test_emergency_day_repair import fixture, MemoryManager


def school_with_cover(**request):
    data = fixture()
    requirement = data.teaching_requirements[0]
    requirement.is_co_teaching = True
    requirement.co_teacher_id = "EAE"
    for entry in data.base_schedule.entries_for_assignment("Q1"):
        entry.co_teacher_id = "EAE"
    data.sync_legacy_from_core()
    proposal = generate_emergency(dict(day="Monday", time_budget_seconds=2, **request), MemoryManager(data))
    assert proposal["status"] == "ok", proposal.get("errors")
    plan = EmergencyPlan.model_validate(proposal["emergency_plan"])
    data.emergency_plans.append(plan)
    return data, plan, plan.repaired_schedule.entries_for_assignment("Q1")[0]


def mismatches(data):
    return [issue for issue in validate_school_input(data) if issue.code == "schedule_entry_requirement_mismatch"]


class EmergencyInputValidationTests(unittest.TestCase):
    def test_full_day_and_hourly_cover_survive_general_validation(self):
        for request in ({"absent_teacher_ids": ["T1"]}, {"absent_teacher_periods": {"T1": [1, 2, 3, 4]}},
                        {"absent_teacher_ids": ["T1"], "absent_teacher_periods": {"EAE": [1, 2]}}):
            with self.subTest(request=request):
                data, plan, entry = school_with_cover(**request)
                self.assertEqual((entry.teacher_id, entry.co_teacher_id), ("EAE", None))
                if "EAE" in plan.absent_teacher_periods:
                    self.assertEqual(entry.slot.period, 3)
                before = data.model_dump(mode="json")
                self.assertEqual(mismatches(data), [])
                self.assertEqual(data.model_dump(mode="json"), before)

    def test_does_not_whitelist_modified_emergency_entries_or_forged_metadata(self):
        for change in ("teacher", "subject", "section", "day", "room", "extra_co_teacher",
                       "no_absence", "both_absent", "co_teacher_absent_at_new_hour",
                       "different_original_co_teacher", "unregistered", "duplicate"):
            with self.subTest(change=change):
                data, plan, entry = school_with_cover(absent_teacher_ids=["T1"])
                if change == "teacher":
                    entry.teacher_id = "T2"
                    for row in plan.changes:
                        if row["assignment_id"] == "Q1":
                            row["replacement_teacher_id"] = "T2"
                elif change == "subject":
                    entry.subject_id = "S2"
                elif change == "section":
                    entry.section_id = "another"
                elif change == "day":
                    entry.slot.day = Day.TUESDAY
                elif change == "room":
                    entry.room_id = "R2"
                elif change == "extra_co_teacher":
                    entry.co_teacher_id = "T2"
                elif change == "no_absence":
                    plan.absent_teacher_ids = []
                elif change == "both_absent":
                    plan.absent_teacher_ids.append("EAE")
                elif change == "co_teacher_absent_at_new_hour":
                    plan.absent_teacher_periods["EAE"] = [entry.slot.period]
                elif change == "different_original_co_teacher":
                    for base in data.base_schedule.entries_for_assignment("Q1"):
                        if base.slot.day == Day.MONDAY:
                            base.co_teacher_id = "T2"
                    data.sync_legacy_from_core()
                elif change == "unregistered":
                    data.teaching_requirements[0].is_co_teaching = False
                    data.teaching_requirements[0].co_teacher_id = None
                    data.sync_legacy_from_core()
                elif change == "duplicate":
                    extra = entry.model_copy(deep=True)
                    extra.slot.period = 4
                    next(row for row in plan.repaired_schedule.scheduled_assignments
                         if row.requirement_id == "Q1").entries.append(extra)
                self.assertTrue(mismatches(data))

    def test_presence_at_new_hour_and_original_day_stay_strict(self):
        data, plan, entry = school_with_cover(absent_teacher_periods={"T1": [1, 2, 3, 4]})
        plan.absent_teacher_periods["T1"].remove(entry.slot.period)
        self.assertTrue(mismatches(data))
        data, _, _ = school_with_cover(absent_teacher_ids=["T1"])
        for original in data.base_schedule.entries_for_assignment("Q1"):
            original.slot.day = Day.TUESDAY
        data.sync_legacy_from_core()
        self.assertTrue(mismatches(data))
