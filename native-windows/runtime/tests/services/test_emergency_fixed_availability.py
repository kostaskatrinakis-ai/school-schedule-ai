"""Emergency changes may not inherit an availability violation on their own day."""
import unittest

from src.data_models import EmergencyPlan, SchoolScheduleInput
from src.domain.scheduling import ScheduleEntry
from src.services.emergency_occurrences import schedule_of, snapshot_occurrences
from src.services.emergency_fixed_availability import fixed_availability_evidence
from src.services.emergency_rule_audit import audit_registered_rules
from src.services.emergency_workflow import checked_plan, generate_emergency


def fixture(scope="teacher", target="CO", kind="unavailable", day="Friday", periods=(2,)):
    data = SchoolScheduleInput.model_validate(dict(
        school_name="Fixed weekday regression",
        schedule_frame=dict(days=["Monday", "Friday"], periods_per_day=3),
        teachers=[dict(id=t, name=t, is_special_education=t == "CO") for t in ["T", "CO", "ABS"]],
        subjects=[dict(id="S", name="S"), dict(id="X", name="X")],
        sections=[dict(id="A", name="A", grade="1", count=20)],
        rooms=[dict(id="R", name="R", capacity=20)],
        teaching_requirements=[
            dict(id="Q", teacher_id="T", co_teacher_id="CO", is_co_teaching=True,
                 subject_id="S", section_id="A", hours_per_week=2, room_id="R"),
            dict(id="CANCEL", teacher_id="ABS", subject_id="X", section_id="A", hours_per_week=1, room_id="R")],
        constraints=[dict(id="BAN", scope=scope, constraint_type=kind, **{scope+"_id": target},
                          day=day, periods=list(periods), is_hard=True)],
        solver_rules=dict(enforce_teacher_daily_presence=False, enforce_max_continuous=False,
                          enforce_different_days_for_short_subjects=False, solver_workers=1)))
    data.base_schedule = schedule_of([
        ScheduleEntry(assignment_id=q, teacher_id=t, co_teacher_id=co, subject_id=s,
                      section_id="A", room_id="R", slot=dict(day=d, period=p))
        for q, t, co, s, d, p in [("CANCEL", "ABS", None, "X", "Monday", 1),
                                  ("Q", "T", "CO", "S", "Monday", 3),
                                  ("Q", "T", "CO", "S", "Friday", 2)]])
    data.sync_legacy_from_core()
    return data


class NoSaveManager:
    def __init__(self, data): self.data = data
    def save_data(self, *_): raise AssertionError("Preview must not save")


class FixedAvailabilityTests(unittest.TestCase):
    def generate(self, data, day="Monday"):
        before = data.model_dump_json()
        result = generate_emergency(dict(day=day, absent_teacher_ids=["ABS"],
            solver_workers=1, time_budget_seconds=2), NoSaveManager(data))
        self.assertEqual(data.model_dump_json(), before)
        self.assertFalse(result["saved"])
        return result

    def test_fixed_availability_conflicts_are_named_for_each_scope_and_co_teacher(self):
        cases = [("teacher", "T", "unavailable"), ("teacher", "CO", "unavailable"),
                 ("teacher", "CO", "specific_period_off"), ("teacher", "CO", "mandatory_off"),
                 ("subject", "S", "subject_unavailable"), ("section", "A", "section_unavailable"),
                 ("room", "R", "room_unavailable")]
        for scope, target, kind in cases:
            with self.subTest(scope=scope, target=target, kind=kind):
                data = fixture(scope, target, kind)
                result = self.generate(data)
                self.assertEqual(result["status"], "ok", result)
                plan = checked_plan(data, EmergencyPlan.model_validate(result["emergency_plan"]))
                evidence = plan.validation["fixed_availability_adjustments"]
                self.assertEqual(len(evidence), 1)
                self.assertEqual(evidence[0]["fixed_occurrences"][0]["day"], "Friday")
                self.assertEqual(evidence[0]["original_violation_units"], 1)
                self.assertTrue(all(e.slot.day.value == "Monday" for e in plan.repaired_schedule.entries()))
                # The regular timetable still exposes the original hard violation.
                self.assertEqual(audit_registered_rules(data, data.base_schedule)[0]["violation_units"], 1)
                self.assertTrue(any("Παρασκευή 2η" in message for message in result["warnings"]))

    def test_all_week_ban_preserves_its_selected_day_restriction_and_cannot_be_forged(self):
        data = fixture(day=None)
        result = self.generate(data)
        self.assertEqual(result["status"], "ok", result)
        plan = EmergencyPlan.model_validate(result["emergency_plan"])
        self.assertEqual(plan.repaired_schedule.entries()[0].slot.period, 1)
        plan.repaired_schedule.entries()[0].slot.period = 2
        plan.validation = {"fixed_availability_exemptions": {"BAN": [[0, 1]]}, "errors": []}
        plan.diagnostics = []
        with self.assertRaisesRegex(ValueError, "υποχρεωτικός κανόνας"):
            checked_plan(data, plan)

    def test_selected_day_with_no_legal_slot_is_infeasible_despite_fixed_conflict(self):
        data = fixture(day=None, periods=(1, 2, 3))
        result = self.generate(data)
        self.assertEqual(result["solver_status"], "INFEASIBLE", result)
        self.assertNotIn("emergency_plan", result)
        self.assertTrue(any("Παρασκευή 2η" in warning for warning in result["warnings"]))
        self.assertFalse(any("σταθερή ημέρα (Παρασκευή)" in error for error in result["errors"]))

    def test_switching_emergency_day_requires_fixing_that_days_old_conflict(self):
        data = fixture()
        result = self.generate(data, "Friday")
        self.assertEqual(result["status"], "ok", result)
        plan = EmergencyPlan.model_validate(result["emergency_plan"])
        self.assertEqual(plan.repaired_schedule.entries()[0].slot.period, 1)
        self.assertEqual(plan.validation["fixed_availability_adjustments"], [])
        data.constraints[0].periods = [1, 2, 3]
        self.assertEqual(self.generate(data, "Friday")["solver_status"], "INFEASIBLE")

    def test_acceptance_restores_warning_and_rejects_fixed_day_or_stale_rule_edits(self):
        data = fixture()
        plan = EmergencyPlan.model_validate(self.generate(data)["emergency_plan"])
        plan.validation = {}; plan.diagnostics = []
        checked = checked_plan(data, plan)
        self.assertTrue(any("Παρασκευή 2η" in text for text in checked.diagnostics))
        altered = plan.model_copy(deep=True)
        altered.repaired_schedule.entries()[0].slot.day = data.schedule_frame.days[1]
        with self.assertRaises(ValueError): checked_plan(data, altered)
        data.constraints[0].periods = [1, 2]
        with self.assertRaisesRegex(ValueError, "κανόνες άλλαξαν"): checked_plan(data, plan)

    def test_disabled_rule_has_no_inherited_conflict(self):
        data = fixture(); data.constraints[0].is_enabled = False
        exemptions, evidence = fixed_availability_evidence(data, snapshot_occurrences(data, "Monday", ["ABS"], []))
        self.assertEqual((exemptions, evidence), ({}, []))


if __name__ == "__main__": unittest.main()
