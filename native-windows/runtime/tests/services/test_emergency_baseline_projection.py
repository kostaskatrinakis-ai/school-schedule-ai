"""Synthetic emergency contracts; no real school data or production solver."""
import copy
import unittest
from collections import defaultdict
from itertools import product
from random import Random

from src.data_models import EmergencyPlan, SchoolScheduleInput
from src.domain.scheduling import ScheduleEntry
from src.services.editable_schedule_rules import adjacency_matches
from src.services.emergency_occurrences import schedule_of, snapshot_occurrences, source_digest
from src.services.emergency_rule_audit import audit_registered_rules
from src.services.emergency_rule_projection import project_emergency_adjacency_rules, _maximum_surviving_original_matching
from src.services.emergency_subject_distribution import project_emergency_distribution
from src.services.emergency_validation import validate_day_candidate
from src.services.emergency_workflow import generate_emergency, checked_plan
from src.services.subject_distribution import audit_subject_distribution, distribution_errors

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


def fixture(*, complete_anchor=False, same_day_targets=False):
    records = [("M", "B", "M", 4), ("FR", "A", "F", 2), ("TECH", "A", "T", 1),
               ("PHYS", "A", "P", 1), ("X", "C", "X", 1), ("Y", "C", "Y", 1)]
    data = SchoolScheduleInput.model_validate(dict(
        school_name="Synthetic baseline emergency", schedule_frame=dict(days=DAYS, periods_per_day=5),
        teachers=[dict(id=rid, name=rid) for rid, _, _, _ in records],
        subjects=[dict(id=sid, name=sid) for _, _, sid, _ in records],
        sections=[dict(id=sid, name=sid, grade="1", count=20) for sid in ["A", "B", "C"]],
        teaching_requirements=[dict(id=rid, teacher_id=rid, section_id=section, subject_id=subject, hours_per_week=hours)
            for rid, section, subject, hours in records],
        constraints=[dict(id="ADJ", scope="global", constraint_type="lesson_adjacency", is_hard=True,
            anchor_requirement_id="FR", adjacency_links=[dict(requirement_id=rid, order="either") for rid in ["TECH", "PHYS"]])],
        solver_rules=dict(enforce_different_days_for_short_subjects=True, enforce_assignment_coverage=True,
            enforce_teacher_daily_presence=False, enforce_max_continuous=False, avoid_student_gaps=False, solver_workers=1)))
    placements = [("M", "Wednesday", 1), ("M", "Wednesday", 2), ("M", "Thursday", 1), ("M", "Thursday", 2),
                  ("FR", "Thursday", 5), ("TECH", "Thursday" if same_day_targets else "Tuesday", 1 if same_day_targets else 4),
                  ("PHYS", "Thursday", 4), ("X", "Monday", 1), ("Y", "Monday", 2)]
    if complete_anchor:
        placements.append(("FR", "Tuesday", 5))
    reqs = {r.id: r for r in data.teaching_requirements}
    data.base_schedule = schedule_of([ScheduleEntry(assignment_id=rid, teacher_id=rid,
        subject_id=reqs[rid].subject_id, section_id=reqs[rid].section_id, slot=dict(day=day, period=period))
        for rid, day, period in placements])
    data.sync_legacy_from_core()
    return data


class NoSaveManager:
    def __init__(self, data): self.data = data
    def save_data(self, data): raise AssertionError("Preview must never save")


class EmergencyBaselineProjectionTests(unittest.TestCase):
    def generate(self, data, day="Monday", absent=("X", "Y")):
        before = copy.deepcopy(data.model_dump(mode="json"))
        result = generate_emergency(dict(day=day, absent_teacher_ids=list(absent), solver_workers=1,
            time_budget_seconds=1, random_seed=1), NoSaveManager(data), save=False)
        self.assertEqual(data.model_dump(mode="json"), before)
        self.assertFalse(result["saved"])
        return result

    def test_two_absences_with_both_old_blockers_succeed_without_new_hours_or_other_day_changes(self):
        data = fixture(); result = self.generate(data)
        self.assertEqual(result["status"], "ok", result)
        plan = EmergencyPlan.model_validate(result["emergency_plan"])
        self.assertEqual(plan.repaired_schedule.entries(), [])
        self.assertEqual(sum(c["kind"] == "cancelled" for c in plan.changes), 2)
        reasons = {r["reason"] for r in plan.validation["inherited_deviations"]}
        self.assertEqual(reasons, {"preexisting_distribution", "preexisting_adjacency"})
        self.assertTrue(plan.validation["other_days_fixed"] and plan.validation["base_schedule_unchanged"])
        self.assertEqual(sum(e.assignment_id == "FR" for e in data.base_schedule.entries()), 1)
        self.assertTrue(any("Προϋπάρχουσα" in w for w in result["warnings"]))
        self.assertTrue(distribution_errors(data, data.base_schedule))
        self.assertTrue(next(r for r in audit_registered_rules(data, data.base_schedule) if r["rule_id"] == "ADJ")["violation_units"])

    def test_every_selected_day_preserves_bounds_and_surviving_original_multiset(self):
        for day in DAYS:
            with self.subTest(day=day):
                data = fixture(); result = self.generate(data, day)
                self.assertEqual(result["status"], "ok", result)
                plan = EmergencyPlan.model_validate(result["emergency_plan"])
                self.assertTrue(all(e.slot.day.value == day for e in plan.repaired_schedule.entries()))
                snapshot = snapshot_occurrences(data, day, ["X", "Y"], [])
                self.assertEqual(len(plan.repaired_schedule.entries()), len(snapshot.surviving))
                self.assertTrue(all(e.slot.period <= 5 for e in plan.repaired_schedule.entries()))
                self.assertFalse(validate_day_candidate(data, day, ["X", "Y"], [], plan.repaired_schedule)["errors"])

    def test_daily_allowance_cannot_move_or_grow_a_preexisting_deviation(self):
        data = fixture(); snapshot = snapshot_occurrences(data, "Monday", ["X", "Y"], [])
        overrides, _ = project_emergency_distribution(data, snapshot)
        altered = copy.deepcopy(data.base_schedule)
        next(e for e in altered.entries() if e.assignment_id == "M" and e.slot.day.value == "Thursday").slot.day = data.schedule_frame.days[2]
        errors = distribution_errors(data, altered, emergency_overrides=overrides)
        self.assertTrue(any("νέα ή χειρότερη" in e for e in errors), errors)
        self.assertTrue(distribution_errors(data, data.base_schedule))
        self.assertFalse(distribution_errors(data, schedule_of(snapshot.fixed+snapshot.surviving), emergency_overrides=overrides))

    def test_allowance_does_not_exempt_a_different_subject_or_class(self):
        data = fixture(); snapshot = snapshot_occurrences(data, "Monday", [], [])
        overrides, _ = project_emergency_distribution(data, snapshot)
        altered = copy.deepcopy(data.base_schedule)
        entry = next(e for e in altered.entries() if e.assignment_id == "X")
        altered = schedule_of(altered.entries()+[entry.model_copy(deep=True)])
        self.assertTrue(any("C · X" in e for e in distribution_errors(data, altered, emergency_overrides=overrides)))

    def test_ordinary_assignments_cannot_borrow_another_teachers_block_allowance(self):
        raw = fixture().model_dump(mode="json")
        raw["teachers"].append(dict(id="BLOCK", name="BLOCK"))
        raw["teaching_requirements"].append(dict(id="BLOCK", teacher_id="BLOCK", subject_id="M", section_id="B", hours_per_week=2))
        raw["constraints"].append(dict(id="PAIR", scope="teacher", constraint_type="teacher_consecutive_subject",
            teacher_id="BLOCK", subject_id="M", section_id="B", min_consecutive_periods=2))
        data = SchoolScheduleInput.model_validate(raw)
        other = [e for e in data.base_schedule.entries() if e.assignment_id != "M"]
        entries = [ScheduleEntry(assignment_id=rid, teacher_id=rid, subject_id="M", section_id="B",
            slot=dict(day=day, period=period)) for rid, day, period in [
                ("M", "Wednesday", 1), ("M", "Wednesday", 2), ("M", "Wednesday", 3), ("M", "Thursday", 1),
                ("BLOCK", "Wednesday", 4), ("BLOCK", "Wednesday", 5)]]
        data.base_schedule = schedule_of(other+entries); data.sync_legacy_from_core()
        result = self.generate(data); self.assertEqual(result["status"], "ok", result)
        overrides, _ = project_emergency_distribution(data, snapshot_occurrences(data, "Monday", ["X", "Y"], []))
        altered = copy.deepcopy(data.base_schedule)
        next(e for e in altered.entries() if e.assignment_id == "M" and e.slot.day.value == "Thursday").slot.day = data.schedule_frame.days[2]
        next(e for e in altered.entries() if e.assignment_id == "BLOCK").slot.day = data.schedule_frame.days[3]
        rows = audit_subject_distribution(data, altered, emergency_overrides=overrides)
        row = next(r for r in rows if r["section_id"] == "B" and r["subject_id"] == "M")
        self.assertEqual(row["daily_loads"]["Wednesday"], row["daily_caps"]["Wednesday"])
        self.assertEqual(row["excess_periods"], 1)  # Only the separate ordinary ceiling catches it.

    def test_validator_rejects_added_hour_other_day_and_later_departure_even_with_old_deviations(self):
        data = fixture(); result = self.generate(data, "Thursday")
        self.assertEqual(result["status"], "ok", result)
        plan = EmergencyPlan.model_validate(result["emergency_plan"])
        variants = []
        entries = plan.repaired_schedule.entries()
        variants.append(schedule_of(entries+[entries[0].model_copy(deep=True)]))
        other = copy.deepcopy(plan.repaired_schedule); other.entries()[0].slot.day = data.schedule_frame.days[2]; variants.append(other)
        late = copy.deepcopy(plan.repaired_schedule); late.entries()[0].slot.period = 6; variants.append(late)
        for candidate in variants:
            self.assertTrue(validate_day_candidate(data, "Thursday", ["X", "Y"], [], candidate)["errors"])

    def test_losing_proven_adjacency_is_rejected_even_when_an_old_missing_link_becomes_valid(self):
        data = fixture(same_day_targets=True)
        snapshot = snapshot_occurrences(data, "Thursday", ["X", "Y"], [])
        changed = copy.deepcopy(snapshot.surviving)
        for e in changed:
            if e.assignment_id == "TECH": e.slot.period = 2
            if e.assignment_id == "FR": e.slot.period = 3
            if e.assignment_id == "PHYS": e.slot.period = 5
        full = schedule_of(snapshot.fixed+changed)
        raw = next(r for r in audit_registered_rules(data, full) if r["rule_id"] == "ADJ")
        self.assertEqual(raw["violation_units"], 1)  # Same aggregate deficit is insufficient.
        audit = validate_day_candidate(data, "Thursday", ["X", "Y"], [], schedule_of(changed))
        self.assertTrue(any("υποχρεωτικός κανόνας" in e for e in audit["errors"]), audit)

    def test_actual_cancelled_pair_in_partial_matching_is_separate_from_old_missing_link(self):
        data = fixture(); result = self.generate(data, "Thursday", ["FR", "TECH"])
        self.assertEqual(result["status"], "ok", result)
        audit = result["emergency_plan"]["validation"]
        self.assertEqual({r["reason"] for r in audit["adjacency_adjustments"]}, {"preexisting_adjacency", "cancelled_endpoint"})
        self.assertTrue(all(e["teacher_id"] not in ["FR", "TECH"] for row in result["emergency_plan"]["repaired_schedule"]["scheduled_assignments"] for e in row["entries"]))

    def test_valid_original_adjacency_stays_strict_and_actual_cancellation_is_projected(self):
        data = fixture(complete_anchor=True)
        projected, changes = project_emergency_adjacency_rules(data, snapshot_occurrences(data, "Monday", ["X", "Y"], []))
        self.assertFalse(changes)
        self.assertEqual(len(projected.constraints[0].adjacency_links), 2)
        result = self.generate(data, "Thursday", ["FR", "TECH"])
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual([r["reason"] for r in result["emergency_plan"]["validation"]["adjacency_adjustments"]], ["cancelled_endpoint"])

    def test_co_teacher_only_absence_cannot_cancel_a_proven_pair(self):
        data = fixture(); raw = data.model_dump(mode="json")
        raw["teachers"].append(dict(id="CO", name="CO", is_special_education=True))
        next(r for r in raw["teaching_requirements"] if r["id"] == "FR").update(is_co_teaching=True, co_teacher_id="CO")
        for row in raw["base_schedule"]["scheduled_assignments"]:
            if row["requirement_id"] == "FR":
                for e in row["entries"]: e["co_teacher_id"] = "CO"
        data = SchoolScheduleInput.model_validate(raw)
        result = self.generate(data, "Thursday", ["CO", "X"])
        self.assertEqual(result["status"], "ok", result)
        self.assertTrue(all(r["reason"] != "cancelled_endpoint" for r in result["emergency_plan"]["validation"]["adjacency_adjustments"]))
        self.assertEqual(sum(c["kind"] == "support_lost" for c in result["emergency_plan"]["changes"]), 1)

    def test_new_availability_and_start_period_remain_hard(self):
        for rule in [dict(id="BAN", scope="teacher", constraint_type="unavailable", teacher_id="PHYS", day="Thursday", periods=[1, 2, 3, 4, 5]),
                     dict(id="LATE", scope="teacher", constraint_type="teacher_start_period", teacher_id="PHYS", period=5)]:
            with self.subTest(rule=rule["id"]):
                raw = fixture().model_dump(mode="json"); raw["constraints"].append(rule)
                result = self.generate(SchoolScheduleInput.model_validate(raw), "Thursday")
                if rule["id"] == "BAN":
                    self.assertEqual(result["solver_status"], "INFEASIBLE", result.get("errors"))
                    self.assertTrue(any("PHYS" in e or "σταθερή ημέρα" in e for e in result["errors"]))
                else:
                    self.assertEqual(result["status"], "ok", result.get("errors"))
                    plan = EmergencyPlan.model_validate(result["emergency_plan"])
                    self.assertEqual([e.slot.period for e in plan.repaired_schedule.entries() if e.teacher_id == "PHYS"], [5])
                    self.assertEqual(next(r for r in plan.validation["rules"] if r["rule_id"] == "LATE")["violation_units"], 0)

    def test_baseline_allowance_cannot_mask_teacher_pupil_or_room_collisions(self):
        data = fixture()
        snapshot = snapshot_occurrences(data, "Thursday", ["X", "Y"], [])
        candidate = copy.deepcopy(snapshot.surviving)
        for e in candidate:
            if e.assignment_id == "M": e.slot.period = 1
        errors = validate_day_candidate(data, "Thursday", ["X", "Y"], [], schedule_of(candidate))["errors"]
        self.assertIn("Σύγκρουση εκπαιδευτικού.", errors)
        self.assertIn("Σύγκρουση ομάδας μαθητών.", errors)

        raw = data.model_dump(mode="json")
        raw["rooms"] = [dict(id="ROOM", name="ROOM", capacity=40)]
        for req in raw["teaching_requirements"]:
            if req["id"] in ["M", "FR"]: req["room_id"] = "ROOM"
        for row in raw["base_schedule"]["scheduled_assignments"]:
            if row["requirement_id"] in ["M", "FR"]:
                for e in row["entries"]: e["room_id"] = "ROOM"
        data = SchoolScheduleInput.model_validate(raw)
        snapshot = snapshot_occurrences(data, "Thursday", ["X", "Y"], [])
        candidate = copy.deepcopy(snapshot.surviving)
        next(e for e in candidate if e.assignment_id == "FR").slot.period = 1
        errors = validate_day_candidate(data, "Thursday", ["X", "Y"], [], schedule_of(candidate))["errors"]
        self.assertIn("Σύγκρουση αίθουσας.", errors)

    def test_forged_baseline_metadata_does_not_override_independent_validation(self):
        data = fixture(same_day_targets=True); result = self.generate(data, "Thursday")
        self.assertEqual(result["status"], "ok", result)
        plan = EmergencyPlan.model_validate(result["emergency_plan"])
        for e in plan.repaired_schedule.entries():
            if e.assignment_id == "TECH": e.slot.period = 2
            if e.assignment_id == "FR": e.slot.period = 3
            if e.assignment_id == "PHYS": e.slot.period = 5
        plan.validation = dict(errors=[], inherited_deviations=[], emergency_projection_policy="trusted")
        with self.assertRaises(ValueError): checked_plan(data, plan)

    def test_unknown_reference_cannot_be_grandfathered(self):
        data = fixture(); data.constraints[0].adjacency_links[0].requirement_id = "UNKNOWN"
        projected, adjustments = project_emergency_adjacency_rules(data, snapshot_occurrences(data, "Monday", [], []))
        self.assertFalse(adjustments)
        self.assertEqual(len(projected.constraints[0].adjacency_links), 2)

    def test_checked_receipt_restores_inherited_warnings_from_authoritative_original(self):
        data = fixture(); result = self.generate(data)
        plan = EmergencyPlan.model_validate(result["emergency_plan"])
        plan.diagnostics = []; plan.validation = {}
        checked = checked_plan(data, plan)
        self.assertTrue(checked.validation["inherited_deviations"])
        self.assertTrue(any("Προϋπάρχουσα απόκλιση γειτνίασης" in text for text in checked.diagnostics))
        self.assertTrue(any("Προϋπάρχουσα απόκλιση κατανομής" in text for text in checked.diagnostics))

    def test_partial_matching_is_maximum_and_prefers_surviving_proven_pairs(self):
        random = Random(42)
        for count in range(1, 5):
            for _ in range(15):
                anchors = [("Monday", p) for p in range(1, count+1)]
                options = [{a: dict(anchor=a, target=("Monday", a[1]+1), survives=bool(random.randrange(2)))
                            for a in anchors if random.randrange(3)} for _ in range(count)]
                possible = [pairs for pairs in product(*([None, *row.keys()] for row in options))
                            if len([a for a in pairs if a is not None]) == len({a for a in pairs if a is not None})]
                expected = max((sum(a is not None for a in pairs),
                                sum(options[i][a]["survives"] for i, a in enumerate(pairs) if a is not None)) for pairs in possible)
                matching = _maximum_surviving_original_matching(options, require_full=False)
                self.assertEqual((len(matching), sum(p["survives"] for p in matching.values())), expected)
                self.assertEqual(len({p["anchor"] for p in matching.values()}), len(matching))


if __name__ == "__main__": unittest.main()
