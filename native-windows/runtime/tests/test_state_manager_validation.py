import unittest

from src.data_models import (
    Assignment,
    ConstraintType,
    Day,
    Room,
    RoomUsageMode,
    SchoolScheduleInput,
    Section,
    Subject,
    Teacher,
    TeacherConstraint,
)
from src.state_manager import (
    StateManager,
    _cleanup_base_assignments_to_existing_teaching_groups,
    _cleanup_base_two_lang_assignments_to_teaching_groups,
    _cleanup_two_lang_subjects,
    _cleanup_unscheduled_import_assignment_duplicates,
)


class TestStateManagerValidation(unittest.TestCase):
    def setUp(self):
        self.state_manager = StateManager()

    def test_unknown_constraint_teacher_is_warning_not_fatal(self):
        input_data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher One")],
            subjects=[Subject(id="SUB1", name="Math")],
            sections=[Section(id="A1", name="A1", grade="1")],
            assignments=[
                Assignment(
                    id="ASN1",
                    teacher_id="T1",
                    subject_id="SUB1",
                    section_id="A1",
                    hours_per_week=2,
                )
            ],
            constraints=[
                TeacherConstraint(
                    teacher_id="UNKNOWN_TEACHER",
                    constraint_type=ConstraintType.UNAVAILABLE,
                    day=Day.MONDAY,
                    period=1,
                )
            ],
        )

        can_solve, diagnostics = self.state_manager.can_solve(input_data=input_data)

        self.assertTrue(can_solve)
        self.assertTrue(
            any("Προειδοποίηση: Υπάρχει περιορισμός για άγνωστο καθηγητή" in d for d in diagnostics)
        )

    def test_sections_without_assignments_report_warning(self):
        input_data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher One")],
            subjects=[Subject(id="SUB1", name="Math")],
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A2", name="A2", grade="1"),
            ],
            assignments=[
                Assignment(
                    id="ASN1",
                    teacher_id="T1",
                    subject_id="SUB1",
                    section_id="A1",
                    hours_per_week=2,
                )
            ],
            constraints=[],
        )

        can_solve, diagnostics = self.state_manager.can_solve(input_data=input_data)

        self.assertTrue(can_solve)
        self.assertTrue(any("Προειδοποίηση: Τα παρακάτω τμήματα δεν έχουν αναθέσεις" in d for d in diagnostics))

    def test_unscheduled_exact_duplicate_assignments_are_collapsed_for_any_id(self):
        input_data = SchoolScheduleInput(
            teachers=[Teacher(id="T_FR", name="French Teacher")],
            subjects=[Subject(id="FR_GYM", name="Γαλλικά")],
            sections=[Section(id="GRP_A1_FR", name="A1 Γαλλικά", grade="1", is_teaching_group=True, member_section_ids=["A1"], group_subject_ids=["FR_GYM"])],
            assignments=[
                Assignment(id="FR_GYM", teacher_id="T_FR", subject_id="FR_GYM", section_id="GRP_A1_FR", hours_per_week=2, assignment_type="A/B"),
                Assignment(id="FR_GYM_2", teacher_id="T_FR", subject_id="FR_GYM", section_id="GRP_A1_FR", hours_per_week=2, assignment_type="A"),
            ],
            constraints=[],
        )

        changed = _cleanup_unscheduled_import_assignment_duplicates(input_data)

        self.assertTrue(changed)
        self.assertEqual(len(input_data.teaching_requirements), 1)
        self.assertEqual(len(input_data.assignments), 1)
        self.assertEqual(input_data.assignments[0].id, "FR_GYM")

    def test_split_without_base_section_is_fatal(self):
        input_data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher One")],
            subjects=[Subject(id="2LANG_GYM", name="2nd Language")],
            sections=[Section(id="A1_FR", name="A1 FR", grade="1")],
            assignments=[
                Assignment(
                    id="ASN_FR",
                    teacher_id="T1",
                    subject_id="2LANG_GYM",
                    section_id="A1_FR",
                    hours_per_week=2,
                )
            ],
            constraints=[],
        )

        can_solve, diagnostics = self.state_manager.can_solve(input_data=input_data)

        self.assertFalse(can_solve)
        self.assertTrue(any("δεν έχει βασικό τμήμα" in d for d in diagnostics))

    def test_unequal_fr_de_split_hours_is_fatal(self):
        input_data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_FR", name="French"),
                Teacher(id="T_DE", name="German"),
            ],
            subjects=[Subject(id="2LANG_GYM", name="2nd Language")],
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A1_FR", name="A1 FR", grade="1"),
                Section(id="A1_DE", name="A1 DE", grade="1"),
            ],
            assignments=[
                Assignment(id="ASN_FR", teacher_id="T_FR", subject_id="2LANG_GYM", section_id="A1_FR", hours_per_week=2),
                Assignment(id="ASN_DE", teacher_id="T_DE", subject_id="2LANG_GYM", section_id="A1_DE", hours_per_week=1),
            ],
            constraints=[],
        )

        can_solve, diagnostics = self.state_manager.can_solve(input_data=input_data)

        self.assertFalse(can_solve)
        self.assertTrue(any("Ασυνεπής split 2LANG" in d for d in diagnostics))

    def test_shadow_base_two_lang_is_warning(self):
        input_data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_BASE", name="Base"),
                Teacher(id="T_FR", name="French"),
                Teacher(id="T_DE", name="German"),
            ],
            subjects=[Subject(id="2LANG_GYM", name="2nd Language")],
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A1_FR", name="A1 FR", grade="1"),
                Section(id="A1_DE", name="A1 DE", grade="1"),
            ],
            assignments=[
                Assignment(id="ASN_BASE", teacher_id="T_BASE", subject_id="2LANG_GYM", section_id="A1", hours_per_week=2),
                Assignment(id="ASN_FR", teacher_id="T_FR", subject_id="2LANG_GYM", section_id="A1_FR", hours_per_week=2),
                Assignment(id="ASN_DE", teacher_id="T_DE", subject_id="2LANG_GYM", section_id="A1_DE", hours_per_week=2),
            ],
            constraints=[],
        )

        can_solve, diagnostics = self.state_manager.can_solve(input_data=input_data)

        self.assertTrue(can_solve)
        self.assertTrue(any("Προειδοποίηση: Βρέθηκαν base 2LANG αναθέσεις που γίνονται shadow" in d for d in diagnostics))

    def test_same_teacher_on_fr_and_de_split_is_fatal_for_sync(self):
        input_data = SchoolScheduleInput(
            teachers=[Teacher(id="T_LANG", name="Language Teacher")],
            subjects=[Subject(id="2LANG_GYM", name="2nd Language")],
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="A1_FR", name="A1 FR", grade="1"),
                Section(id="A1_DE", name="A1 DE", grade="1"),
            ],
            assignments=[
                Assignment(id="ASN_FR", teacher_id="T_LANG", subject_id="2LANG_GYM", section_id="A1_FR", hours_per_week=2),
                Assignment(id="ASN_DE", teacher_id="T_LANG", subject_id="2LANG_GYM", section_id="A1_DE", hours_per_week=2),
            ],
            constraints=[],
        )

        can_solve, diagnostics = self.state_manager.can_solve(input_data=input_data)

        self.assertFalse(can_solve)
        self.assertTrue(any("διδάσκει και FR και DE" in d for d in diagnostics))

    def test_update_sections_cleans_orphan_assignments_and_room_links(self):
        original_data = self.state_manager.data.model_copy(deep=True)
        try:
            self.state_manager.data = SchoolScheduleInput(
                teachers=[Teacher(id="T1", name="Teacher One")],
                subjects=[Subject(id="SUB1", name="Math")],
                sections=[Section(id="A1", name="A1", grade="1", count=24)],
                assignments=[
                    Assignment(
                        id="ASN1",
                        teacher_id="T1",
                        subject_id="SUB1",
                        section_id="A1",
                        hours_per_week=2,
                    )
                ],
                rooms=[
                    Room(
                        id="ROOM_A1",
                        name="Αίθουσα A1",
                        usage_mode=RoomUsageMode.SECTION_HOME,
                        assigned_section_id="A1",
                    )
                ],
            )

            self.state_manager.update_sections_from_dicts([])
            diagnostics = self.state_manager.get_pre_solve_diagnostics()

            self.assertEqual(self.state_manager.data.sections, [])
            self.assertEqual(self.state_manager.data.assignments, [])
            self.assertEqual(self.state_manager.data.teaching_requirements, [])
            self.assertEqual(self.state_manager.data.rooms[0].assigned_section_id, None)
            self.assertEqual(self.state_manager.data.rooms[0].usage_mode, RoomUsageMode.GENERAL)
            self.assertTrue(any("Δεν υπάρχουν τμήματα." in message for message in diagnostics))
            self.assertFalse(any("άγνωστο τμήμα" in message for message in diagnostics))
        finally:
            self.state_manager.data = original_data
            self.state_manager.save_data(self.state_manager.data)

    def test_save_data_sanitizes_room_name_artifacts(self):
        original_data = self.state_manager.data.model_copy(deep=True)
        try:
            dirty_data = SchoolScheduleInput(
                sections=[Section(id="A1", name="A1", grade="1", count=24)],
                rooms=[
                    Room(
                        id="ROOM_A1",
                        name="1 αποκλειστικα",
                        usage_mode=RoomUsageMode.SECTION_HOME,
                        assigned_section_id="A1",
                    )
                ],
            )

            self.state_manager.save_data(dirty_data)

            self.assertEqual(self.state_manager.data.rooms[0].name, "1")
        finally:
            self.state_manager.data = original_data
            self.state_manager.save_data(self.state_manager.data)

    def test_cleanup_two_lang_subjects_migrates_legacy_family_to_specific_subject_ids(self):
        input_data = SchoolScheduleInput(
            school_type="gymnasium",
            teachers=[
                Teacher(id="T_FR", name="French Teacher", specialty="ΠΕ05 (Γαλλικής)"),
                Teacher(id="T_DE", name="German Teacher", specialty="ΠΕ07 (Γερμανικής)"),
            ],
            subjects=[Subject(id="2LANG_GYM", name="2nd Language")],
            sections=[
                Section(id="A1", name="A1", grade="1", count=24),
                Section(
                    id="GRP_A1_FR",
                    name="A1 Γαλλικά",
                    grade="1",
                    count=12,
                    is_teaching_group=True,
                    member_section_ids=["A1"],
                    parallel_group_id="LANG_A1",
                    group_subject_ids=["2LANG_GYM"],
                ),
                Section(
                    id="GRP_A1_DE",
                    name="A1 Γερμανικά",
                    grade="1",
                    count=12,
                    is_teaching_group=True,
                    member_section_ids=["A1"],
                    parallel_group_id="LANG_A1",
                    group_subject_ids=["2LANG_GYM"],
                ),
            ],
            assignments=[
                Assignment(id="ASN_FR", teacher_id="T_FR", subject_id="2LANG_GYM", section_id="GRP_A1_FR", hours_per_week=2),
                Assignment(id="ASN_DE", teacher_id="T_DE", subject_id="2LANG_GYM", section_id="GRP_A1_DE", hours_per_week=2),
            ],
        )

        changed = _cleanup_two_lang_subjects(input_data)

        self.assertTrue(changed)
        self.assertIn("FR_GYM", {subject.id for subject in input_data.subjects})
        self.assertIn("DE_GYM", {subject.id for subject in input_data.subjects})
        self.assertNotIn("2LANG_GYM", {subject.id for subject in input_data.subjects})
        self.assertEqual(
            [section.group_subject_ids for section in input_data.sections if getattr(section, "is_teaching_group", False)],
            [["FR_GYM"], ["DE_GYM"]],
        )
        self.assertEqual(
            [assignment.subject_id for assignment in input_data.assignments],
            ["FR_GYM", "DE_GYM"],
        )

    def test_cleanup_base_two_lang_assignments_creates_teaching_groups_and_retargets_schedule(self):
        input_data = SchoolScheduleInput(
            school_type="gymnasium",
            teachers=[
                Teacher(id="T_FR", name="French Teacher", specialty="ΠΕ05"),
                Teacher(id="T_DE", name="German Teacher", specialty="ΠΕ07"),
            ],
            subjects=[
                Subject(id="FR_GYM", name="Γαλλικά"),
                Subject(id="DE_GYM", name="Γερμανικά"),
            ],
            sections=[
                Section(id="A1", name="A1", grade="1", count=24),
            ],
            assignments=[
                Assignment(
                    id="ASN_FR",
                    teacher_id="T_FR",
                    subject_id="FR_GYM",
                    section_id="A1",
                    hours_per_week=2,
                    schedule_entries=[
                        {"day": "Monday", "period": 1},
                    ],
                ),
                Assignment(
                    id="ASN_DE",
                    teacher_id="T_DE",
                    subject_id="DE_GYM",
                    section_id="A1",
                    hours_per_week=2,
                    schedule_entries=[
                        {"day": "Monday", "period": 1},
                    ],
                ),
            ],
        )
        input_data.sync_core_from_legacy()

        changed = _cleanup_base_two_lang_assignments_to_teaching_groups(input_data)

        self.assertTrue(changed)
        teaching_groups = [section for section in input_data.sections if getattr(section, "is_teaching_group", False)]
        self.assertEqual(len(teaching_groups), 2)
        self.assertEqual(
            sorted(tuple(section.group_subject_ids) for section in teaching_groups),
            [("DE_GYM",), ("FR_GYM",)],
        )
        self.assertTrue(all(section.member_section_ids == ["A1"] for section in teaching_groups))
        self.assertTrue(all(str(section.parallel_group_id).startswith("LANG_") for section in teaching_groups))
        self.assertEqual(
            sorted((assignment.subject_id, assignment.section_id) for assignment in input_data.assignments),
            sorted(
                [
                    ("FR_GYM", next(section.id for section in teaching_groups if section.group_subject_ids == ["FR_GYM"])),
                    ("DE_GYM", next(section.id for section in teaching_groups if section.group_subject_ids == ["DE_GYM"])),
                ]
            ),
        )
        scheduled_section_ids = {
            entry.section_id
            for scheduled_assignment in input_data.base_schedule.scheduled_assignments
            for entry in scheduled_assignment.entries
        }
        self.assertEqual(
            scheduled_section_ids,
            {assignment.section_id for assignment in input_data.assignments},
        )

    def test_cleanup_unscheduled_import_duplicates_removes_redundant_import_assignment(self):
        input_data = SchoolScheduleInput(
            school_type="gymnasium",
            teachers=[Teacher(id="T_DE", name="German Teacher", specialty="ΠΕ07")],
            subjects=[Subject(id="DE_GYM", name="Γερμανικά")],
            sections=[Section(id="A1", name="A1", grade="1", count=24)],
            assignments=[
                Assignment(
                    id="ASN_DE",
                    teacher_id="T_DE",
                    subject_id="DE_GYM",
                    section_id="A1",
                    hours_per_week=2,
                    assignment_type="A",
                    schedule_entries=[
                        {"day": "Wednesday", "period": 1},
                    ],
                ),
                Assignment(
                    id="IMP_A1_DE_GYM_T_DE_3",
                    teacher_id="T_DE",
                    subject_id="DE_GYM",
                    section_id="A1",
                    hours_per_week=2,
                    assignment_type="A",
                ),
            ],
        )
        input_data.sync_core_from_legacy()

        changed = _cleanup_unscheduled_import_assignment_duplicates(input_data)

        self.assertTrue(changed)
        self.assertEqual([assignment.id for assignment in input_data.assignments], ["ASN_DE"])

    def test_cleanup_base_assignments_retargets_existing_teaching_group(self):
        input_data = SchoolScheduleInput(
            school_type="gymnasium",
            teachers=[
                Teacher(id="T_TECH", name="Tech Teacher"),
                Teacher(id="T_IT", name="IT Teacher"),
            ],
            subjects=[
                Subject(id="TECH_GYM", name="Τεχνολογία"),
                Subject(id="IT_GYM", name="Πληροφορική"),
            ],
            sections=[
                Section(id="B1", name="B1", grade="2", count=24),
                Section(
                    id="GRP_B1_TECH",
                    name="B1 Τεχνολογία",
                    grade="2",
                    count=12,
                    is_teaching_group=True,
                    member_section_ids=["B1"],
                    parallel_group_id="STEM_B1",
                    group_subject_ids=["TECH_GYM"],
                ),
                Section(
                    id="GRP_B1_IT",
                    name="B1 Πληροφορική",
                    grade="2",
                    count=12,
                    is_teaching_group=True,
                    member_section_ids=["B1"],
                    parallel_group_id="STEM_B1",
                    group_subject_ids=["IT_GYM"],
                ),
            ],
            assignments=[
                Assignment(
                    id="ASN_TECH",
                    teacher_id="T_TECH",
                    subject_id="TECH_GYM",
                    section_id="B1",
                    hours_per_week=1,
                    schedule_entries=[{"day": "Monday", "period": 1}],
                ),
                Assignment(
                    id="ASN_IT",
                    teacher_id="T_IT",
                    subject_id="IT_GYM",
                    section_id="B1",
                    hours_per_week=1,
                    schedule_entries=[{"day": "Monday", "period": 1}],
                ),
            ],
        )
        input_data.sync_core_from_legacy()

        changed = _cleanup_base_assignments_to_existing_teaching_groups(input_data)

        self.assertTrue(changed)
        self.assertEqual(
            sorted((assignment.id, assignment.section_id) for assignment in input_data.assignments),
            [("ASN_IT", "GRP_B1_IT"), ("ASN_TECH", "GRP_B1_TECH")],
        )
        scheduled_section_ids = {
            entry.section_id
            for scheduled_assignment in input_data.base_schedule.scheduled_assignments
            for entry in scheduled_assignment.entries
        }
        self.assertEqual(scheduled_section_ids, {"GRP_B1_IT", "GRP_B1_TECH"})

    def test_seed_defaults_replaces_legacy_broad_gym_subjects_when_inactive(self):
        original_data = self.state_manager.data.model_copy(deep=True)
        try:
            self.state_manager.data = SchoolScheduleInput(
                school_type="gymnasium",
                subjects=[
                    Subject(id="ANC_GYM", name="Αρχαία Ελληνική Γλώσσα και Γραμματεία"),
                    Subject(id="MOD_GYM", name="Νεοελληνική Γλώσσα και Γραμματεία"),
                    Subject(id="ECON_GYM", name="Οικιακή Οικονομία / Οικονομικά"),
                ],
                sections=[Section(id="A1", name="A1", grade="1", count=24)],
            )

            self.state_manager.seed_defaults("gymnasium")
            subject_ids = {subject.id for subject in self.state_manager.data.subjects}

            self.assertNotIn("ANC_GYM", subject_ids)
            self.assertNotIn("MOD_GYM", subject_ids)
            self.assertNotIn("ECON_GYM", subject_ids)
            self.assertIn("ANC_LANG_GYM", subject_ids)
            self.assertIn("ODYSSEY_GYM", subject_ids)
            self.assertIn("MOD_LANG_GYM", subject_ids)
            self.assertIn("MOD_LIT_GYM", subject_ids)
            self.assertIn("HOME_ECON_GYM", subject_ids)
            self.assertIn("ECONOMICS_GYM", subject_ids)
        finally:
            self.state_manager.data = original_data
            self.state_manager.save_data(self.state_manager.data)


if __name__ == "__main__":
    unittest.main()
