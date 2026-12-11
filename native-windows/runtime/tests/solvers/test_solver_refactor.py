import unittest

from src.data_models import (
    Assignment,
    ConstraintType,
    Day,
    ReplanningRequest,
    Room,
    RoomType,
    RoomUsageMode,
    SchoolScheduleInput,
    Section,
    SolverRules,
    Subject,
    SubjectConstraint,
    Teacher,
    TeacherConstraint,
    WeeklySchedule,
)
from src.solver_engine import SchoolScheduler, apply_solution_to_input
from src.solvers.greedy_adapter import GreedySolverAdapter
from src.solvers.common import resolve_room_candidates


class TestSolverRefactor(unittest.TestCase):
    def test_solver_returns_typed_schedule_and_legacy_slots(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher 1", max_weekly_hours=20)],
            subjects=[Subject(id="MATH", name="Mathematics")],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[Assignment(id="A1", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=2)],
            constraints=[],
            days=[Day.MONDAY, Day.TUESDAY],
            periods_per_day=2,
        )

        result = SchoolScheduler(data).solve()
        self.assertTrue(result.assignment_slots is not None)
        self.assertTrue(hasattr(result, "schedule"))

        if result.feasible:
            written = apply_solution_to_input(data, result, overwrite=True)
            self.assertGreaterEqual(written, 2)
            self.assertEqual(len(data.assignments[0].schedule_entries), 2)

    def test_replanning_blocks_unavailable_room_on_affected_day(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher 1", max_weekly_hours=20)],
            subjects=[Subject(id="MATH", name="Mathematics")],
            sections=[Section(id="A1", name="A1", grade="1")],
            rooms=[Room(id="R1", name="Room 1", room_type=RoomType.CLASSROOM)],
            assignments=[
                Assignment(
                    id="A1",
                    teacher_id="T1",
                    subject_id="MATH",
                    section_id="A1",
                    hours_per_week=1,
                    room_id="R1",
                )
            ],
            constraints=[],
            days=[Day.MONDAY, Day.TUESDAY],
            periods_per_day=1,
        )

        replanning_request = ReplanningRequest(
            base_schedule=WeeklySchedule(),
            affected_day=Day.MONDAY,
            unavailable_room_ids=["R1"],
            locked_entries=[],
        )

        result = SchoolScheduler(data, replanning_request=replanning_request).solve()
        if result.feasible:
            self.assertEqual(result.assignment_slots["A1"][0]["day"], Day.TUESDAY.value)

    def test_subject_unavailable_constraint_is_enforced(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher 1", max_weekly_hours=20)],
            subjects=[Subject(id="MATH", name="Mathematics")],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(id="ASN_MATH", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=1),
            ],
            constraints=[
                SubjectConstraint(
                    subject_id="MATH",
                    constraint_type=ConstraintType.SUBJECT_UNAVAILABLE,
                    day=Day.MONDAY,
                    period=1,
                    is_hard=True,
                )
            ],
            days=[Day.MONDAY, Day.TUESDAY],
            periods_per_day=1,
        )

        result = SchoolScheduler(data).solve()

        self.assertTrue(result.feasible)
        self.assertEqual(result.assignment_slots["ASN_MATH"][0]["day"], Day.TUESDAY.value)

    def test_co_teacher_conflict_blocks_same_period(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T1", name="Teacher 1", max_weekly_hours=20),
                Teacher(id="T2", name="Teacher 2", max_weekly_hours=20),
                Teacher(id="T_CO", name="Co Teacher", max_weekly_hours=20),
            ],
            subjects=[
                Subject(id="MATH", name="Mathematics"),
                Subject(id="PHYS", name="Physics"),
            ],
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A2", name="A2", grade="1"),
            ],
            assignments=[
                Assignment(
                    id="ASN_MATH",
                    teacher_id="T1",
                    subject_id="MATH",
                    section_id="A1",
                    hours_per_week=1,
                    is_co_teaching=True,
                    co_teacher_id="T_CO",
                ),
                Assignment(
                    id="ASN_PHYS",
                    teacher_id="T2",
                    subject_id="PHYS",
                    section_id="A2",
                    hours_per_week=1,
                    is_co_teaching=True,
                    co_teacher_id="T_CO",
                ),
            ],
            constraints=[],
            solver_rules=SolverRules(avoid_student_gaps=False),
            days=[Day.MONDAY],
            periods_per_day=2,
        )

        result = SchoolScheduler(data).solve()

        self.assertTrue(result.feasible)
        math_slot = result.assignment_slots["ASN_MATH"][0]
        phys_slot = result.assignment_slots["ASN_PHYS"][0]
        self.assertEqual(math_slot["co_teacher_id"], "T_CO")
        self.assertEqual(phys_slot["co_teacher_id"], "T_CO")
        self.assertNotEqual((math_slot["day"], math_slot["period"]), (phys_slot["day"], phys_slot["period"]))
        self.assertEqual(result.metrics.teacher_conflicts, 0)

    def test_co_teacher_unavailable_constraint_is_enforced(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T1", name="Teacher 1", max_weekly_hours=20),
                Teacher(id="T_CO", name="Co Teacher", max_weekly_hours=20),
            ],
            subjects=[Subject(id="MATH", name="Mathematics")],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(
                    id="ASN_MATH",
                    teacher_id="T1",
                    subject_id="MATH",
                    section_id="A1",
                    hours_per_week=1,
                    is_co_teaching=True,
                    co_teacher_id="T_CO",
                ),
            ],
            constraints=[
                TeacherConstraint(
                    teacher_id="T_CO",
                    constraint_type=ConstraintType.UNAVAILABLE,
                    day=Day.MONDAY,
                    period=1,
                    is_hard=True,
                )
            ],
            days=[Day.MONDAY, Day.TUESDAY],
            periods_per_day=1,
        )

        result = SchoolScheduler(data).solve()

        self.assertTrue(result.feasible)
        self.assertEqual(result.assignment_slots["ASN_MATH"][0]["day"], Day.TUESDAY.value)

    def test_soft_unavailable_constraint_does_not_block_only_slot(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher 1", max_weekly_hours=20)],
            subjects=[Subject(id="MATH", name="Mathematics")],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(id="ASN_MATH", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=1),
            ],
            constraints=[
                TeacherConstraint(
                    teacher_id="T1",
                    constraint_type=ConstraintType.UNAVAILABLE,
                    day=Day.MONDAY,
                    period=1,
                    is_hard=False,
                    weight=25,
                )
            ],
            days=[Day.MONDAY],
            periods_per_day=1,
        )

        result = SchoolScheduler(data).solve()

        self.assertTrue(result.feasible)
        self.assertEqual(result.assignment_slots["ASN_MATH"][0]["period"], 1)

    def test_room_candidates_prioritize_subject_specific_then_home_room(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher 1", max_weekly_hours=20)],
            subjects=[
                Subject(id="MATH", name="Mathematics"),
                Subject(id="TECH", name="Technology"),
            ],
            sections=[Section(id="A1", name="A1", grade="1")],
            rooms=[
                Room(
                    id="ROOM_A1",
                    name="A1 Room",
                    room_type=RoomType.CLASSROOM,
                    usage_mode=RoomUsageMode.SECTION_HOME,
                    assigned_section_id="A1",
                ),
                Room(
                    id="TECH_ROOM",
                    name="Tech Room",
                    room_type=RoomType.OTHER,
                    usage_mode=RoomUsageMode.SUBJECT_SPECIFIC,
                    supported_subject_ids=["TECH"],
                ),
                Room(id="GENERAL_ROOM", name="General Room", room_type=RoomType.CLASSROOM),
            ],
            assignments=[
                Assignment(id="ASN_MATH", teacher_id="T1", subject_id="MATH", section_id="A1", hours_per_week=1),
                Assignment(id="ASN_TECH", teacher_id="T1", subject_id="TECH", section_id="A1", hours_per_week=1),
            ],
            constraints=[],
        )

        data.sync_core_from_legacy()
        math_requirement = next(requirement for requirement in data.teaching_requirements if requirement.id == "ASN_MATH")
        tech_requirement = next(requirement for requirement in data.teaching_requirements if requirement.id == "ASN_TECH")

        self.assertEqual(resolve_room_candidates(data, math_requirement)[0], "ROOM_A1")
        self.assertEqual(resolve_room_candidates(data, tech_requirement)[0], "TECH_ROOM")

    def test_greedy_writes_section_and_subject_room_assignments_to_schedule(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_MATH", name="Math Teacher", max_weekly_hours=20),
                Teacher(id="T_TECH", name="Tech Teacher", max_weekly_hours=20),
            ],
            subjects=[
                Subject(id="MATH", name="Mathematics"),
                Subject(id="TECH", name="Technology"),
            ],
            sections=[Section(id="A1", name="A1", grade="1")],
            rooms=[
                Room(id="A_GENERAL", name="General Room", room_type=RoomType.CLASSROOM),
                Room(
                    id="ROOM_A1",
                    name="A1 Room",
                    room_type=RoomType.CLASSROOM,
                    usage_mode=RoomUsageMode.SECTION_HOME,
                    assigned_section_id="A1",
                ),
                Room(
                    id="TECH_ROOM",
                    name="Tech Room",
                    room_type=RoomType.OTHER,
                    usage_mode=RoomUsageMode.SUBJECT_SPECIFIC,
                    supported_subject_ids=["TECH"],
                ),
            ],
            assignments=[
                Assignment(id="ASN_MATH", teacher_id="T_MATH", subject_id="MATH", section_id="A1", hours_per_week=1),
                Assignment(id="ASN_TECH", teacher_id="T_TECH", subject_id="TECH", section_id="A1", hours_per_week=1),
            ],
            constraints=[],
            days=[Day.MONDAY],
            periods_per_day=2,
        )

        result = GreedySolverAdapter().solve(data)

        self.assertTrue(result.feasible)
        self.assertEqual(result.assignment_slots["ASN_MATH"][0]["room_id"], "ROOM_A1")
        self.assertEqual(result.assignment_slots["ASN_TECH"][0]["room_id"], "TECH_ROOM")

    def test_greedy_places_stem_split_groups_at_same_time(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_MATH", name="Math Teacher", max_weekly_hours=20),
                Teacher(id="T_TECH", name="Tech Teacher", max_weekly_hours=20),
                Teacher(id="T_IT", name="IT Teacher", max_weekly_hours=20),
            ],
            subjects=[
                Subject(id="MATH", name="Mathematics"),
                Subject(id="TECH_GYM", name="Τεχνολογία"),
                Subject(id="IT_GYM", name="Πληροφορική"),
            ],
            sections=[
                Section(id="A1", name="A1", grade="1", count=26),
                Section(
                    id="GRP_A1_TECH",
                    name="A1 (Α ομάδα) Τεχνολογία",
                    grade="1",
                    count=13,
                    is_teaching_group=True,
                    member_section_ids=["A1"],
                    parallel_group_id="STEM_A1",
                    group_subject_ids=["TECH_GYM"],
                ),
                Section(
                    id="GRP_A1_IT",
                    name="A1 (Β ομάδα) Πληροφορική",
                    grade="1",
                    count=13,
                    is_teaching_group=True,
                    member_section_ids=["A1"],
                    parallel_group_id="STEM_A1",
                    group_subject_ids=["IT_GYM"],
                ),
            ],
            assignments=[
                Assignment(id="ASN_MATH", teacher_id="T_MATH", subject_id="MATH", section_id="A1", hours_per_week=1),
                Assignment(id="ASN_TECH", teacher_id="T_TECH", subject_id="TECH_GYM", section_id="GRP_A1_TECH", hours_per_week=1),
                Assignment(id="ASN_IT", teacher_id="T_IT", subject_id="IT_GYM", section_id="GRP_A1_IT", hours_per_week=1),
            ],
            constraints=[],
            days=[Day.MONDAY],
            periods_per_day=2,
        )

        result = GreedySolverAdapter().solve(data)

        self.assertTrue(result.feasible)
        math_slot = result.assignment_slots["ASN_MATH"][0]
        tech_slot = result.assignment_slots["ASN_TECH"][0]
        it_slot = result.assignment_slots["ASN_IT"][0]
        self.assertEqual((tech_slot["day"], tech_slot["period"]), (it_slot["day"], it_slot["period"]))
        self.assertNotEqual((math_slot["day"], math_slot["period"]), (tech_slot["day"], tech_slot["period"]))

    def test_greedy_places_combined_language_groups_at_same_time(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_CORE_1", name="Core Teacher 1", max_weekly_hours=20),
                Teacher(id="T_CORE_2", name="Core Teacher 2", max_weekly_hours=20),
                Teacher(id="T_FR", name="French Teacher", max_weekly_hours=20),
                Teacher(id="T_DE", name="German Teacher", max_weekly_hours=20),
            ],
            subjects=[
                Subject(id="CORE", name="Core"),
                Subject(id="FR_GYM", name="Γαλλικά"),
                Subject(id="DE_GYM", name="Γερμανικά"),
            ],
            sections=[
                Section(id="Γ1", name="Γ1", grade="3", count=25),
                Section(id="Γ2", name="Γ2", grade="3", count=25),
                Section(
                    id="GRP_Γ1_Γ2_FR",
                    name="Γ1+Γ2 Γαλλικά",
                    grade="3",
                    count=25,
                    is_teaching_group=True,
                    member_section_ids=["Γ1", "Γ2"],
                    parallel_group_id="LANG_Γ1_Γ2",
                    group_subject_ids=["FR_GYM"],
                ),
                Section(
                    id="GRP_Γ1_Γ2_DE",
                    name="Γ1+Γ2 Γερμανικά",
                    grade="3",
                    count=25,
                    is_teaching_group=True,
                    member_section_ids=["Γ1", "Γ2"],
                    parallel_group_id="LANG_Γ1_Γ2",
                    group_subject_ids=["DE_GYM"],
                ),
            ],
            assignments=[
                Assignment(id="ASN_CORE_1", teacher_id="T_CORE_1", subject_id="CORE", section_id="Γ1", hours_per_week=1),
                Assignment(id="ASN_CORE_2", teacher_id="T_CORE_2", subject_id="CORE", section_id="Γ2", hours_per_week=1),
                Assignment(id="ASN_FR", teacher_id="T_FR", subject_id="FR_GYM", section_id="GRP_Γ1_Γ2_FR", hours_per_week=1),
                Assignment(id="ASN_DE", teacher_id="T_DE", subject_id="DE_GYM", section_id="GRP_Γ1_Γ2_DE", hours_per_week=1),
            ],
            constraints=[],
            days=[Day.MONDAY],
            periods_per_day=2,
        )

        data.solver_rules.enforce_different_days_for_short_subjects = False
        result = GreedySolverAdapter().solve(data)

        self.assertTrue(result.feasible)
        fr_slot = result.assignment_slots["ASN_FR"][0]
        de_slot = result.assignment_slots["ASN_DE"][0]
        core_slots = {
            (result.assignment_slots["ASN_CORE_1"][0]["day"], result.assignment_slots["ASN_CORE_1"][0]["period"]),
            (result.assignment_slots["ASN_CORE_2"][0]["day"], result.assignment_slots["ASN_CORE_2"][0]["period"]),
        }
        language_slot = (fr_slot["day"], fr_slot["period"])
        self.assertEqual(language_slot, (de_slot["day"], de_slot["period"]))
        self.assertNotIn(language_slot, core_slots)


if __name__ == "__main__":
    unittest.main()
