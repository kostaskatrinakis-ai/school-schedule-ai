import unittest
from types import SimpleNamespace

from ortools.sat.python import cp_model
from pydantic import ValidationError

from src.data_models import (Assignment, ConstraintType, Day, SchoolScheduleInput, Section, Subject,
    Teacher, TeacherConstraint, ScheduledAssignment, WeeklySchedule, TimeSlot, ScheduleEntry)
from src.domain.constraints import unsupported_constraint_guidance
from src.services.teacher_break_rule import add_teacher_break_rules, break_violation_periods
from src.services.constraint_compliance import evaluate_constraint_compliance
from src.services.emergency_rule_audit import audit_registered_rules
from src.services.editable_schedule_rules import extended_schedule_errors
from src.solver_engine import SchoolScheduler


def school(hard=False, day=None, enabled=True):
    return SchoolScheduleInput(teachers=[Teacher(id="T1", name="Teacher"), Teacher(id="T2", name="Co-teacher")],
        subjects=[Subject(id="S1", name="Subject")], sections=[Section(id="A1", name="A1", grade="1")],
        assignments=[Assignment(id="R1", teacher_id="T1", co_teacher_id="T2", is_co_teaching=True,
            subject_id="S1", section_id="A1", hours_per_week=5)],
        days=[Day.MONDAY, Day.TUESDAY], periods_per_day=7,
        constraints=[TeacherConstraint(id="REST", teacher_id="T2", constraint_type=ConstraintType.TEACHER_BREAK_AFTER_CONSECUTIVE,
            min_consecutive_periods=4, is_hard=hard, weight=10, day=day, is_enabled=enabled)])


def timetable(periods, day=Day.MONDAY):
    return WeeklySchedule(scheduled_assignments=[ScheduledAssignment(requirement_id="R1", entries=[
        ScheduleEntry(assignment_id="R1", teacher_id="T1", co_teacher_id="T2", subject_id="S1", section_id="A1",
            slot=TimeSlot(day=day, period=p)) for p in periods])])


def fixed_model(data, periods, day=Day.MONDAY):
    model = cp_model.CpModel()
    days = [d.value for d in data.schedule_frame.days]
    work = {(tid, di, pi): int(d == day.value and pi + 1 in periods)
            for tid in ["T1", "T2"] for di, d in enumerate(days) for pi in range(7)}
    context = SimpleNamespace(model=model, payload=data, teacher_working=work,
        teacher_ids={"T1", "T2"}, day_values=days, num_periods=7)
    model.Minimize(sum(add_teacher_break_rules(context)))
    solver = cp_model.CpSolver()
    status = solver.Solve(model)
    return status, solver


class TeacherBreakTests(unittest.TestCase):
    def test_soft_violation_is_exact_requested_weight(self):
        status, solver = fixed_model(school(), [1, 2, 3, 4, 5])
        self.assertEqual(status, cp_model.OPTIMAL)
        self.assertEqual(solver.ObjectiveValue(), 10)

    def test_hard_forbids_fifth_consecutive_period(self):
        status, _ = fixed_model(school(hard=True), [1, 2, 3, 4, 5])
        self.assertEqual(status, cp_model.INFEASIBLE)

    def test_rest_immediately_after_four_has_zero_penalty(self):
        status, solver = fixed_model(school(hard=True), [1, 2, 3, 4, 6])
        self.assertEqual(status, cp_model.OPTIMAL)
        self.assertEqual(solver.ObjectiveValue(), 0)

    def test_end_of_day_needs_no_extra_slot(self):
        self.assertEqual(break_violation_periods([4, 5, 6, 7], 4, 7), [])

    def test_multiple_excess_periods_are_counted(self):
        self.assertEqual(break_violation_periods(range(1, 8), 4, 7), [5, 6, 7])

    def test_day_scope_and_disabled_rules(self):
        for data in [school(day=Day.TUESDAY), school(enabled=False)]:
            _, solver = fixed_model(data, [1, 2, 3, 4, 5])
            self.assertEqual(solver.ObjectiveValue(), 0)

    def test_co_teaching_compliance_and_independent_audit_agree(self):
        data = school(hard=True)
        schedule = timetable([1, 2, 3, 4, 5])
        result = evaluate_constraint_compliance(data, schedule)[0]
        self.assertEqual(result.percentage, 50)
        audit = audit_registered_rules(data, schedule)[0]
        self.assertEqual(audit["violation_units"], 1)
        self.assertTrue(any("συνεχόμενη" in e for e in extended_schedule_errors(data, schedule)))

    def test_compliant_schedule_audits_as_satisfied(self):
        data = school()
        schedule = timetable([1, 2, 3, 4, 6])
        self.assertEqual(evaluate_constraint_compliance(data, schedule)[0].percentage, 100)
        self.assertEqual(audit_registered_rules(data, schedule)[0]["violation_units"], 0)

    def test_new_type_is_supported_and_requires_block_size(self):
        self.assertIsNone(unsupported_constraint_guidance(school().constraints[0]))
        with self.assertRaises(ValidationError):
            TeacherConstraint(teacher_id="T1", constraint_type=ConstraintType.TEACHER_BREAK_AFTER_CONSECUTIVE)

    def test_weight_is_included_in_candidate_quality_and_improvement(self):
        from src.services.schedule_quality import schedule_quality
        data = school()
        data.solver_rules.optimize_teacher_gaps = False
        bad = schedule_quality(data, timetable([1, 2, 3, 4, 5]))
        good = schedule_quality(data, timetable([1, 2, 3, 4, 6]))
        self.assertTrue(bad['weight_aware_acceptance'])
        self.assertEqual(bad['weighted_preference_cost'], 10)
        self.assertEqual(good['weighted_preference_cost'], 0)

    def test_full_scheduler_respects_break_across_different_subjects(self):
        data = school(hard=True)
        data.teaching_requirements = [Assignment(id=f"R{i}", teacher_id="T1", subject_id=f"S{i}", section_id="A1", hours_per_week=1)
                                      for i in range(1, 6)]
        data.subjects = [Subject(id=f"S{i}", name=f"Subject {i}") for i in range(1, 6)]
        data.constraints[0].teacher_id = "T1"
        data.schedule_frame.days = [Day.MONDAY]
        data.schedule_frame.periods_per_day = 6
        data.solver_rules.avoid_student_gaps = False
        data.solver_rules.enforce_max_continuous = False
        data.sync_legacy_from_core()
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible, result.diagnostics)
        periods = [slot["period"] for slots in result.assignment_slots.values() for slot in slots]
        self.assertEqual(len(periods), 5)
        self.assertEqual(break_violation_periods(periods, 4, 6), [])


if __name__ == "__main__":
    unittest.main()
