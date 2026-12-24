"""Emergency duty overlays are day-specific and never overwrite the weekly duty roster."""
from io import BytesIO
import unittest

from openpyxl import load_workbook

from src.data_models import EmergencyPlan
from src.domain.duties import DutyAssignment, DutyPost
from src.domain.enums import SchoolType
from src.domain.external_school import TeacherTravel
from src.services.emergency_duties import attach_emergency_duties, _match
from src.services.emergency_excel import export_emergency_plan
from src.services.emergency_workflow import generate_emergency, accept_emergency, refine_emergency
from tests.services.test_emergency_day_repair import fixture, MemoryManager


def school():
    data = fixture()
    data.school_type = SchoolType.GEL
    data.duty_posts = [DutyPost(id="Y", name="Αυλή", split_enabled=True, split_after_period=2)]
    data.duty_assignments = [DutyAssignment(day=day, post_id="Y", segment=segment, teacher_id=teacher)
                             for day, segment, teacher in [("Monday", "first", "T1"),
                                                           ("Monday", "second", "EAE"),
                                                           ("Tuesday", "first", "T2")]]
    return data


class EmergencyDutyTests(unittest.TestCase):
    def test_preview_save_refine_and_excel_keep_weekly_roster_intact(self):
        manager = MemoryManager(school())
        before = manager.data.model_dump(mode="json")
        result = generate_emergency(dict(day="Monday", absent_teacher_ids=["T1"]), manager)
        self.assertEqual(result["status"], "ok", result.get("errors"))
        self.assertEqual(manager.data.model_dump(mode="json"), before)
        plan = result["emergency_plan"]
        duties = plan["validation"]["duty_assignments"]
        self.assertEqual([row["teacher_id"] for row in duties], ["T2", "EAE"])
        self.assertTrue(all(row["day"] == "Monday" for row in duties))
        change, = plan["validation"]["duty_changes"]
        self.assertEqual((change["original_teacher_id"], change["teacher_id"]), ("T1", "T2"))
        for text in ("Αυλή", "1η βάρδια", "Μαρία", "Ελένη"):
            self.assertIn(text, change["message"])
        self.assertIn(change["message"], result["warnings"])
        self.assertIn(change["message"], plan["diagnostics"])
        book = load_workbook(BytesIO(export_emergency_plan(manager.data, EmergencyPlan.model_validate(plan))))
        notes = book["Αλλαγές και κάλυψη"]
        self.assertTrue(any(c.value == change["message"] for r in notes for c in r))
        # Acceptance recomputes the roster even if display-only diagnostics were lost.
        plan["diagnostics"] = []
        accepted = accept_emergency({"emergency_plan": plan}, manager)
        self.assertTrue(accepted["saved"], accepted.get("errors"))
        self.assertIn(change["message"], accepted["warnings"])
        saved = manager.load_data().emergency_plans[0]
        self.assertEqual(saved.validation["duty_assignments"], duties)
        self.assertEqual(saved.diagnostics.count(change["message"]), 1)
        self.assertEqual(manager.data.model_dump(mode="json")["duty_assignments"], before["duty_assignments"])
        self.assertEqual(manager.data.model_dump(mode="json")["base_schedule"], before["base_schedule"])
        self.assertTrue(accept_emergency({"emergency_plan": accepted["emergency_plan"]}, manager)["saved"])
        self.assertEqual(manager.saves, 1)
        renewed = refine_emergency({"emergency_plan": accepted["emergency_plan"], "feedback": "νέα λύση"}, manager)
        self.assertEqual(renewed["emergency_plan"]["validation"]["duty_assignments"], duties)

    def test_hourly_absence_only_affects_overlapping_shift(self):
        for period in (1, 2, 3, 4):
            with self.subTest(period=period):
                manager = MemoryManager(school())
                result = generate_emergency(dict(day="Monday", absent_teacher_periods={"T1": [period]}), manager)
                self.assertEqual(result["status"], "ok", result.get("errors"))
                plan = result["emergency_plan"]
                self.assertEqual(len(plan["validation"]["duty_changes"]), int(period <= 2))
                expected = "T2" if period <= 2 else "T1"
                self.assertEqual(plan["validation"]["duty_assignments"][0]["teacher_id"], expected)
                self.assertEqual(plan["validation"]["duty_assignments"][1]["teacher_id"], "EAE")

    def test_no_substitute_is_visible_on_preview_and_saved_plan(self):
        manager = MemoryManager(school())
        manager.data.duty_excluded_teacher_ids = ["T2"]
        result = generate_emergency(dict(day="Monday", absent_teacher_ids=["T1"]), manager)
        self.assertEqual(result["status"], "ok", result.get("errors"))
        change, = result["emergency_plan"]["validation"]["duty_changes"]
        self.assertEqual(change["teacher_id"], "")
        self.assertIn("ΑΚΑΛΥΠΤΗ", change["message"])
        self.assertIn(change["message"], result["warnings"])
        accepted = accept_emergency({"emergency_plan": result["emergency_plan"]}, manager)
        self.assertTrue(accepted["saved"])
        self.assertEqual(manager.data.emergency_plans[0].validation["duty_assignments"][0]["teacher_id"], "")
        self.assertIn(change["message"], manager.data.emergency_plans[0].diagnostics)
        self.assertEqual(manager.data.duty_assignments[0].teacher_id, "T1")

    def test_substitute_must_be_present_in_this_window_and_free_for_the_whole_shift(self):
        for mode in ("later", "assigned", "partial", "travel", "absent", "eligible"):
            with self.subTest(mode=mode):
                data = school()
                plan = EmergencyPlan(id="E", day="Monday", absent_teacher_ids=["T1"],
                                     repaired_schedule=data.base_schedule.model_copy(deep=True))
                entry = next(e for e in plan.repaired_schedule.entries()
                             if e.teacher_id == "T2" and e.slot.day.value == "Monday")
                if mode != "later":
                    entry.slot.period = 1
                if mode == "assigned":
                    data.duty_assignments[1].teacher_id = "T2"
                if mode == "partial":
                    plan.absent_teacher_periods["T2"] = [2]
                if mode == "absent":
                    plan.absent_teacher_ids.append("T2")
                if mode == "travel":
                    data.teacher_travel = [TeacherTravel(id="x", teacher_id="T2", day="Monday", periods=[2])]
                attach_emergency_duties(data, plan)
                first = plan.validation["duty_assignments"][0]
                self.assertEqual(first["teacher_id"], "T2" if mode == "eligible" else "")

    def test_staffed_co_teacher_can_cover_and_lower_weekly_duty_load_wins(self):
        data = school()
        data.duty_assignments.pop(1)
        plan = EmergencyPlan(id="E", day="Monday", absent_teacher_ids=["T1"],
                             repaired_schedule=data.base_schedule.model_copy(deep=True))
        entry = next(e for e in plan.repaired_schedule.entries()
                     if e.teacher_id == "T2" and e.slot.day.value == "Monday")
        entry.slot.period = 1
        entry.co_teacher_id = "EAE"
        attach_emergency_duties(data, plan)
        self.assertEqual(plan.validation["duty_assignments"][0]["teacher_id"], "EAE")

    def test_matching_can_move_an_earlier_substitute_to_fill_all_shifts(self):
        options = {0: ["A", "B"], 1: ["C", "D"], 2: ["A", "C"], 3: ["A", "C"]}
        answer = _match(options)
        self.assertEqual(len(set(answer.values())), 4)
        self.assertEqual(answer, _match(options))
        self.assertTrue(all(teacher in options[index] for index, teacher in answer.items()))

    def test_untrusted_or_stale_substitute_is_never_silently_saved(self):
        for change in ("claim", "excluded"):
            manager = MemoryManager(school())
            result = generate_emergency(dict(day="Monday", absent_teacher_ids=["T1"]), manager)
            plan = result["emergency_plan"]
            if change == "claim":
                plan["validation"]["duty_assignments"][0]["teacher_id"] = "T1"
            else:
                manager.data.duty_excluded_teacher_ids = ["T2"]
            rejected = accept_emergency({"emergency_plan": plan}, manager)
            self.assertFalse(rejected["saved"])
            self.assertIn("εφημερίες", rejected["errors"][0])
            self.assertEqual(manager.saves, 0)

    def test_gymnasium_duty_handling_is_unchanged(self):
        data = school()
        data.school_type = SchoolType.GYMNASIUM
        manager = MemoryManager(data)
        result = generate_emergency(dict(day="Monday", absent_teacher_ids=["T1"]), manager)
        self.assertEqual(result["status"], "ok")
        self.assertNotIn("duty_changes", result["emergency_plan"]["validation"])
        self.assertFalse(any("εφημερία" in line for line in result["warnings"]))
        self.assertEqual(data.duty_assignments[0].teacher_id, "T1")
