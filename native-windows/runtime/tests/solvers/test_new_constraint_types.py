"""Tests για τους constraint types που μοντελοποιήθηκαν στο CP-SAT (2026-06)."""
import unittest

from src.data_models import (
    Assignment,
    ConstraintType,
    Day,
    GlobalConstraint,
    SchoolScheduleInput,
    Section,
    SectionConstraint,
    Subject,
    SubjectConstraint,
    Teacher,
    TeacherConstraint,
)
from src.domain.constraints import unsupported_constraint_guidance
from src.solver_engine import SchoolScheduler, default_solver_seed_count


def _base_input(**overrides) -> SchoolScheduleInput:
    payload = {
        "teachers": [Teacher(id="T1", name="Teacher 1", max_weekly_hours=25)],
        "subjects": [Subject(id="MATH", name="Mathematics")],
        "sections": [Section(id="A1", name="A1", grade="1")],
        "assignments": [
            Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=2),
        ],
        "constraints": [],
        "days": [Day.MONDAY, Day.TUESDAY],
        "periods_per_day": 4,
    }
    payload.update(overrides)
    return SchoolScheduleInput(**payload)


def _slots_by_day(result, assignment_id="ASN1"):
    slots = result.assignment_slots.get(assignment_id, [])
    by_day = {}
    for slot in slots:
        by_day.setdefault(slot["day"], []).append(int(slot["period"]))
    return by_day


class TestTeacherDayOff(unittest.TestCase):
    def test_specific_day_off_moves_lessons(self):
        data = _base_input(
            days=[Day.MONDAY, Day.TUESDAY, Day.WEDNESDAY],
            constraints=[
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.TEACHER_DAY_OFF,
                    day=Day.MONDAY,
                    is_hard=True,
                )
            ],
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        by_day = _slots_by_day(result)
        self.assertNotIn(Day.MONDAY.value, by_day)

    def test_floating_day_off_keeps_one_day_free(self):
        data = _base_input(
            days=[Day.MONDAY, Day.TUESDAY, Day.WEDNESDAY],
            constraints=[
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.TEACHER_DAY_OFF,
                    is_hard=True,
                )
            ],
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        by_day = _slots_by_day(result)
        # 2 ώρες σε ≤2 μέρες → τουλάχιστον μία από τις 3 μέρες μένει ελεύθερη.
        self.assertLessEqual(len(by_day), 2, f"Δεν έμεινε ελεύθερη μέρα: {by_day}")


class TestDailyHourBounds(unittest.TestCase):
    def test_max_daily_hours_hard_spreads_load(self):
        data = _base_input(
            assignments=[
                Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=4),
            ],
            constraints=[
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.MAX_DAILY_HOURS,
                    max_hours=2,
                    is_hard=True,
                )
            ],
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        by_day = _slots_by_day(result)
        for day_value, periods in by_day.items():
            self.assertLessEqual(len(periods), 2, f"Η μέρα {day_value} έχει {len(periods)} ώρες")

    def test_min_daily_hours_hard_blocks_single_hour_days(self):
        data = _base_input(
            assignments=[
                Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=4),
            ],
            constraints=[
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.MIN_DAILY_HOURS,
                    min_hours=2,
                    is_hard=True,
                )
            ],
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        by_day = _slots_by_day(result)
        for day_value, periods in by_day.items():
            self.assertGreaterEqual(len(periods), 2, f"Η μέρα {day_value} έχει μόνο {len(periods)} ώρα/ες")


class TestAvoidEdgePeriods(unittest.TestCase):
    def test_avoid_last_period_hard(self):
        data = _base_input(
            assignments=[
                Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=2),
            ],
            constraints=[
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.AVOID_LAST_PERIOD,
                    is_hard=True,
                )
            ],
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        for slots in _slots_by_day(result).values():
            for period in slots:
                self.assertLess(period, 4)

    def test_avoid_first_period_soft_is_accepted(self):
        data = _base_input(
            constraints=[
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.AVOID_FIRST_PERIOD,
                    is_hard=False,
                    weight=30,
                )
            ],
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)


class TestConsecutiveSubject(unittest.TestCase):
    def test_hard_consecutive_blocks_split_hours(self):
        from src.data_models import SolverRules

        constraints = [
            TeacherConstraint(
                teacher_id="T1",
                constraint_type=ConstraintType.UNAVAILABLE,
                day=Day.MONDAY,
                period=2,
                is_hard=True,
            ),
            TeacherConstraint(
                teacher_id="T1",
                constraint_type=ConstraintType.TEACHER_CONSECUTIVE_SUBJECT,
                subject_id="MATH",
                is_hard=True,
            ),
        ]
        data = _base_input(
            days=[Day.MONDAY],
            periods_per_day=3,
            constraints=constraints,
            solver_rules=SolverRules(
                avoid_student_gaps=False,
                enforce_different_days_for_short_subjects=False,
            ),
        )
        result = SchoolScheduler(data).solve()
        # Μόνο οι ώρες 1 και 3 είναι ελεύθερες → δεν γίνεται συνεχόμενο δίωρο.
        self.assertFalse(result.feasible)

    def test_hard_consecutive_allows_adjacent_hours(self):
        from src.data_models import SolverRules

        data = _base_input(
            days=[Day.MONDAY],
            periods_per_day=3,
            constraints=[
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.TEACHER_CONSECUTIVE_SUBJECT,
                    subject_id="MATH",
                    is_hard=True,
                ),
            ],
            solver_rules=SolverRules(
                avoid_student_gaps=False,
                enforce_different_days_for_short_subjects=False,
            ),
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        periods = sorted(_slots_by_day(result)[Day.MONDAY.value])
        self.assertEqual(periods[1] - periods[0], 1, f"Οι ώρες δεν είναι συνεχόμενες: {periods}")


class TestExplicitConsecutiveBlock(unittest.TestCase):
    def test_double_period_overrides_short_subject_spread_only_for_selected_section(self):
        from src.domain.requests import SolverRules
        data = _base_input(sections=[Section(id="A1",name="A1",grade="1"), Section(id="A2",name="A2",grade="1")],
                           assignments=[Assignment(id="ASN1",teacher_id="T1",subject_id="MATH",section_id="A1",hours_per_week=2),
                                        Assignment(id="ASN2",teacher_id="T1",subject_id="MATH",section_id="A2",hours_per_week=2)],
                           constraints=[TeacherConstraint(teacher_id="T1",subject_id="MATH",section_id="A1",
                                        constraint_type=ConstraintType.TEACHER_CONSECUTIVE_SUBJECT,min_consecutive_periods=2)],
                           solver_rules=SolverRules(avoid_student_gaps=False))
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        blocks = _slots_by_day(result, "ASN1")
        self.assertEqual(len(blocks), 1)
        periods = sorted(next(iter(blocks.values())))
        self.assertEqual(periods[1] - periods[0], 1)
        self.assertEqual(len(_slots_by_day(result, "ASN2")), 2)

    def test_impossible_block_reports_infeasible_instead_of_ignoring_it(self):
        data = _base_input(constraints=[
            TeacherConstraint(teacher_id="T1",subject_id="MATH",section_id="A1",constraint_type=ConstraintType.TEACHER_CONSECUTIVE_SUBJECT,min_consecutive_periods=2),
            TeacherConstraint(teacher_id="T1",constraint_type=ConstraintType.UNAVAILABLE,periods=[2,4]),
        ])
        result = SchoolScheduler(data).solve()
        self.assertFalse(result.feasible)


class TestMinDaysBetweenSubject(unittest.TestCase):
    def test_hard_spacing_skips_adjacent_days(self):
        data = _base_input(
            days=[Day.MONDAY, Day.TUESDAY, Day.WEDNESDAY],
            constraints=[
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.MIN_DAYS_BETWEEN_SUBJECT,
                    subject_id="MATH",
                    min_days_apart=2,
                    is_hard=True,
                )
            ],
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        used_days = sorted(_slots_by_day(result).keys())
        day_order = [Day.MONDAY.value, Day.TUESDAY.value, Day.WEDNESDAY.value]
        indexes = sorted(day_order.index(day) for day in used_days)
        self.assertEqual(len(indexes), 2)
        self.assertGreaterEqual(indexes[1] - indexes[0], 2, f"Οι μέρες είναι κοντά: {used_days}")


class TestSubjectSpread(unittest.TestCase):
    def test_hard_spread_caps_daily_hours(self):
        data = _base_input(
            assignments=[
                Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=4),
            ],
            constraints=[
                SubjectConstraint(
                    subject_id="MATH",
                    constraint_type=ConstraintType.SUBJECT_SPREAD,
                    is_hard=True,
                )
            ],
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        for day_value, periods in _slots_by_day(result).items():
            self.assertLessEqual(len(periods), 2, f"Η μέρα {day_value} έχει {len(periods)} ώρες MATH")


class TestSectionEarlyFinish(unittest.TestCase):
    def test_hard_early_finish_blocks_late_periods(self):
        data = _base_input(
            constraints=[
                SectionConstraint(
                    section_id="A1",
                    constraint_type=ConstraintType.SECTION_EARLY_FINISH,
                    period=1,
                    is_hard=True,
                )
            ],
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        for slots in _slots_by_day(result).values():
            for period in slots:
                self.assertEqual(period, 1)


class TestCoveragePriority(unittest.TestCase):
    def test_soft_coverage_never_drops_lesson_for_soft_penalty(self):
        from src.data_models import SolverRules

        data = _base_input(
            assignments=[
                Assignment(id="ASN1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=1),
            ],
            constraints=[
                # Βαριά soft ποινή σε κάθε διαθέσιμη ώρα: με το παλιό objective
                # (reward 100/μάθημα) ο solver προτιμούσε να ΜΗΝ βάλει το μάθημα.
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.UNAVAILABLE,
                    is_hard=False,
                    weight=100,
                )
            ],
            solver_rules=SolverRules(enforce_assignment_coverage=False),
        )
        result = SchoolScheduler(data).solve()
        self.assertTrue(result.feasible)
        slots = result.assignment_slots.get("ASN1", [])
        self.assertEqual(len(slots), 1, "Το two-stage objective έπρεπε να κρατήσει το μάθημα στο πρόγραμμα.")

    def test_feasible_solve_reports_solution_quality(self):
        from src.solvers.ortools_adapter import ORToolsSolverAdapter

        data = _base_input()
        result = ORToolsSolverAdapter().solve(payload=data, max_time_seconds=10)
        self.assertTrue(result.feasible)
        self.assertTrue(
            any("Ποιότητα λύσης" in line for line in result.diagnostics),
            f"Λείπει το optimality gap diagnostic: {result.diagnostics}",
        )


class TestUnsupportedGuidance(unittest.TestCase):
    def test_balance_daily_load_has_guidance(self):
        constraint = GlobalConstraint(constraint_type=ConstraintType.BALANCE_DAILY_LOAD)
        guidance = unsupported_constraint_guidance(constraint)
        self.assertIsNotNone(guidance)
        self.assertIn("optimize_daily_load_balance", guidance)

    def test_supported_type_has_no_guidance(self):
        constraint = TeacherConstraint(
            teacher_id="T1",
            constraint_type=ConstraintType.MAX_DAILY_HOURS,
            max_hours=4,
        )
        self.assertIsNone(unsupported_constraint_guidance(constraint))


class TestSeedConfiguration(unittest.TestCase):
    def test_seed_count_defaults_and_overrides(self):
        self.assertEqual(default_solver_seed_count(env={}), 1)
        self.assertEqual(default_solver_seed_count(env={"SCHOOL_SCHEDULE_SOLVER_SEEDS": "3"}), 3)
        self.assertEqual(default_solver_seed_count(env={"SCHOOL_SCHEDULE_SOLVER_SEEDS": "99"}), 5)
        self.assertEqual(default_solver_seed_count(env={"SCHOOL_SCHEDULE_SOLVER_SEEDS": "junk"}), 1)


if __name__ == "__main__":
    unittest.main()
