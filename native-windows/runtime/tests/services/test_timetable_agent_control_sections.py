import os
import tempfile
import unittest
import warnings
from unittest import mock

import pandas as pd

from src.data_models import (
    AssistantSettings,
    Day,
    EmergencyPlan,
    Room,
    ScheduleEntry,
    ScheduleReview,
    SchoolScheduleInput,
    ScheduledAssignment,
    Section,
    Subject,
    Teacher,
    TeachingRequirement,
    TimeSlot,
    WeeklySchedule,
)
from src.services.timetable_agent_control import (
    accept_emergency_schedule_candidate_payload,
    accept_schedule_candidate_payload,
    assistant_local_payload,
    apply_intent_payload,
    bulk_save_assignments_payload,
    bulk_save_constraints_payload,
    bulk_save_rooms_payload,
    bulk_save_sections_payload,
    bulk_save_subjects_payload,
    bulk_save_teachers_payload,
    build_general_sections_payload,
    build_teaching_groups_payload,
    constraint_compliance_report,
    convert_legacy_language_sections_payload,
    curriculum_coverage_payload,
    import_excel_payload,
    parse_constraints_rules_payload,
    preference_memory_status,
    refine_emergency_schedule_candidate_payload,
    refine_schedule_candidate_payload,
    schedule_preference_fit_payload,
    set_availability_grid_payload,
    subject_curriculum_payload,
)
from src.state_manager import StateManager


class TestTimetableAgentControlSections(unittest.TestCase):
    def setUp(self):
        auth = mock.patch("src.codex_agent_wrapper.CodexAgentWrapper.get_status", return_value={"authenticated": False})
        auth.start()
        self.addCleanup(auth.stop)

    def _manager(self, input_data: SchoolScheduleInput) -> tuple[tempfile.TemporaryDirectory, StateManager]:
        temp_dir = tempfile.TemporaryDirectory()
        original_cwd = os.getcwd()
        os.chdir(temp_dir.name)
        manager = StateManager()
        manager.data = input_data
        self.addCleanup(temp_dir.cleanup)
        self.addCleanup(os.chdir, original_cwd)
        return temp_dir, manager

    def _single_slot_schedule(self, day: Day = Day.MONDAY, period: int = 1) -> WeeklySchedule:
        return WeeklySchedule(
            scheduled_assignments=[
                ScheduledAssignment(
                    requirement_id="REQ_MATH",
                    entries=[
                        ScheduleEntry(
                            assignment_id="REQ_MATH",
                            teacher_id="T_MATH",
                            subject_id="MATH_GYM",
                            section_id="A1",
                            slot=TimeSlot(day=day, period=period),
                        )
                    ],
                )
            ]
        )

    def _minimal_scheduled_input(
        self,
        *,
        base_schedule=None,
        emergency_plans=None,
    ) -> SchoolScheduleInput:
        return SchoolScheduleInput(
            sections=[Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25)],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
            teaching_requirements=[
                TeachingRequirement(id="REQ_MATH", teacher_id="T_MATH", subject_id="MATH_GYM", section_id="A1", hours_per_week=1),
            ],
            base_schedule=base_schedule or self._single_slot_schedule(),
            emergency_plans=emergency_plans or [],
        )

    def test_build_general_sections_uses_total_students_and_max_size(self):
        _, manager = self._manager(SchoolScheduleInput())

        result = build_general_sections_payload(
            {
                "grade_num": "1",
                "total_students": 74,
                "max_students_per_section": 27,
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual([section.id for section in manager.data.sections], ["A1", "A2", "A3"])
        self.assertEqual([section.count for section in manager.data.sections], [25, 25, 24])

    def test_bulk_save_sections_replaces_sections_and_teaching_groups(self):
        input_data = SchoolScheduleInput(
            sections=[
                Section(id="OLD", name="Old", grade="1", count=20),
                Section(
                    id="OLD_FR",
                    name="Old Γαλλικά",
                    grade="1",
                    count=10,
                    is_teaching_group=True,
                    member_section_ids=["OLD"],
                    parallel_group_id="OLD_LANG",
                    group_subject_ids=["FR_GYM"],
                ),
            ]
        )
        _, manager = self._manager(input_data)

        result = bulk_save_sections_payload(
            {
                "sections": [
                    {"id": "A1", "name": "A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", "grade": "1", "count": 24},
                    {"id": "A2", "name": "A2 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", "grade": "1", "count": 23},
                ],
                "teaching_groups": [
                    {
                        "id": "A_LANG_FR",
                        "name": "Α Γαλλικά",
                        "grade": "1",
                        "count": 25,
                        "member_section_ids": "A1, A2",
                        "parallel_group_id": "A_LANG",
                        "group_subject_ids": "FR_GYM",
                    }
                ],
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual({section.id for section in manager.data.sections}, {"A1", "A2", "A_LANG_FR"})
        group = next(section for section in manager.data.sections if section.is_teaching_group)
        self.assertEqual(group.member_section_ids, ["A1", "A2"])
        self.assertEqual(group.parallel_group_id, "A_LANG")
        self.assertEqual(group.group_subject_ids, ["FR_GYM"])

    def test_bulk_save_sections_preserves_groups_when_group_key_is_omitted(self):
        input_data = SchoolScheduleInput(
            sections=[
                Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=24),
                Section(
                    id="A_LANG_FR",
                    name="Α Γαλλικά",
                    grade="1",
                    count=25,
                    is_teaching_group=True,
                    member_section_ids=["A1"],
                    parallel_group_id="A_LANG",
                    group_subject_ids=["FR_GYM"],
                ),
            ]
        )
        _, manager = self._manager(input_data)

        result = bulk_save_sections_payload(
            {
                "sections": [
                    {"id": "B1", "name": "B1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", "grade": "2", "count": 22},
                ],
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual({section.id for section in manager.data.sections}, {"B1", "A_LANG_FR"})
        group = next(section for section in manager.data.sections if section.id == "A_LANG_FR")
        self.assertTrue(group.is_teaching_group)
        self.assertEqual(group.member_section_ids, ["A1"])

    def test_import_sections_excel_preserves_teaching_group_columns(self):
        _, manager = self._manager(SchoolScheduleInput())

        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as handle:
            input_path = handle.name
        self.addCleanup(lambda: os.path.exists(input_path) and os.unlink(input_path))

        pd.DataFrame(
            [
                {
                    "name": "Γ1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ",
                    "grade": "3",
                    "count": 25,
                    "id": "Γ1",
                    "is_teaching_group": False,
                },
                {
                    "name": "Γ2 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ",
                    "grade": "3",
                    "count": 25,
                    "id": "Γ2",
                    "is_teaching_group": False,
                },
                {
                    "name": "Γ1+Γ2 Γαλλικά",
                    "grade": "3",
                    "count": 26,
                    "id": "GRP_Γ1_Γ2_FR",
                    "is_teaching_group": True,
                    "member_section_ids": "Γ1, Γ2",
                    "member_student_counts": "Γ1:12, Γ2:14",
                    "parallel_group_id": "LANG_Γ1_Γ2",
                    "group_subject_ids": "FR_GYM",
                },
                {
                    "name": "Γ1+Γ2 Γερμανικά",
                    "grade": "3",
                    "count": 24,
                    "id": "GRP_Γ1_Γ2_DE",
                    "is_teaching_group": True,
                    "member_section_ids": "Γ1, Γ2",
                    "member_student_counts": "Γ1:13, Γ2:11",
                    "parallel_group_id": "LANG_Γ1_Γ2",
                    "group_subject_ids": "DE_GYM",
                },
            ]
        ).to_excel(input_path, index=False)

        result = import_excel_payload(
            {"kind": "sections", "input_path": input_path},
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        teaching_groups = [section for section in manager.data.sections if section.is_teaching_group]
        self.assertEqual(len(teaching_groups), 2)
        self.assertTrue(all(section.member_section_ids == ["Γ1", "Γ2"] for section in teaching_groups))
        self.assertEqual({section.parallel_group_id for section in teaching_groups}, {"LANG_Γ1_Γ2"})
        self.assertEqual({tuple(section.group_subject_ids) for section in teaching_groups}, {("FR_GYM",), ("DE_GYM",)})
        by_subject = {section.group_subject_ids[0]: section for section in teaching_groups}
        self.assertEqual(by_subject["FR_GYM"].member_student_counts, {"Γ1": 12, "Γ2": 14})
        self.assertEqual(by_subject["DE_GYM"].member_student_counts, {"Γ1": 13, "Γ2": 11})

    def test_import_sections_excel_accepts_minimal_columns_without_numpy_truth_warning(self):
        _, manager = self._manager(SchoolScheduleInput())

        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as handle:
            input_path = handle.name
        self.addCleanup(lambda: os.path.exists(input_path) and os.unlink(input_path))

        pd.DataFrame(
            [
                {
                    "name": "Α1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ",
                    "grade": "1",
                    "count": 24,
                },
            ]
        ).to_excel(input_path, index=False)

        with warnings.catch_warnings():
            warnings.simplefilter("error", DeprecationWarning)
            result = import_excel_payload(
                {"kind": "sections", "input_path": input_path},
                state_manager=manager,
            )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual(len(manager.data.sections), 1)
        section = manager.data.sections[0]
        self.assertEqual(section.name, "Α1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ")
        self.assertEqual(section.member_section_ids, [])
        self.assertEqual(section.member_student_counts, {})
        self.assertEqual(section.group_subject_ids, [])

    def test_import_sections_excel_infers_teaching_groups_from_group_columns(self):
        _, manager = self._manager(SchoolScheduleInput())

        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as handle:
            input_path = handle.name
        self.addCleanup(lambda: os.path.exists(input_path) and os.unlink(input_path))

        pd.DataFrame(
            [
                {
                    "id": "A1",
                    "name": "A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ",
                    "grade": "1",
                    "count": 24,
                },
                {
                    "id": "A2",
                    "name": "A2 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ",
                    "grade": "1",
                    "count": 23,
                },
                {
                    "id": "GRP_A1_A2_FR_GYM_A1_A2_ΓΑΛΛΙΚΑ",
                    "name": "A1+A2 ΓΑΛΛΙΚΑ",
                    "grade": "1",
                    "count": 22,
                    "is_teaching_group": False,
                    "member_section_ids": "A1, A2",
                    "parallel_group_id": "LANG_A1_A2",
                    "group_subject_ids": "FR_GYM",
                },
            ]
        ).to_excel(input_path, index=False)

        result = import_excel_payload(
            {"kind": "sections", "input_path": input_path},
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        group = next(section for section in manager.data.sections if section.id.startswith("GRP_A1_A2_FR"))
        self.assertTrue(group.is_teaching_group)
        self.assertEqual(group.member_section_ids, ["A1", "A2"])
        self.assertEqual(group.group_subject_ids, ["FR_GYM"])

    def test_import_sections_excel_infers_generated_teaching_group_ids(self):
        _, manager = self._manager(SchoolScheduleInput())

        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as handle:
            input_path = handle.name
        self.addCleanup(lambda: os.path.exists(input_path) and os.unlink(input_path))

        pd.DataFrame(
            [
                {"id": "A1", "name": "A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", "grade": "1", "count": 24},
                {"id": "A2", "name": "A2 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", "grade": "1", "count": 23},
                {"id": "GRP_A1_A2_FR_GYM_A1_A2_ΓΑΛΛΙΚΑ", "name": "A1+A2 ΓΑΛΛΙΚΑ", "grade": "1", "count": 22},
                {"id": "GRP_A1_A2_DE_GYM_A1_A2_ΓΕΡΜΑΝΙΚΑ", "name": "A1+A2 ΓΕΡΜΑΝΙΚΑ", "grade": "1", "count": 25},
            ]
        ).to_excel(input_path, index=False)

        result = import_excel_payload(
            {"kind": "sections", "input_path": input_path},
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        groups = [section for section in manager.data.sections if section.id.startswith("GRP_A1_A2")]
        self.assertEqual(len(groups), 2)
        self.assertTrue(all(section.is_teaching_group for section in groups))
        self.assertTrue(all(section.member_section_ids == ["A1", "A2"] for section in groups))
        self.assertEqual({tuple(section.group_subject_ids) for section in groups}, {("FR_GYM",), ("DE_GYM",)})
        self.assertEqual({section.parallel_group_id for section in groups}, {"LANG_A1_A2"})

    def test_import_sections_excel_converts_legacy_language_sections(self):
        _, manager = self._manager(SchoolScheduleInput())

        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as handle:
            input_path = handle.name
        self.addCleanup(lambda: os.path.exists(input_path) and os.unlink(input_path))

        pd.DataFrame(
            [
                {"id": "A1", "name": "A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", "grade": "1", "count": 25},
                {"id": "A1_FR", "name": "A1 Γαλλικά", "grade": "1", "count": 12},
                {"id": "A1_DE", "name": "A1 Γερμανικά", "grade": "1", "count": 13},
            ]
        ).to_excel(input_path, index=False)

        result = import_excel_payload(
            {"kind": "sections", "input_path": input_path},
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        section_ids = {section.id for section in manager.data.sections}
        self.assertIn("A1", section_ids)
        self.assertNotIn("A1_FR", section_ids)
        self.assertNotIn("A1_DE", section_ids)
        teaching_groups = [section for section in manager.data.sections if section.is_teaching_group]
        self.assertEqual(len(teaching_groups), 2)
        self.assertEqual({tuple(section.group_subject_ids) for section in teaching_groups}, {("FR_GYM",), ("DE_GYM",)})

    def test_import_assignments_excel_treats_empty_array_id_as_missing(self):
        input_data = SchoolScheduleInput(
            sections=[Section(id="A1", name="A1", grade="1", count=20)],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
        )
        _, manager = self._manager(input_data)
        excel_df = pd.DataFrame(
            [
                {
                    "id": [],
                    "section": "A1",
                    "subject": "Μαθηματικά",
                    "teacher": "Math Teacher",
                    "hours": 2,
                },
            ]
        )

        with mock.patch("src.services.timetable_agent_control.pd.read_excel", return_value=excel_df):
            with warnings.catch_warnings():
                warnings.simplefilter("error", DeprecationWarning)
                result = import_excel_payload(
                    {"kind": "assignments", "input_path": "/tmp/fake-assignments.xlsx"},
                    state_manager=manager,
                )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual(len(manager.data.teaching_requirements), 1)
        requirement = manager.data.teaching_requirements[0]
        self.assertEqual(requirement.teacher_id, "T_MATH")
        self.assertEqual(requirement.subject_id, "MATH_GYM")
        self.assertEqual(requirement.section_id, "A1")
        self.assertEqual(requirement.hours_per_week, 2)

    def test_import_excel_accepts_export_style_headers_for_all_kinds(self):
        def write_excel(rows):
            with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as handle:
                input_path = handle.name
            self.addCleanup(lambda path=input_path: os.path.exists(path) and os.unlink(path))
            pd.DataFrame(rows).to_excel(input_path, index=False)
            return input_path

        with self.subTest("teachers"):
            _, manager = self._manager(SchoolScheduleInput())
            result = import_excel_payload(
                {
                    "kind": "teachers",
                    "input_path": write_excel([
                        {"ID": "T_MATH", "Ονοματεπώνυμο": "Math Teacher", "Κλάδος": "ΠΕ03"},
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(manager.data.teachers[0].id, "T_MATH")

        with self.subTest("subjects"):
            _, manager = self._manager(SchoolScheduleInput())
            result = import_excel_payload(
                {
                    "kind": "subjects",
                    "input_path": write_excel([
                        {"ID": "MATH_GYM", "Όνομα": "Μαθηματικά"},
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(manager.data.subjects[0].id, "MATH_GYM")

        with self.subTest("sections"):
            _, manager = self._manager(SchoolScheduleInput())
            result = import_excel_payload(
                {
                    "kind": "sections",
                    "input_path": write_excel([
                        {"ID": "A1", "Όνομα": "A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", "Τάξη": "1", "Μαθητές": 24},
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(manager.data.sections[0].id, "A1")

        with self.subTest("rooms"):
            _, manager = self._manager(SchoolScheduleInput())
            result = import_excel_payload(
                {
                    "kind": "rooms",
                    "input_path": write_excel([
                        {"ID": "ROOM_A1", "Όνομα": "Αίθουσα Α1", "Τύπος": "classroom", "Χρήση": "general", "Χωρητικότητα": 25, "Εργαστήριο": False},
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(manager.data.rooms[0].id, "ROOM_A1")

        base_input = SchoolScheduleInput(
            sections=[Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=24)],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            teachers=[
                Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03"),
                Teacher(id="T_CO", name="Co Teacher", specialty="ΠΕ03"),
            ],
            rooms=[Room(id="ROOM_A1", name="Αίθουσα Α1")],
        )
        with self.subTest("assignments"):
            _, manager = self._manager(base_input.model_copy(deep=True))
            result = import_excel_payload(
                {
                    "kind": "assignments",
                    "input_path": write_excel([
                        {
                            "ID": "REQ_MATH",
                            "Τμήμα": "A1",
                            "Μάθημα": "Μαθηματικά",
                            "Καθηγητής": "Math Teacher",
                            "Ώρες/Εβδομάδα": 4,
                            "Συνδιδασκαλία": "Co Teacher",
                            "Τύπος Ανάθεσης": "A/B",
                            "Αίθουσα": "ROOM_A1",
                        },
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            requirement = manager.data.teaching_requirements[0]
            self.assertEqual(requirement.id, "REQ_MATH")
            self.assertEqual(requirement.co_teacher_id, "T_CO")
            self.assertEqual(requirement.room_id, "ROOM_A1")

        with self.subTest("assignments_autoseed_missing_default_subjects"):
            input_data = SchoolScheduleInput(
                sections=[Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=24)],
                subjects=[Subject(id="FR_GYM", name="Γαλλικά"), Subject(id="DE_GYM", name="Γερμανικά")],
                teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
            )
            _, manager = self._manager(input_data)
            result = import_excel_payload(
                {
                    "kind": "assignments",
                    "input_path": write_excel([
                        {
                            "ID": "REQ_MATH",
                            "Καθηγητής": "Math Teacher",
                            "Μάθημα": "Μαθηματικά",
                            "Τμήμα": "A1",
                            "Ώρες/Εβδ": 4,
                        },
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(len(result.get("errors") or []), 0)
            self.assertIn("MATH_GYM", {subject.id for subject in manager.data.subjects})
            self.assertEqual(manager.data.teaching_requirements[0].subject_id, "MATH_GYM")

        with self.subTest("assignments_from_schedule_rows"):
            _, manager = self._manager(base_input.model_copy(deep=True))
            result = import_excel_payload(
                {
                    "kind": "assignments",
                    "input_path": write_excel([
                        {"Ημέρα": "Δευτέρα", "Ώρα": 1, "Τμήμα": "A1", "Μάθημα": "Μαθηματικά", "Καθηγητής": "Math Teacher"},
                        {"Ημέρα": "Τρίτη", "Ώρα": 2, "Τμήμα": "A1", "Μάθημα": "Μαθηματικά", "Καθηγητής": "Math Teacher"},
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(manager.data.teaching_requirements[0].hours_per_week, 2)

        scheduled_input = self._minimal_scheduled_input()
        with self.subTest("schedule"):
            _, manager = self._manager(scheduled_input.model_copy(deep=True))
            result = import_excel_payload(
                {
                    "kind": "schedule",
                    "input_path": write_excel([
                        {"ID": "REQ_MATH", "Ημέρα": "Δευτέρα", "Ώρα": 1, "Τμήμα": "A1", "Μάθημα": "Μαθηματικά", "Καθηγητής": "Math Teacher"},
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(len(manager.data.base_schedule.scheduled_assignments), 1)

        with self.subTest("constraints"):
            _, manager = self._manager(self._minimal_scheduled_input())
            result = import_excel_payload(
                {
                    "kind": "constraints",
                    "input_path": write_excel([
                        {"Scope": "teacher", "Target": "T_MATH", "Τύπος": "unavailable", "Ημέρα": "Τρίτη", "Περίοδος": 2, "Hard": True, "Βάρος": 10},
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(len(manager.data.constraints), 1)

        with self.subTest("duties"):
            _, manager = self._manager(SchoolScheduleInput())
            result = import_excel_payload(
                {
                    "kind": "duties",
                    "input_path": write_excel([
                        {"Πόστο": "Αυλή", "Απαιτούμενοι Καθηγητές": 2, "split_enabled": False, "split_after_period": 3},
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(manager.data.duty_posts[0].name, "Αυλή")

        with self.subTest("emergency"):
            _, manager = self._manager(self._minimal_scheduled_input())
            result = import_excel_payload(
                {
                    "kind": "emergency",
                    "input_path": write_excel([
                        {"Ημέρα Σχεδίου": "Δευτέρα", "Ημέρα": "Δευτέρα", "Ώρα": 1, "Τμήμα": "A1", "Μάθημα": "Μαθηματικά", "Καθηγητής": "Math Teacher"},
                    ]),
                },
                state_manager=manager,
            )
            self.assertEqual(result["status"], "ok")
            self.assertEqual(len(manager.data.emergency_plans), 1)

    def test_build_language_teaching_groups_replaces_conflicting_groups(self):
        base_data = SchoolScheduleInput(
            sections=[
                Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25),
                Section(id="A2", name="A2 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25),
                Section(
                    id="OLD_FR",
                    name="Old Γαλλικά",
                    grade="1",
                    count=10,
                    is_teaching_group=True,
                    member_section_ids=["A1"],
                    parallel_group_id="OLD_LANG",
                    group_subject_ids=["FR_GYM"],
                ),
            ],
        )
        _, manager = self._manager(base_data)

        result = build_teaching_groups_payload(
            {
                "preset": "language",
                "member_section_ids": ["A1", "A2"],
                "french_count": 26,
                "german_count": 24,
                "replace_conflicts": True,
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["removed_conflicts"], 1)
        group_rows = [section for section in manager.data.sections if section.is_teaching_group]
        self.assertEqual(len(group_rows), 2)
        self.assertEqual([group.group_subject_ids for group in group_rows], [["FR_GYM"], ["DE_GYM"]])
        self.assertTrue(all(group.member_section_ids == ["A1", "A2"] for group in group_rows))

    def test_stem_builder_uses_physical_group_counts_and_persists_rotation(self):
        data = SchoolScheduleInput(sections=[Section(id="A1", name="Α1", grade="1", count=25)])
        _, manager = self._manager(data)
        result = build_teaching_groups_payload({"preset": "stem", "member_section_ids": ["A1"],
            "group_a_count": 12, "group_b_count": 13, "separate_primary_hours": True,
            "replace_conflicts": False}, state_manager=manager)
        self.assertEqual(result["status"], "ok", result)
        groups = [section for section in manager.load_data().sections if section.is_teaching_group]
        self.assertEqual([group.count for group in groups], [12, 13])
        self.assertEqual([group.member_student_counts for group in groups], [{"A1": 12}, {"A1": 13}])
        self.assertEqual(groups[0].rotation.subject_hours, {"IT_GYM": 2, "TECH_GYM": 1, "HOME_ECON_GYM": 1})
        self.assertEqual(groups[0].rotation, groups[1].rotation)

    def test_convert_legacy_language_sections_remaps_assignments(self):
        input_data = SchoolScheduleInput(
            sections=[
                Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25),
                Section(id="A1_FR", name="A1 Γαλλικά", grade="1", count=12),
                Section(id="A1_DE", name="A1 Γερμανικά", grade="1", count=13),
            ],
            subjects=[
                Subject(id="FR_GYM", name="Γαλλικά"),
                Subject(id="DE_GYM", name="Γερμανικά"),
            ],
            teachers=[
                Teacher(id="T_FR", name="French Teacher", specialty="ΠΕ05"),
                Teacher(id="T_DE", name="German Teacher", specialty="ΠΕ07"),
            ],
            teaching_requirements=[
                TeachingRequirement(id="REQ_FR", teacher_id="T_FR", subject_id="FR_GYM", section_id="A1_FR", hours_per_week=2),
                TeachingRequirement(id="REQ_DE", teacher_id="T_DE", subject_id="DE_GYM", section_id="A1_DE", hours_per_week=2),
            ],
        )
        _, manager = self._manager(input_data)

        result = convert_legacy_language_sections_payload({}, state_manager=manager)

        self.assertEqual(result["status"], "ok")
        self.assertNotIn("A1_FR", {section.id for section in manager.data.sections})
        self.assertNotIn("A1_DE", {section.id for section in manager.data.sections})
        self.assertTrue(any(section.is_teaching_group for section in manager.data.sections))
        remapped_sections = {requirement.section_id for requirement in manager.data.teaching_requirements}
        self.assertTrue(remapped_sections)
        self.assertFalse({"A1_FR", "A1_DE"} & remapped_sections)

    def test_create_language_assignments_from_base_section_routes_to_distinct_groups(self):
        input_data = SchoolScheduleInput(
            sections=[
                Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25),
                Section(
                    id="GRP_A1_FR",
                    name="A1 Γαλλικά",
                    grade="1",
                    count=12,
                    is_teaching_group=True,
                    member_section_ids=["A1"],
                    parallel_group_id="LANG_A1",
                    group_subject_ids=["FR_GYM"],
                ),
                Section(
                    id="GRP_A1_DE",
                    name="A1 Γερμανικά",
                    grade="1",
                    count=13,
                    is_teaching_group=True,
                    member_section_ids=["A1"],
                    parallel_group_id="LANG_A1",
                    group_subject_ids=["DE_GYM"],
                ),
            ],
            subjects=[Subject(id="FR_GYM", name="Γαλλικά"), Subject(id="DE_GYM", name="Γερμανικά")],
            teachers=[
                Teacher(id="T_FR", name="French Teacher", specialty="ΠΕ05"),
                Teacher(id="T_DE", name="German Teacher", specialty="ΠΕ07"),
            ],
        )
        _, manager = self._manager(input_data)

        result = apply_intent_payload(
            {
                "assistant_text": "test language assignments",
                "needs_clarification": False,
                "actions": [
                    {
                        "action_type": "create_assignment",
                        "assignment": {
                            "teacher_id": "T_DE",
                            "subject_id": "DE_GYM",
                            "section_id": "A1",
                            "hours_per_week": 2,
                            "assignment_type": "A",
                        },
                    },
                    {
                        "action_type": "create_assignment",
                        "assignment": {
                            "teacher_id": "T_FR",
                            "subject_id": "FR_GYM",
                            "section_id": "A1",
                            "hours_per_week": 2,
                            "assignment_type": "A",
                        },
                    },
                ],
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["errors"], [])
        by_subject = {requirement.subject_id: requirement for requirement in manager.data.teaching_requirements}
        self.assertEqual(by_subject["DE_GYM"].section_id, "GRP_A1_DE")
        self.assertEqual(by_subject["FR_GYM"].section_id, "GRP_A1_FR")
        self.assertEqual(len(manager.data.teaching_requirements), 2)

        duplicate = apply_intent_payload(
            {
                "assistant_text": "test duplicate language assignment",
                "needs_clarification": False,
                "actions": [
                    {
                        "action_type": "create_assignment",
                        "assignment": {
                            "teacher_id": "T_FR",
                            "subject_id": "FR_GYM",
                            "section_id": "A1",
                            "hours_per_week": 2,
                            "assignment_type": "A",
                        },
                    },
                ],
            },
            state_manager=manager,
        )

        self.assertEqual(duplicate["status"], "ok")
        self.assertEqual(len(manager.data.teaching_requirements), 2)
        self.assertTrue(any("δεν δημιουργήθηκε διπλή γραμμή" in item for item in duplicate["warnings"]))

    def test_curriculum_coverage_counts_related_language_group_rows_for_base_section(self):
        input_data = SchoolScheduleInput(
            sections=[
                Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25),
                Section(
                    id="GRP_A1_FR",
                    name="A1 Γαλλικά",
                    grade="1",
                    count=12,
                    is_teaching_group=True,
                    member_section_ids=["A1"],
                    parallel_group_id="LANG_A1",
                    group_subject_ids=["FR_GYM"],
                ),
                Section(
                    id="GRP_A1_DE",
                    name="A1 Γερμανικά",
                    grade="1",
                    count=13,
                    is_teaching_group=True,
                    member_section_ids=["A1"],
                    parallel_group_id="LANG_A1",
                    group_subject_ids=["DE_GYM"],
                ),
            ],
            subjects=[Subject(id="FR_GYM", name="Γαλλικά"), Subject(id="DE_GYM", name="Γερμανικά")],
            teachers=[
                Teacher(id="T_FR", name="French Teacher", specialty="ΠΕ05"),
                Teacher(id="T_DE", name="German Teacher", specialty="ΠΕ07"),
            ],
            teaching_requirements=[
                TeachingRequirement(id="REQ_FR", teacher_id="T_FR", subject_id="FR_GYM", section_id="GRP_A1_FR", hours_per_week=2),
                TeachingRequirement(id="REQ_DE", teacher_id="T_DE", subject_id="DE_GYM", section_id="GRP_A1_DE", hours_per_week=2),
            ],
        )
        _, manager = self._manager(input_data)

        result = curriculum_coverage_payload({"section_id": "A1"}, state_manager=manager)

        self.assertEqual(result["status"], "ok")
        rows = {row["subject_id"]: row for row in result["rows"]}
        self.assertEqual(rows["FR_GYM"]["assigned_hours"], 2)
        self.assertEqual(rows["DE_GYM"]["assigned_hours"], 2)
        self.assertEqual(result["summary"]["assigned_hours"], 2)

    def test_curriculum_coverage_returns_target_and_remaining_hours(self):
        input_data = SchoolScheduleInput(
            sections=[Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25)],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
            teaching_requirements=[
                TeachingRequirement(id="REQ_MATH", teacher_id="T_MATH", subject_id="MATH_GYM", section_id="A1", hours_per_week=2),
            ],
        )
        _, manager = self._manager(input_data)

        result = curriculum_coverage_payload({"section_id": "A1"}, state_manager=manager)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["summary"]["section_id"], "A1")
        self.assertGreater(result["summary"]["total_target_hours"], 0)
        math_row = next(row for row in result["rows"] if row["subject_id"] == "MATH_GYM")
        self.assertEqual(math_row["assigned_hours"], 2)
        self.assertGreaterEqual(math_row["target_hours"], 2)
        self.assertIn("T_MATH", math_row["eligible_teacher_ids"])
        self.assertIn("T_MATH", math_row["eligible_teacher_ids_by_type"]["A"])
        self.assertEqual(math_row["blocking_group_ids"], [])

    def test_subject_curriculum_returns_grade_hours_and_second_language(self):
        _, manager = self._manager(SchoolScheduleInput())

        result = subject_curriculum_payload({"grade": "A"}, state_manager=manager)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["grade"], "A")
        self.assertGreater(result["total_hours"], 0)
        self.assertGreater(result["second_language_hours"], 0)
        self.assertTrue(any(row["subject_id"] == "2LANG_GYM" for row in result["rows"]))
        self.assertTrue(result["second_language_rows"])

    def test_accept_schedule_candidate_replaces_base_schedule(self):
        input_data = SchoolScheduleInput(
            sections=[Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25)],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
            teaching_requirements=[
                TeachingRequirement(id="REQ_MATH", teacher_id="T_MATH", subject_id="MATH_GYM", section_id="A1", hours_per_week=1),
            ],
        )
        _, manager = self._manager(input_data)
        candidate = WeeklySchedule(
            scheduled_assignments=[
                ScheduledAssignment(
                    requirement_id="REQ_MATH",
                    entries=[
                        ScheduleEntry(
                            assignment_id="REQ_MATH",
                            teacher_id="T_MATH",
                            subject_id="MATH_GYM",
                            section_id="A1",
                            slot=TimeSlot(day=Day.MONDAY, period=1),
                        )
                    ],
                )
            ]
        )

        result = accept_schedule_candidate_payload(
            {"base_schedule": candidate.model_dump(mode="json")},
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual(result["schedule_entry_count"], 1)
        self.assertEqual(len(manager.data.base_schedule.scheduled_assignments), 1)

    def test_accept_emergency_candidate_appends_plan(self):
        input_data = SchoolScheduleInput(
            sections=[Section(id="A1", name="A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25)],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
            teaching_requirements=[
                TeachingRequirement(id="REQ_MATH", teacher_id="T_MATH", subject_id="MATH_GYM", section_id="A1", hours_per_week=1),
            ],
        )
        _, manager = self._manager(input_data)
        repaired_schedule = WeeklySchedule(
            scheduled_assignments=[
                ScheduledAssignment(
                    requirement_id="REQ_MATH",
                    entries=[
                        ScheduleEntry(
                            assignment_id="REQ_MATH",
                            teacher_id="T_MATH",
                            subject_id="MATH_GYM",
                            section_id="A1",
                            slot=TimeSlot(day=Day.MONDAY, period=1),
                        )
                    ],
                )
            ]
        )
        from src.services.emergency_occurrences import source_digest
        manager.data.base_schedule = repaired_schedule
        manager.data.sync_legacy_from_core()
        plan = EmergencyPlan(
            id="EMG_TEST",
            day=Day.MONDAY,
            absent_teacher_ids=[],
            unavailable_room_ids=[],
            modified_sections=["A1"],
            diagnostics=[],
            repaired_schedule=repaired_schedule,
            format_version=2, source_digest=source_digest(manager.data), solver_status="OPTIMAL",
        )

        result = accept_emergency_schedule_candidate_payload(
            {"emergency_plan": plan.model_dump(mode="json")},
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual(len(manager.data.emergency_plans), 1)
        self.assertEqual(manager.data.emergency_plans[0].id, "EMG_TEST")

    def test_assistant_local_requires_codex_connection(self):
        input_data = SchoolScheduleInput(
            assistant_settings=AssistantSettings(
                provider="local_llama",
                local_model_path="/missing/model.gguf",
            )
        )
        _, manager = self._manager(input_data)

        result = assistant_local_payload(
            {"prompt": "γράψε ένα σύνθετο πλάνο που χρειάζεται γλωσσικό μοντέλο"},
            state_manager=manager,
        )

        self.assertEqual(result["status"], "needs_attention")
        self.assertFalse(result["handled"])
        self.assertIn("OpenAI/Codex", result["message"])

    def test_assistant_local_preview_waits_for_confirmation_before_saving(self):
        _, manager = self._manager(SchoolScheduleInput())

        result = assistant_local_payload(
            {
                "prompt": "πρόσθεσε εκπαιδευτικό Γιώργος Παπαδόπουλος με 20 ώρες",
                "preview_actions": True,
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "needs_confirmation")
        self.assertTrue(result["handled"])
        self.assertTrue(result["needs_confirmation"])
        self.assertFalse(result["saved"])
        self.assertEqual(len(manager.data.teachers), 0)
        self.assertIn("pending_intent", result)
        self.assertIn("Δεν έχει εφαρμοστεί", result["message"])

        confirmed = assistant_local_payload(
            {"confirm_intent": result["pending_intent"]},
            state_manager=manager,
        )

        self.assertEqual(confirmed["status"], "ok")
        self.assertTrue(confirmed["handled"])
        self.assertTrue(confirmed["saved"])
        self.assertEqual(len(manager.data.teachers), 1)
        self.assertEqual(manager.data.teachers[0].name, "Γιώργος Παπαδόπουλος")

    def test_parse_constraints_rules_does_not_apply_unresolved_request(self):
        input_data = SchoolScheduleInput(
            assistant_settings=AssistantSettings(
                provider="local_llama",
                local_model_path="/missing/model.gguf",
            )
        )
        _, manager = self._manager(input_data)

        result = parse_constraints_rules_payload(
            {"prompt": "αξιολόγησε όλους τους περιορισμούς για ένα πιο ξεκούραστο πρόγραμμα"},
            state_manager=manager,
        )

        self.assertEqual(result["status"], "needs_attention")
        self.assertTrue(result["handled"])
        self.assertFalse(result["saved"])
        self.assertTrue(result["message"])




    def test_constraint_compliance_reports_missing_schedule(self):
        _, manager = self._manager(SchoolScheduleInput())

        result = constraint_compliance_report(state_manager=manager)

        self.assertEqual(result["status"], "needs_attention")
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["teacher_summary"], {})

    def test_preference_memory_status_returns_scheduling_philosophy(self):
        _, manager = self._manager(SchoolScheduleInput(school_name="Demo School"))
        manager.preference_memory.school_name = "Demo School"
        manager.preference_memory.weekly_schedule_profile.review_count = 2
        manager.preference_memory.weekly_schedule_profile.objective_weights = {"teacher_gap_penalty": 1.25}
        manager.preference_memory.weekly_schedule_profile.preferred_metrics = {"gap_score": 0.8}
        manager.preference_memory.reviews.append(
            ScheduleReview(
                id="REV_TEST",
                schedule_kind="base",
                rating=5,
                comment="καλό πρόγραμμα",
                extracted_preferences=["teacher_gap_penalty"],
                preference_explanation="learned preference",
            )
        )

        result = preference_memory_status(state_manager=manager)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["school_name"], "Demo School")
        self.assertEqual(result["weekly_profile"]["review_count"], 2)
        self.assertEqual(result["weekly_profile"]["objective_weights"]["teacher_gap_penalty"], 1.25)
        self.assertEqual(result["weekly_profile"]["preferred_metrics"]["gap_score"], 0.8)
        self.assertEqual(result["latest_reviews"][0]["id"], "REV_TEST")

    def test_schedule_preference_fit_returns_saved_weekly_explanation(self):
        _, manager = self._manager(self._minimal_scheduled_input())
        manager.preference_memory.weekly_schedule_profile.review_count = 1
        manager.preference_memory.weekly_schedule_profile.objective_weights = {"teacher_gap_penalty": 1.5}
        manager.preference_memory.weekly_schedule_profile.preferred_metrics = {"gap_score": 0.75}

        result = schedule_preference_fit_payload({"schedule_kind": "base"}, state_manager=manager)

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["schedule_kind"], "base")
        self.assertTrue(result["preference_fit"])
        self.assertTrue(any("Τρέχον πρόγραμμα" in line for line in result["preference_fit"]))

    def test_schedule_preference_fit_returns_saved_emergency_explanation(self):
        repaired_schedule = self._single_slot_schedule(day=Day.TUESDAY)
        plan = EmergencyPlan(
            id="EMG_TEST",
            day=Day.MONDAY,
            absent_teacher_ids=[],
            unavailable_room_ids=[],
            modified_sections=["A1"],
            diagnostics=[],
            repaired_schedule=repaired_schedule,
        )
        _, manager = self._manager(self._minimal_scheduled_input(emergency_plans=[plan]))
        manager.preference_memory.replanning_profile.review_count = 1
        manager.preference_memory.replanning_profile.objective_weights = {"fairness_penalty": 1.4}
        manager.preference_memory.replanning_profile.preferred_metrics = {"fairness_score": 0.9}

        result = schedule_preference_fit_payload(
            {"schedule_kind": "emergency", "emergency_plan_id": "EMG_TEST"},
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["schedule_kind"], "emergency")
        self.assertEqual(result["emergency_plan_id"], "EMG_TEST")
        self.assertTrue(result["preference_fit"])
        self.assertTrue(any("Τρέχον πρόγραμμα" in line for line in result["preference_fit"]))

    def test_schedule_preference_fit_reports_missing_saved_schedule(self):
        _, manager = self._manager(SchoolScheduleInput())

        result = schedule_preference_fit_payload({"schedule_kind": "base"}, state_manager=manager)

        self.assertEqual(result["status"], "needs_attention")
        self.assertEqual(result["preference_fit"], [])

    def test_bulk_save_teachers_replaces_teacher_editor_rows(self):
        input_data = SchoolScheduleInput(
            teachers=[Teacher(id="OLD", name="Old Teacher", specialty="ΠΕ01", max_weekly_hours=23)],
        )
        _, manager = self._manager(input_data)

        result = bulk_save_teachers_payload(
            {
                "teachers": [
                    {"name": "Νέος Καθηγητής", "specialty": "ΠΕ03", "max_weekly_hours": 21},
                    {"id": "", "name": "", "specialty": ""},
                ]
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual(len(manager.data.teachers), 1)
        self.assertNotEqual(manager.data.teachers[0].id, "OLD")
        self.assertEqual(manager.data.teachers[0].name, "Νέος Καθηγητής")
        self.assertEqual(manager.data.teachers[0].max_weekly_hours, 21)

    def test_bulk_save_subjects_replaces_subject_editor_rows(self):
        input_data = SchoolScheduleInput(
            subjects=[Subject(id="OLD_SUBJ", name="Old Subject")],
        )
        _, manager = self._manager(input_data)

        result = bulk_save_subjects_payload(
            {
                "subjects": [
                    {"name": "Ρομποτική", "is_lab": True},
                    {"id": "", "name": "", "is_lab": False},
                ]
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual(len(manager.data.subjects), 1)
        self.assertNotEqual(manager.data.subjects[0].id, "OLD_SUBJ")
        self.assertEqual(manager.data.subjects[0].name, "Ρομποτική")
        self.assertTrue(manager.data.subjects[0].is_lab)

    def test_bulk_save_assignments_replaces_assignment_editor_rows(self):
        input_data = SchoolScheduleInput(
            sections=[Section(id="A1", name="A1", grade="1", count=20)],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            teachers=[
                Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03"),
                Teacher(id="T_CO", name="Co Teacher", specialty="ΠΕ03"),
            ],
            teaching_requirements=[
                TeachingRequirement(id="OLD_REQ", teacher_id="T_MATH", subject_id="MATH_GYM", section_id="A1", hours_per_week=1),
            ],
        )
        _, manager = self._manager(input_data)

        result = bulk_save_assignments_payload(
            {
                "assignments": [
                    {
                        "teacher_id": "T_MATH",
                        "subject_id": "MATH_GYM",
                        "section_id": "A1",
                        "hours_per_week": 3,
                        "assignment_type": "A/B",
                        "is_co_teaching": True,
                        "co_teacher_id": "T_CO",
                    }
                ]
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual(len(manager.data.teaching_requirements), 1)
        self.assertNotEqual(manager.data.teaching_requirements[0].id, "OLD_REQ")
        self.assertEqual(manager.data.teaching_requirements[0].hours_per_week, 3)
        self.assertEqual(manager.data.teaching_requirements[0].co_teacher_id, "T_CO")

    def test_set_availability_grid_creates_grouped_constraints(self):
        input_data = SchoolScheduleInput(
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
        )
        _, manager = self._manager(input_data)

        result = set_availability_grid_payload(
            {
                "scope": "teacher",
                "target_id": "T_MATH",
                "grid": {
                    "Monday": {"1": "blocked", "2": "conditional"},
                    "Tuesday": {"3": "blocked"},
                },
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual(result["created_constraints"], 3)
        self.assertEqual(len(manager.data.constraints), 3)

    def test_bulk_save_rooms_replaces_room_draft(self):
        input_data = SchoolScheduleInput(
            sections=[Section(id="A1", name="A1", grade="1", count=20)],
            subjects=[Subject(id="IT_GYM", name="Πληροφορική", is_lab=True)],
            rooms=[Room(id="OLD", name="Old Room")],
        )
        _, manager = self._manager(input_data)

        result = bulk_save_rooms_payload(
            {
                "rooms": [
                    {
                        "name": "Εργαστήριο Πληροφορικής",
                        "room_type": "lab",
                        "usage_mode": "mixed",
                        "assigned_section_id": "A1",
                        "supported_subject_ids": ["IT_GYM"],
                        "capacity": 24,
                        "is_lab": True,
                        "unavailable_slots": "Monday:1, Tuesday:2",
                    }
                ]
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual(len(manager.data.rooms), 1)
        self.assertNotEqual(manager.data.rooms[0].id, "OLD")
        self.assertEqual(manager.data.rooms[0].assigned_section_id, "A1")
        self.assertEqual(manager.data.rooms[0].supported_subject_ids, ["IT_GYM"])
        self.assertEqual(len(manager.data.rooms[0].unavailable_slots), 2)

    def test_bulk_save_rooms_normalizes_empty_subject_room_modes_like_settings_page(self):
        input_data = SchoolScheduleInput(
            sections=[Section(id="A1", name="A1", grade="1", count=20)],
            subjects=[Subject(id="IT_GYM", name="Πληροφορική", is_lab=True)],
        )
        _, manager = self._manager(input_data)

        result = bulk_save_rooms_payload(
            {
                "rooms": [
                    {
                        "name": "Όλα τα μαθήματα",
                        "usage_mode": "subject_specific",
                        "supported_subject_ids": ["__ALL_SUBJECTS__"],
                    },
                    {
                        "name": "Έδρα Α1",
                        "usage_mode": "mixed",
                        "assigned_section_id": "A1",
                        "supported_subject_ids": [],
                    },
                ]
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(manager.data.rooms), 2)
        first_mode = manager.data.rooms[0].usage_mode.value if hasattr(manager.data.rooms[0].usage_mode, "value") else str(manager.data.rooms[0].usage_mode)
        second_mode = manager.data.rooms[1].usage_mode.value if hasattr(manager.data.rooms[1].usage_mode, "value") else str(manager.data.rooms[1].usage_mode)
        self.assertEqual(first_mode, "general")
        self.assertIsNone(manager.data.rooms[0].assigned_section_id)
        self.assertEqual(manager.data.rooms[0].supported_subject_ids, [])
        self.assertEqual(second_mode, "section_home")
        self.assertEqual(manager.data.rooms[1].assigned_section_id, "A1")
        self.assertEqual(manager.data.rooms[1].supported_subject_ids, [])

    def test_bulk_save_constraints_replaces_constraint_draft(self):
        input_data = SchoolScheduleInput(
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
        )
        _, manager = self._manager(input_data)
        set_availability_grid_payload(
            {
                "scope": "teacher",
                "target_id": "T_MATH",
                "grid": {"Monday": {"1": "blocked"}},
            },
            state_manager=manager,
        )

        result = bulk_save_constraints_payload(
            {
                "constraints": [
                    {
                        "scope": "teacher",
                        "teacher_id": "T_MATH",
                        "constraint_type": "unavailable",
                        "day": "Tuesday",
                        "periods": "2,3",
                        "is_hard": False,
                        "weight": 25,
                    }
                ]
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["saved"])
        self.assertEqual(len(manager.data.constraints), 1)
        self.assertEqual(manager.data.constraints[0].teacher_id, "T_MATH")
        self.assertEqual(manager.data.constraints[0].day, Day.TUESDAY)
        self.assertEqual(manager.data.constraints[0].periods, [2, 3])
        self.assertFalse(manager.data.constraints[0].is_hard)

    def test_bulk_save_constraints_preserves_teacher_solver_targets(self):
        input_data = SchoolScheduleInput(
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            sections=[Section(id="A1", name="A1", grade="1", count=24)],
        )
        _, manager = self._manager(input_data)

        result = bulk_save_constraints_payload(
            {
                "constraints": [
                    {
                        "scope": "teacher",
                        "teacher_id": "T_MATH",
                        "subject_id": "MATH_GYM",
                        "constraint_type": "teacher_consecutive_subject",
                        "is_hard": False,
                        "weight": 30,
                    },
                    {
                        "scope": "teacher",
                        "teacher_id": "T_MATH",
                        "section_id": "A1",
                        "constraint_type": "teacher_section_day",
                        "day": "Wednesday",
                    },
                    {
                        "scope": "teacher",
                        "teacher_id": "T_MATH",
                        "constraint_type": "teacher_desired_gaps",
                        "desired_gaps": 2,
                    },
                    {
                        "scope": "teacher",
                        "teacher_id": "T_MATH",
                        "constraint_type": "teacher_max_period",
                        "max_period": 5,
                    },
                ]
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(manager.data.constraints), 4)
        self.assertEqual(manager.data.constraints[0].subject_id, "MATH_GYM")
        self.assertEqual(manager.data.constraints[1].section_id, "A1")
        self.assertEqual(manager.data.constraints[1].day, Day.WEDNESDAY)
        self.assertEqual(manager.data.constraints[2].desired_gaps, 2)
        self.assertEqual(manager.data.constraints[3].max_period, 5)

    def test_clear_availability_grid_removes_target_constraints(self):
        input_data = SchoolScheduleInput(
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
        )
        _, manager = self._manager(input_data)
        set_availability_grid_payload(
            {
                "scope": "teacher",
                "target_id": "T_MATH",
                "grid": {"Monday": {"1": "blocked"}},
            },
            state_manager=manager,
        )

        result = set_availability_grid_payload(
            {"scope": "teacher", "target_id": "T_MATH", "clear": True},
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(manager.data.constraints), 0)

    def test_refine_schedule_candidate_rejects_stale_origin_before_agent(self):
        input_data = SchoolScheduleInput(
            assistant_settings=AssistantSettings(
                provider="local_llama",
                local_model_path="/missing/model.gguf",
            ),
            sections=[Section(id="A1", name="A1", grade="1", count=20)],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
            teaching_requirements=[
                TeachingRequirement(id="REQ_MATH", teacher_id="T_MATH", subject_id="MATH_GYM", section_id="A1", hours_per_week=1),
            ],
        )
        _, manager = self._manager(input_data)
        candidate = WeeklySchedule(
            scheduled_assignments=[
                ScheduledAssignment(
                    requirement_id="REQ_MATH",
                    entries=[
                        ScheduleEntry(
                            assignment_id="REQ_MATH",
                            teacher_id="T_MATH",
                            subject_id="MATH_GYM",
                            section_id="A1",
                            slot=TimeSlot(day=Day.MONDAY, period=1),
                        )
                    ],
                )
            ]
        )

        result = refine_schedule_candidate_payload(
            {
                "base_schedule": candidate.model_dump(mode="json"),
                "feedback": "θέλω λιγότερα κενά",
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "needs_attention")
        self.assertFalse(result["saved"])
        self.assertTrue(result["baseline_preserved"])
        self.assertTrue(result["errors"])

    def test_refine_emergency_candidate_uses_checked_local_solver(self):
        input_data = SchoolScheduleInput(
            assistant_settings=AssistantSettings(
                provider="local_llama",
                local_model_path="/missing/model.gguf",
            ),
            sections=[Section(id="A1", name="A1", grade="1", count=20)],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            teachers=[Teacher(id="T_MATH", name="Math Teacher", specialty="ΠΕ03")],
            teaching_requirements=[
                TeachingRequirement(id="REQ_MATH", teacher_id="T_MATH", subject_id="MATH_GYM", section_id="A1", hours_per_week=1),
            ],
        )
        _, manager = self._manager(input_data)
        repaired_schedule = WeeklySchedule(
            scheduled_assignments=[
                ScheduledAssignment(
                    requirement_id="REQ_MATH",
                    entries=[
                        ScheduleEntry(
                            assignment_id="REQ_MATH",
                            teacher_id="T_MATH",
                            subject_id="MATH_GYM",
                            section_id="A1",
                            slot=TimeSlot(day=Day.MONDAY, period=1),
                        )
                    ],
                )
            ]
        )
        from src.services.emergency_occurrences import source_digest
        manager.data.base_schedule = repaired_schedule
        manager.data.sync_legacy_from_core()
        plan = EmergencyPlan(
            id="EMG_TEST",
            day=Day.MONDAY,
            absent_teacher_ids=[],
            unavailable_room_ids=[],
            modified_sections=["A1"],
            diagnostics=[],
            repaired_schedule=repaired_schedule,
            format_version=2, source_digest=source_digest(manager.data), solver_status="OPTIMAL",
        )

        result = refine_emergency_schedule_candidate_payload(
            {
                "emergency_plan": plan.model_dump(mode="json"),
                "feedback": "κράτα περισσότερες σταθερές ώρες",
            },
            state_manager=manager,
        )

        self.assertEqual(result["status"], "ok", result)
        self.assertFalse(result["saved"])
        self.assertIn("emergency_plan", result)


if __name__ == "__main__":
    unittest.main()
