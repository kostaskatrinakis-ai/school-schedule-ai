import unittest

from src.data_models import (
    Assignment,
    ConstraintType,
    Day,
    SchoolScheduleInput,
    Section,
    SolverRules,
    Subject,
    Teacher,
    TeacherConstraint,
)
from src.solver_engine import HAS_ORTOOLS, SchoolScheduler, apply_solution_to_input


@unittest.skipUnless(HAS_ORTOOLS, "ortools is not installed")
class TestSolverEngine(unittest.TestCase):
    def test_feasible_solution_and_overwrite_entries(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T1", name="Teacher 1", max_weekly_hours=20),
                Teacher(id="T2", name="Teacher 2", max_weekly_hours=20),
            ],
            subjects=[
                Subject(id="MATH", name="Mathematics"),
                Subject(id="PHYS", name="Physics"),
            ],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(id="A1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=2),
                Assignment(id="A2", teacher_id="T2", subject_id="PHYS", section_id="A1", hours_per_week=2),
            ],
            constraints=[],
            days=[Day.MONDAY, Day.TUESDAY],
            periods_per_day=3,
        )

        scheduler = SchoolScheduler(data)
        result = scheduler.solve()

        self.assertTrue(result.feasible)
        self.assertEqual(result.status in {"OPTIMAL", "FEASIBLE"}, True)
        self.assertEqual(len(result.assignment_slots["A1"]), 2)
        self.assertEqual(len(result.assignment_slots["A2"]), 2)

        written = apply_solution_to_input(data, result, overwrite=True)
        self.assertEqual(written, 4)
        self.assertEqual(len(data.assignments[0].schedule_entries), 2)

    def test_unavailable_constraint_is_enforced(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher 1", max_weekly_hours=20)],
            subjects=[Subject(id="MATH", name="Mathematics")],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(id="A1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=1),
            ],
            constraints=[
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.UNAVAILABLE,
                    day=Day.MONDAY,
                    period=1,
                    is_hard=True,
                )
            ],
            days=[Day.MONDAY, Day.TUESDAY],
            periods_per_day=2,
        )

        scheduler = SchoolScheduler(data)
        result = scheduler.solve()
        self.assertTrue(result.feasible)

        slots = result.assignment_slots["A1"]
        self.assertEqual(len(slots), 1)
        self.assertFalse(slots[0]["day"] == Day.MONDAY.value and slots[0]["period"] == 1)

    def test_max_continuous_three_hours_hard_constraint(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher 1", max_weekly_hours=20)],
            subjects=[Subject(id="MATH", name="Mathematics")],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(id="A1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=4),
            ],
            constraints=[],
            days=[Day.MONDAY],
            periods_per_day=4,
        )

        scheduler = SchoolScheduler(data)
        result = scheduler.solve()

        self.assertFalse(result.feasible)
        self.assertEqual(result.status, "INFEASIBLE")

    def test_disable_max_continuous_rule_allows_solution(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher 1", max_weekly_hours=20)],
            subjects=[Subject(id="MATH", name="Mathematics")],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(id="A1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=4),
            ],
            constraints=[],
            solver_rules=SolverRules(enforce_max_continuous=False),
            days=[Day.MONDAY],
            periods_per_day=4,
        )

        scheduler = SchoolScheduler(data)
        result = scheduler.solve()

        self.assertTrue(result.feasible)
        self.assertIn(result.status, {"OPTIMAL", "FEASIBLE"})

    def test_split_language_can_overlap_each_other_but_not_with_base_section(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_BASE", name="Base Teacher", max_weekly_hours=20),
                Teacher(id="T_FR", name="French Teacher", max_weekly_hours=20),
                Teacher(id="T_DE", name="German Teacher", max_weekly_hours=20),
            ],
            subjects=[
                Subject(id="MATH", name="Mathematics"),
                Subject(id="2LANG_GYM", name="2nd Language"),
            ],
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A1_FR", name="A1 FR", grade="1"),
                Section(id="A1_DE", name="A1 DE", grade="1"),
            ],
            assignments=[
                Assignment(id="ASN_BASE", teacher_id="T_BASE", subject_id="MATH", section_id="A1", hours_per_week=1),
                Assignment(id="ASN_FR", teacher_id="T_FR", subject_id="2LANG_GYM", section_id="A1_FR", hours_per_week=1),
                Assignment(id="ASN_DE", teacher_id="T_DE", subject_id="2LANG_GYM", section_id="A1_DE", hours_per_week=1),
            ],
            constraints=[],
            days=[Day.MONDAY],
            periods_per_day=2,
        )

        # Group synchronization is independent of the general subject-spread setting.
        data.solver_rules.enforce_different_days_for_short_subjects = False
        # These legacy synchronization fixtures have no pupil membership counts.
        data.solver_rules.avoid_student_gaps = False
        scheduler = SchoolScheduler(data)
        result = scheduler.solve()

        self.assertTrue(result.feasible, result.diagnostics)
        base_slot = result.assignment_slots["ASN_BASE"][0]
        fr_slot = result.assignment_slots["ASN_FR"][0]
        de_slot = result.assignment_slots["ASN_DE"][0]

        # FR and DE can run at the same time for split groups.
        self.assertEqual(fr_slot["day"], de_slot["day"])
        self.assertEqual(fr_slot["period"], de_slot["period"])
        # But base section lesson must be at a different period.
        self.assertNotEqual((base_slot["day"], base_slot["period"]), (fr_slot["day"], fr_slot["period"]))

    def test_split_language_sync_rejects_same_teacher_in_fr_de(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T_LANG", name="Language Teacher", max_weekly_hours=20)],
            subjects=[Subject(id="2LANG_GYM", name="2nd Foreign Language")],
            sections=[
                Section(id="A1_FR", name="A1 FR", grade="1"),
                Section(id="A1_DE", name="A1 DE", grade="1"),
            ],
            assignments=[
                Assignment(
                    id="ASN_FR",
                    teacher_id="T_LANG",
                    subject_id="2LANG_GYM",
                    section_id="A1_FR",
                    hours_per_week=1,
                ),
                Assignment(
                    id="ASN_DE",
                    teacher_id="T_LANG",
                    subject_id="2LANG_GYM",
                    section_id="A1_DE",
                    hours_per_week=1,
                ),
            ],
            constraints=[],
            days=[Day.MONDAY],
            periods_per_day=2,
        )

        scheduler = SchoolScheduler(data)
        result = scheduler.solve()

        self.assertFalse(result.feasible)
        self.assertFalse(any("Skipped FR/DE hard sync" in diag for diag in result.diagnostics))

    def test_shadow_base_two_lang_is_unscheduled_with_split_sync(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_MATH", name="Math Teacher", max_weekly_hours=20),
                Teacher(id="T_BASE_LANG", name="Base Lang Teacher", max_weekly_hours=20),
                Teacher(id="T_FR", name="French Teacher", max_weekly_hours=20),
                Teacher(id="T_DE", name="German Teacher", max_weekly_hours=20),
            ],
            subjects=[
                Subject(id="MATH", name="Mathematics"),
                Subject(id="2LANG_GYM", name="2nd Language"),
            ],
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A1_FR", name="A1 FR", grade="1"),
                Section(id="A1_DE", name="A1 DE", grade="1"),
            ],
            assignments=[
                Assignment(id="ASN_MATH", teacher_id="T_MATH", subject_id="MATH", section_id="A1", hours_per_week=2),
                Assignment(id="ASN_BASE_LANG", teacher_id="T_BASE_LANG", subject_id="2LANG_GYM", section_id="A1", hours_per_week=2),
                Assignment(id="ASN_FR", teacher_id="T_FR", subject_id="2LANG_GYM", section_id="A1_FR", hours_per_week=2),
                Assignment(id="ASN_DE", teacher_id="T_DE", subject_id="2LANG_GYM", section_id="A1_DE", hours_per_week=2),
            ],
            constraints=[],
            days=[Day.MONDAY, Day.TUESDAY],
            periods_per_day=2,
        )

        # Group synchronization is independent of the general subject-spread setting.
        data.solver_rules.enforce_different_days_for_short_subjects = False
        # These legacy synchronization fixtures have no pupil membership counts.
        data.solver_rules.avoid_student_gaps = False
        scheduler = SchoolScheduler(data)
        result = scheduler.solve()

        self.assertTrue(result.feasible, result.diagnostics)
        self.assertEqual(len(result.assignment_slots["ASN_BASE_LANG"]), 0)

        fr_slots = {(slot["day"], slot["period"]) for slot in result.assignment_slots["ASN_FR"]}
        de_slots = {(slot["day"], slot["period"]) for slot in result.assignment_slots["ASN_DE"]}
        math_slots = {(slot["day"], slot["period"]) for slot in result.assignment_slots["ASN_MATH"]}

        self.assertEqual(fr_slots, de_slots)
        self.assertTrue(fr_slots.isdisjoint(math_slots))


if __name__ == "__main__":
    unittest.main()
