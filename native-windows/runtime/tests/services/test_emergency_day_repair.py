import copy
import unittest
import json
import sqlite3
from contextlib import closing
import tempfile
from pathlib import Path
from io import BytesIO
from unittest.mock import patch
from src.data_models import SchoolScheduleInput
from src.services.emergency_occurrences import schedule_of, source_digest
from src.services.emergency_workflow import generate_emergency, accept_emergency, refine_emergency
from src.domain.scheduling import ScheduleEntry
from src.services.emergency_excel import export_emergency_plan
from src.data_models import EmergencyPlan
from openpyxl import load_workbook


def fixture():
    data = SchoolScheduleInput.model_validate({"school_name": "Emergency fixture", "schedule_frame": {"days": ["Monday", "Tuesday"], "periods_per_day": 4},
        "teachers": [{"id": "T1", "name": "Μαρία"}, {"id": "T2", "name": "Ελένη"}, {"id": "EAE", "name": "Νίκη ΕΑΕ", "is_special_education": True}],
        "subjects": [{"id": "S1", "name": "Γλώσσα"}, {"id": "S2", "name": "Μαθηματικά"}],
        "sections": [{"id": "A", "name": "Α1", "grade": "A", "count": 25}],
        "rooms": [{"id": "R1", "name": "Αίθουσα Α1", "capacity": 25}, {"id": "R2", "name": "Αίθουσα ομάδας", "capacity": 25}],
        "teaching_requirements": [{"id": "Q1", "teacher_id": "T1", "subject_id": "S1", "section_id": "A", "hours_per_week": 2, "room_id": "R1"},
            {"id": "Q2", "teacher_id": "T2", "subject_id": "S2", "section_id": "A", "hours_per_week": 2, "room_id": "R1"}],
        "solver_rules": {"enforce_teacher_daily_presence": False, "enforce_max_continuous": False, "enforce_different_days_for_short_subjects": False, "solver_workers": 1, "solver_time_budget_seconds": 2}})
    data.base_schedule = schedule_of([ScheduleEntry(assignment_id=q, teacher_id=t, subject_id=s, section_id="A", room_id="R1", slot={"day": d, "period": p})
        for q, t, s, d, p in [("Q1", "T1", "S1", "Monday", 1), ("Q2", "T2", "S2", "Monday", 3), ("Q1", "T1", "S1", "Tuesday", 1), ("Q2", "T2", "S2", "Tuesday", 2)]])
    data.sync_legacy_from_core()
    return data


class MemoryManager:
    def __init__(self, data): self.data = data; self.saves = 0
    def save_data(self, data): self.data = data.model_copy(deep=True); self.saves += 1
    def load_data(self): return self.data.model_copy(deep=True)


class EmergencyDayRepairTests(unittest.TestCase):
    def grouped_fixture(self):
        raw = fixture().model_dump(mode="json")
        raw["sections"] += [{"id": g, "name": name, "grade": "A", "count": count, "is_teaching_group": True, "member_section_ids": ["A"], "member_student_counts": {"A": count}, "parallel_group_id": "PAIR"}
            for g, name, count in [("G1", "Α1 ομάδα13", 13), ("G2", "Α1 ομάδα12", 12)]]
        for req, group, room in zip(raw["teaching_requirements"], ["G1", "G2"], ["R1", "R2"]): req["section_id"] = group; req["room_id"] = room
        for assignment in raw["base_schedule"]["scheduled_assignments"]:
            group = "G1" if assignment["requirement_id"] == "Q1" else "G2"
            for entry in assignment["entries"]:
                entry["section_id"] = group; entry["room_id"] = "R1" if group == "G1" else "R2"; entry["slot"]["period"] = 3 if entry["slot"]["day"] == "Monday" else 1
        raw.pop("assignments", None); raw.pop("days", None); raw.pop("periods_per_day", None)
        data = SchoolScheduleInput.model_validate(raw); data.sync_legacy_from_core()
        return data

    def generate(self, manager, absent=None, **extra):
        return generate_emergency(dict(day="Monday", absent_teacher_ids=absent or ["T1"], **extra), manager)

    def test_only_original_day_occurrences_move_inside_day_and_preview_has_no_save(self):
        manager = MemoryManager(fixture()); before = manager.data.model_dump(mode="json")
        result = self.generate(manager)
        self.assertEqual(result["status"], "ok", result)
        plan = result["emergency_plan"]; entries = plan["repaired_schedule"]["scheduled_assignments"][0]["entries"]
        self.assertEqual([(e["assignment_id"], e["slot"]) for e in entries], [("Q2", {"day": "Monday", "period": 1})])
        self.assertEqual(manager.data.model_dump(mode="json"), before); self.assertEqual(manager.saves, 0)
        self.assertEqual([c["kind"] for c in plan["changes"]], ["cancelled", "moved"])
        self.assertTrue(plan["validation"]["optimization"]["pupil_gap_minimum_proven"])
        self.assertEqual(plan["validation"]["optimization"]["moved_earlier"], 1)
        self.assertEqual(plan["validation"]["optimization"]["moved_later"], 0)
        accepted = accept_emergency({"emergency_plan": plan}, manager)
        self.assertTrue(accepted["saved"], accepted); self.assertEqual(manager.data.base_schedule.model_dump(mode="json"), before["base_schedule"])
        self.assertEqual(manager.saves, 1)
        self.assertTrue(accept_emergency({"emergency_plan": accepted["emergency_plan"]}, manager)["saved"])
        self.assertEqual(manager.saves, 1)

    def test_co_teacher_absence_preserves_core_lesson_and_other_day_support(self):
        data = fixture(); req = data.teaching_requirements[1]; req.is_co_teaching = True; req.co_teacher_id = "EAE"
        for e in data.base_schedule.entries():
            if e.assignment_id == "Q2": e.co_teacher_id = "EAE"
        data.sync_legacy_from_core(); manager = MemoryManager(data)
        result = self.generate(manager, ["EAE"])
        self.assertEqual(result["status"], "ok", result)
        entries = [e for sa in result["emergency_plan"]["repaired_schedule"]["scheduled_assignments"] for e in sa["entries"]]
        self.assertEqual(len(entries), 2); self.assertTrue(all(e["co_teacher_id"] is None for e in entries))
        self.assertEqual(next(e for e in data.base_schedule.entries() if e.assignment_id == "Q2" and e.slot.day.value == "Tuesday").co_teacher_id, "EAE")
        self.assertEqual(sum(c["kind"] == "support_lost" for c in result["emergency_plan"]["changes"]), 1)
        self.assertTrue(any("ΕΑΕ" in message for message in result["warnings"]))

    def test_primary_absence_promotes_registered_co_teacher_only_for_emergency(self):
        data = fixture(); data.teaching_requirements[0].is_co_teaching = True; data.teaching_requirements[0].co_teacher_id = "EAE"
        for e in data.base_schedule.entries():
            if e.assignment_id == "Q1": e.co_teacher_id = "EAE"
        data.sync_legacy_from_core(); result = self.generate(MemoryManager(data))
        self.assertEqual(result["status"], "ok", result)
        plan = EmergencyPlan.model_validate(result["emergency_plan"])
        replacement = next(e for e in plan.repaired_schedule.entries() if e.assignment_id == "Q1")
        self.assertEqual((replacement.teacher_id, replacement.co_teacher_id), ("EAE", None))
        self.assertTrue(any(c["kind"] == "primary_replaced" for c in plan.changes))
        self.assertTrue(all(e.teacher_id == "T1" for e in data.base_schedule.entries() if e.assignment_id == "Q1"))
        manager = MemoryManager(data)
        self.assertTrue(accept_emergency({"emergency_plan": result["emergency_plan"]}, manager)["saved"])

    def test_hard_rule_outside_original_horizon_proves_infeasible_but_preference_is_suspended(self):
        for hard in [True, False]:
            raw = fixture().model_dump(mode="json")
            raw["constraints"] = [{"id": "BAN", "scope": "teacher", "constraint_type": "teacher_start_period", "teacher_id": "T2", "period": 4, "is_hard": hard, "weight": 73}]
            manager = MemoryManager(SchoolScheduleInput.model_validate(raw)); result = self.generate(manager)
            self.assertEqual(result.get("solver_status"), "INFEASIBLE" if hard else "OPTIMAL", result)
            if hard:
                self.assertNotIn("emergency_plan", result)
                self.assertFalse(any("Υποχρεωτικός κανόνας που διατηρήθηκε" in x for x in result["errors"]))
                self.assertTrue(any("Ελένη" in x for x in result["preserved_rules"]))
            else:
                self.assertEqual([r['rule_id'] for r in result['emergency_plan']['validation']['ignored_preferences']], ['BAN'])
                self.assertTrue(any('παρακάμφθηκαν' in x for x in result['applied']))
            self.assertEqual(manager.saves, 0)

    def test_minimum_six_hours_is_preserved_and_named_instead_of_relaxed(self):
        raw = fixture().model_dump(mode="json"); raw["schedule_frame"]["periods_per_day"] = 7
        raw["constraints"] = [{"id": "SIX", "scope": "global", "constraint_type": "school_early_finish", "max_period": 6, "min_days": 1, "min_daily_periods": 6, "is_hard": True}]
        manager = MemoryManager(SchoolScheduleInput.model_validate(raw)); result = self.generate(manager)
        self.assertEqual(result["solver_status"], "INFEASIBLE", result)
        self.assertTrue(any("τουλάχιστον 6 ώρες" in x for x in result["errors"])); self.assertEqual(manager.saves, 0)

    def test_fixed_other_day_availability_conflict_is_reported_without_blocking_day_repair(self):
        raw = fixture().model_dump(mode="json")
        raw["constraints"] = [{"id": "FIXED", "scope": "teacher", "constraint_type": "unavailable", "teacher_id": "T2", "day": "Tuesday", "period": 2}]
        manager = MemoryManager(SchoolScheduleInput.model_validate(raw)); result = self.generate(manager)
        self.assertEqual(result["solver_status"], "OPTIMAL", result)
        self.assertTrue(any("Τρίτη" in x and "Προϋπάρχουσα σύγκρουση" in x for x in result["warnings"]))
        evidence = result["emergency_plan"]["validation"]["fixed_availability_adjustments"]
        self.assertEqual(evidence[0]["rule_id"], "FIXED")
        self.assertEqual(evidence[0]["fixed_occurrences"][0]["period"], 2)
        self.assertEqual(next(e.slot.period for e in manager.data.base_schedule.entries() if e.assignment_id == "Q2" and e.slot.day.value == "Tuesday"), 2)

    def test_unknown_timeout_never_claims_infeasibility_or_returns_candidate(self):
        from ortools.sat.python import cp_model
        with patch.object(cp_model.CpSolver, "Solve", return_value=cp_model.UNKNOWN):
            result = self.generate(MemoryManager(fixture()))
        self.assertEqual(result["solver_status"], "UNKNOWN"); self.assertNotIn("emergency_plan", result)
        self.assertTrue(any("δεν αποδεικνύει" in x for x in result["errors"]))

    def test_unfinished_secondary_phase_returns_feasible_without_false_optimal_claim(self):
        from ortools.sat.python import cp_model
        original_solve = cp_model.CpSolver.Solve
        calls = 0

        def stop_fourth_phase(solver, model, *args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 4: return cp_model.UNKNOWN
            return original_solve(solver, model, *args, **kwargs)

        with patch.object(cp_model.CpSolver, "Solve", new=stop_fourth_phase):
            result = self.generate(MemoryManager(fixture()))
        self.assertEqual(result["solver_status"], "FEASIBLE", result)
        optimization = result["emergency_plan"]["validation"]["optimization"]
        self.assertTrue(optimization["pupil_gap_minimum_proven"])
        self.assertFalse(optimization["all_priority_phases_proven"])
        self.assertEqual(optimization["phases"][-1]["status"], "UNKNOWN")

    def test_hard_availability_can_force_later_move_with_minimum_reported_gap(self):
        raw = fixture().model_dump(mode="json")
        raw["teachers"].append({"id": "T3", "name": "Άννα"})
        raw["subjects"].append({"id": "S3", "name": "Ιστορία"})
        raw["teaching_requirements"].append({
            "id": "Q3", "teacher_id": "T3", "subject_id": "S3",
            "section_id": "A", "hours_per_week": 1, "room_id": "R1",
        })
        for assignment in raw["base_schedule"]["scheduled_assignments"]:
            if assignment["requirement_id"] == "Q2":
                for entry in assignment["entries"]:
                    if entry["slot"]["day"] == "Monday": entry["slot"]["period"] = 2
        raw["base_schedule"]["scheduled_assignments"].append({"requirement_id": "Q3", "entries": [{
            "assignment_id": "Q3", "teacher_id": "T3", "subject_id": "S3",
            "section_id": "A", "room_id": "R1", "slot": {"day": "Monday", "period": 4},
        }]})
        raw["constraints"] = [{
            "id": "FORCE_LATER", "scope": "teacher", "constraint_type": "unavailable",
            "teacher_id": "T2", "day": "Monday", "periods": [1, 2], "is_hard": True,
        }]
        raw.pop("assignments", None); raw.pop("days", None); raw.pop("periods_per_day", None)
        data = SchoolScheduleInput.model_validate(raw); data.sync_legacy_from_core()
        manager = MemoryManager(data); base_before = data.base_schedule.model_dump(mode="json")
        result = self.generate(manager)
        self.assertEqual(result["solver_status"], "OPTIMAL", result)
        plan = result["emergency_plan"]
        q2 = next(change for change in plan["changes"] if change["assignment_id"] == "Q2")
        self.assertEqual((q2["original_period"], q2["new_period"]), (2, 3))
        optimization = plan["validation"]["optimization"]
        self.assertEqual(optimization["achieved_pupil_gap_periods"], 1)
        self.assertEqual(optimization["pupil_gap_lower_bound"], 1)
        self.assertTrue(optimization["pupil_gap_minimum_proven"])
        self.assertGreaterEqual(optimization["moved_later"], 1)
        self.assertEqual(plan["validation"]["pupil_end_total"], 3)
        self.assertTrue(plan["validation"]["pupil_gap_messages"])
        workbook = load_workbook(BytesIO(export_emergency_plan(data, EmergencyPlan.model_validate(plan))))
        workbook_text = "\n".join(str(cell.value or "") for sheet in workbook for row in sheet for cell in row)
        self.assertIn("Μετακινήθηκε αργότερα", workbook_text)
        self.assertEqual(manager.data.base_schedule.model_dump(mode="json"), base_before)
        accepted = accept_emergency({"emergency_plan": plan}, manager)
        self.assertTrue(accepted["saved"], accepted)
        self.assertEqual(manager.data.base_schedule.model_dump(mode="json"), base_before)

    def test_stale_added_moved_later_and_forged_co_teacher_candidates_cannot_save(self):
        manager = MemoryManager(fixture()); plan = self.generate(manager)["emergency_plan"]
        for mutation in ["later", "added", "co", "other_day", "stale"]:
            changed = copy.deepcopy(plan); entry = changed["repaired_schedule"]["scheduled_assignments"][0]["entries"][0]
            if mutation == "later": entry["slot"]["period"] = 4
            elif mutation == "added": changed["repaired_schedule"]["scheduled_assignments"][0]["entries"].append(copy.deepcopy(entry))
            elif mutation == "co": entry["co_teacher_id"] = "EAE"
            elif mutation == "other_day": entry["slot"]["day"] = "Tuesday"
            else: changed["source_digest"] = "stale"
            result = accept_emergency({"emergency_plan": changed}, manager)
            self.assertFalse(result["saved"], (mutation, result))
        self.assertEqual(manager.saves, 0)

    def test_refinement_keeps_regular_data_occurrences_and_rules(self):
        manager = MemoryManager(fixture()); before = manager.data.model_dump(mode="json")
        plan = self.generate(manager)["emergency_plan"]
        result = refine_emergency({"emergency_plan": plan, "feedback": "Έλεγχος ξανά", "candidate_data": {"teachers": []}}, manager)
        self.assertEqual(result["status"], "ok", result); self.assertEqual(manager.saves, 0)
        self.assertEqual(manager.data.model_dump(mode="json"), before)
        self.assertEqual(result["emergency_plan"]["feedback_history"], ["Έλεγχος ξανά"])

    def test_partial_13_12_group_is_not_full_class_coverage(self):
        data = self.grouped_fixture()
        manager = MemoryManager(data); result = self.generate(manager)
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(result["emergency_plan"]["pupil_coverage"][0]["covered_students"], 12)
        self.assertFalse(result["emergency_plan"]["pupil_coverage"][0]["full_class"])

    def test_complete_parallel_groups_move_together_and_lost_eae_does_not_remove_pupils(self):
        data = self.grouped_fixture(); req = data.teaching_requirements[0]; req.is_co_teaching = True; req.co_teacher_id = "EAE"
        for entry in data.base_schedule.entries():
            if entry.assignment_id == "Q1": entry.co_teacher_id = "EAE"
        data.sync_legacy_from_core()
        result = self.generate(MemoryManager(data), ["EAE"])
        self.assertEqual(result["status"], "ok", result)
        periods = [e["slot"]["period"] for sa in result["emergency_plan"]["repaired_schedule"]["scheduled_assignments"] for e in sa["entries"]]
        self.assertEqual(periods, [1, 1]); self.assertTrue(result["emergency_plan"]["pupil_coverage"][0]["full_class"])
        self.assertEqual(result["emergency_plan"]["pupil_coverage"][0]["covered_students"], 25)

    def test_closed_room_cancels_only_selected_day_and_small_capacity_is_rejected(self):
        manager = MemoryManager(fixture()); result = self.generate(manager, unavailable_room_ids=["R1"])
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(result["emergency_plan"]["repaired_schedule"]["scheduled_assignments"], [])
        self.assertEqual(len(manager.data.base_schedule.entries()), 4)
        data = fixture(); data.rooms[0].capacity = 10
        refused = self.generate(MemoryManager(data))
        self.assertEqual(refused["solver_status"], "INFEASIBLE")
        self.assertTrue(any("χωρητικότητα" in m for m in refused["errors"]))

    def test_dynamic_absence_overrides_daily_presence_only_for_the_absent_day(self):
        data = fixture(); data.solver_rules.enforce_teacher_daily_presence = True
        result = self.generate(MemoryManager(data))
        self.assertEqual(result["status"], "ok", result)
        self.assertEqual(len(data.base_schedule.entries()), 4)
        # The co-teacher retains the existing lesson during the primary absence.
        data.teaching_requirements[0].is_co_teaching = True; data.teaching_requirements[0].co_teacher_id = "EAE"
        for e in data.base_schedule.entries():
            if e.assignment_id == "Q1": e.co_teacher_id = "EAE"
        data.sync_legacy_from_core(); manager = MemoryManager(data)
        result = self.generate(manager)
        self.assertEqual(result["status"], "ok", result)
        self.assertTrue(accept_emergency({"emergency_plan": result["emergency_plan"]}, manager)["saved"])
        self.assertEqual(len(data.base_schedule.entries()), 4)
        # An existing missing lesson on an immutable weekday is reported, not
        # repaired by borrowing or inventing an occurrence in Monday's plan.
        data.base_schedule = schedule_of([e for e in data.base_schedule.entries()
            if not (e.assignment_id == "Q1" and e.slot.day.value == "Tuesday")])
        data.sync_legacy_from_core()
        result = self.generate(MemoryManager(data))
        self.assertEqual(result["status"], "ok", result)
        inherited = result["emergency_plan"]["validation"]["fixed_daily_rule_adjustments"]
        self.assertTrue(any(row.get("policy") == "enforce_teacher_daily_presence"
                            and row["day"] == "Tuesday" for row in inherited))
        self.assertFalse(any(e.assignment_id == "Q1" and e.slot.day.value == "Tuesday"
                             for e in data.base_schedule.entries()))

    def test_real_json_sqlite_save_reload_replacement_and_cas_leave_base_unchanged(self):
        from src.state_manager import StateManager
        import src.state_manager as state
        with tempfile.TemporaryDirectory(prefix="EmergencyPersistence-") as directory:
            root = Path(directory); path = root/"school_data.json"
            path.write_text(fixture().model_dump_json())
            with patch.object(state, "DATA_FILE", str(path)), patch.object(state, "MEMORY_FILE", str(root/"memory.json")), patch.object(state, "PROGRAM_MEMORY_FILE", str(root/"program_memory.json")):
                manager = StateManager(); base = manager.data.base_schedule.model_dump(mode="json"); before = path.read_bytes()
                candidate = self.generate(manager); self.assertEqual(candidate["status"], "ok", candidate)
                self.assertEqual(path.read_bytes(), before)
                accepted = accept_emergency({"emergency_plan": candidate["emergency_plan"]}, manager)
                self.assertTrue(accepted["saved"], accepted)
                restored = StateManager(); self.assertEqual(restored.data.base_schedule.model_dump(mode="json"), base)
                self.assertEqual(len(restored.data.emergency_plans), 1)
                with closing(sqlite3.connect(root/"app_data.sqlite3")) as db:
                    self.assertEqual(db.execute("pragma integrity_check").fetchone()[0], "ok")
                    self.assertEqual(json.loads(db.execute("select value_json from app_documents where key='school_data'").fetchone()[0]), json.loads(path.read_text()))
                original = restored.data.emergency_plans[0].model_dump(mode="json")
                second = self.generate(restored)["emergency_plan"]
                updated = accept_emergency({"emergency_plan": second, "original_plan": original}, restored)
                self.assertTrue(updated["saved"], updated); self.assertEqual(updated["emergency_plan"]["id"], original["id"])
                self.assertEqual(len(StateManager().data.emergency_plans), 1)
                stale_manager = StateManager(); stale_plan = self.generate(stale_manager)["emergency_plan"]
                concurrent = StateManager(); concurrent.data.school_name = "Concurrent edit"; concurrent.save_data(concurrent.data)
                concurrent_bytes = path.read_bytes()
                refused = accept_emergency({"emergency_plan": stale_plan}, stale_manager)
                self.assertFalse(refused["saved"], refused); self.assertEqual(path.read_bytes(), concurrent_bytes)

    def test_excel_is_selected_day_only_has_navigation_and_never_restores_absent_eae(self):
        data = fixture(); data.teaching_requirements[1].is_co_teaching = True; data.teaching_requirements[1].co_teacher_id = "EAE"
        for e in data.base_schedule.entries():
            if e.assignment_id == "Q2": e.co_teacher_id = "EAE"
        data.sync_legacy_from_core(); plan = EmergencyPlan.model_validate(self.generate(MemoryManager(data), ["EAE"])["emergency_plan"])
        book = load_workbook(BytesIO(export_emergency_plan(data, plan)))
        self.assertEqual(book.sheetnames[0], "Προβολές"); self.assertIn("Αλλαγές και κάλυψη", book.sheetnames)
        text = "\n".join(str(cell.value or "") for sheet in book for row in sheet for cell in row)
        self.assertNotIn("Τρίτη", text); self.assertNotIn("Tuesday", text)
        self.assertTrue(any(cell.hyperlink for row in book.worksheets[0] for cell in row))
        eae_sheet = next(sheet for sheet in book if sheet.title.endswith("Νίκη ΕΑΕ"))
        self.assertFalse(any(cell.comment for row in eae_sheet for cell in row))
        # Older whole-week saved plans are filtered too.
        plan.repaired_schedule = data.base_schedule; plan.format_version = 1
        legacy = load_workbook(BytesIO(export_emergency_plan(data, plan)))
        self.assertNotIn("Τρίτη", "\n".join(str(cell.value or "") for sheet in legacy for row in sheet for cell in row))

    def test_weekly_frequency_adjacency_spread_daily_and_availability_hard_soft_semantics(self):
        cases = [
            ("teacher", "unavailable", {"teacher_id": "T2", "day": "Monday", "period": 1}),
            ("teacher", "teacher_start_period", {"teacher_id": "T2", "period": 2}),
            ("teacher", "teacher_max_period", {"teacher_id": "T2", "max_period": 1, "min_days": 2}),
            ("teacher", "teacher_desired_gaps", {"teacher_id": "T2", "desired_gaps": 1}),
            ("teacher", "min_daily_hours", {"teacher_id": "T2", "min_hours": 2}),
            ("teacher", "min_days_between_subject", {"teacher_id": "T2", "subject_id": "S2", "min_days_apart": 2}),
            ("teacher", "teacher_consecutive_subject", {"teacher_id": "T2", "min_consecutive_periods": 2}),
            ("subject", "min_days_between_subject", {"subject_id": "S2", "min_days_apart": 2}),
            ("subject", "subject_unavailable", {"subject_id": "S2", "day": "Monday", "period": 1}),
            ("section", "section_unavailable", {"section_id": "A", "day": "Monday", "period": 1}),
            ("section", "section_early_finish", {"section_id": "A", "period": 1}),
            ("room", "room_unavailable", {"room_id": "R1", "day": "Monday", "period": 1}),
            ("global", "lesson_adjacency", {"anchor_requirement_id": "Q2", "adjacency_links": [{"requirement_id": "Q1", "order": "before"}]}),
        ]
        for scope, kind, values in cases:
            for hard in [True, False]:
                with self.subTest(kind=kind, hard=hard):
                    raw = fixture().model_dump(mode="json"); raw["constraints"] = [{"id": "RULE", "scope": scope, "constraint_type": kind, "is_hard": hard, "weight": 37, **values}]
                    result = self.generate(MemoryManager(SchoolScheduleInput.model_validate(raw)))
                    hard_now_feasible = kind in {"unavailable", "teacher_start_period", "subject_unavailable", "section_unavailable", "room_unavailable", "lesson_adjacency", "section_early_finish"}
                    expected_status = "OPTIMAL" if not hard or hard_now_feasible else "INFEASIBLE"
                    self.assertEqual(result["solver_status"], expected_status, result)
                    if hard_now_feasible and hard:
                        if kind == "lesson_adjacency":
                            self.assertEqual(result["emergency_plan"]["validation"]["inherited_deviations"][0]["reason"], "preexisting_adjacency")
                        else:
                            audit = result["emergency_plan"]["validation"]["rules"][0]
                            self.assertEqual(audit["violation_units"], 0)
                    if not hard:
                        audit = result["emergency_plan"]["validation"]
                        self.assertEqual([r['rule_id'] for r in audit['ignored_preferences']], ['RULE'])
                        self.assertFalse(audit['rules'])


if __name__ == "__main__": unittest.main()
