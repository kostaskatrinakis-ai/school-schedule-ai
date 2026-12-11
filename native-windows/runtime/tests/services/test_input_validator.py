import unittest

from src.data_models import (
    Assignment,
    ConstraintType,
    Day,
    Room,
    RoomType,
    RoomUsageMode,
    SchoolScheduleInput,
    Section,
    Subject,
    Teacher,
    TeacherConstraint,
    ValidationSeverity,
)
from src.services.input_validator import build_validation_summary, validate_school_input


class TestInputValidator(unittest.TestCase):
    def test_missing_school_name_and_section_counts_are_reported(self):
        data = SchoolScheduleInput(
            school_name="",
            teachers=[Teacher(id="T1", name="Teacher")],
            subjects=[Subject(id="SUB1", name="Math")],
            sections=[
                Section(id="A1", name="A1", grade="1", count=25),
                Section(id="A1_DE", name="A1 Γερμανικά", grade="1", count=0),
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

        issues = validate_school_input(data)

        self.assertTrue(any(issue.code == "missing_school_name" for issue in issues))
        self.assertTrue(any(issue.code == "sections_missing_student_count" for issue in issues))
        self.assertTrue(any(issue.code == "split_sections_missing_student_count" for issue in issues))
        summary = build_validation_summary(data, include_success_message=True)
        self.assertIn("Λείπει το όνομα του σχολείου", summary)
        self.assertIn("αριθμός μαθητών", summary)

    def test_missing_teacher_specialty_is_info(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher", specialty="")],
            subjects=[Subject(id="SUB1", name="Math")],
            sections=[Section(id="A1", name="A1", grade="1", count=25)],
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

        issues = validate_school_input(data)
        specialty_issue = next(issue for issue in issues if issue.code == "teachers_missing_specialty")
        self.assertEqual(specialty_issue.severity, ValidationSeverity.INFO)

    def test_unknown_room_reference_is_reported(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher")],
            subjects=[Subject(id="SUB1", name="Math")],
            sections=[Section(id="A1", name="A1", grade="1")],
            rooms=[Room(id="R1", name="Room 1", room_type=RoomType.CLASSROOM)],
            assignments=[],
            constraints=[],
        )
        data.assignments = []
        data.teaching_requirements = []
        data.assignments.append(
            Assignment(
                id="ASN1",
                teacher_id="T1",
                subject_id="SUB1",
                section_id="A1",
                hours_per_week=2,
                room_id="UNKNOWN_ROOM",
            )
        )

        issues = validate_school_input(data)
        self.assertTrue(any(issue.code == "unknown_room" for issue in issues))
        self.assertTrue(any(issue.severity == ValidationSeverity.ERROR for issue in issues))

    def test_unsupported_constraint_type_is_reported_as_error(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher")],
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
                {
                    "id": "CTR_UNSUPPORTED",
                    "scope": "teacher",
                    "teacher_id": "T1",
                    "constraint_type": ConstraintType.TEACHER_FAIR_DISTRIBUTION.value,
                    "day": Day.MONDAY.value,
                    "period": 1,
                    "is_hard": True,
                    "weight": 10,
                }
            ],
        )

        issues = validate_school_input(data)
        self.assertTrue(any(issue.code == "unsupported_constraint_type" for issue in issues))
        self.assertTrue(any(issue.severity == ValidationSeverity.ERROR for issue in issues))

    def test_required_room_section_mismatch_is_reported(self):
        data = SchoolScheduleInput(
            teachers=[Teacher(id="T1", name="Teacher")],
            subjects=[Subject(id="SUB1", name="Math")],
            sections=[
                Section(id="A1", name="A1", grade="1"),
                Section(id="B1", name="B1", grade="2"),
            ],
            rooms=[
                Room(
                    id="ROOM_B1",
                    name="B1 Room",
                    room_type=RoomType.CLASSROOM,
                    usage_mode=RoomUsageMode.SECTION_HOME,
                    assigned_section_id="B1",
                )
            ],
            assignments=[
                Assignment(
                    id="ASN1",
                    teacher_id="T1",
                    subject_id="SUB1",
                    section_id="A1",
                    hours_per_week=2,
                    room_id="ROOM_B1",
                )
            ],
            constraints=[],
        )

        issues = validate_school_input(data)
        self.assertTrue(any(issue.code == "required_room_section_mismatch" for issue in issues))

    def test_parallel_teaching_group_hour_mismatch_is_reported(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_FR", name="French"),
                Teacher(id="T_DE", name="German"),
            ],
            subjects=[Subject(id="2LANG_GYM", name="2nd Language")],
            sections=[
                Section(id="A1", name="A1", grade="1", count=24),
                Section(id="A2", name="A2", grade="1", count=24),
                Section(
                    id="GRP_A1_A2_FR",
                    name="A1+A2 Γαλλικά",
                    grade="1",
                    count=12,
                    is_teaching_group=True,
                    member_section_ids=["A1", "A2"],
                    parallel_group_id="LANG_A1A2",
                    group_subject_ids=["2LANG_GYM"],
                ),
                Section(
                    id="GRP_A1_A2_DE",
                    name="A1+A2 Γερμανικά",
                    grade="1",
                    count=12,
                    is_teaching_group=True,
                    member_section_ids=["A1", "A2"],
                    parallel_group_id="LANG_A1A2",
                    group_subject_ids=["2LANG_GYM"],
                ),
            ],
            assignments=[
                Assignment(
                    id="ASN_FR",
                    teacher_id="T_FR",
                    subject_id="2LANG_GYM",
                    section_id="GRP_A1_A2_FR",
                    hours_per_week=2,
                ),
                Assignment(
                    id="ASN_DE",
                    teacher_id="T_DE",
                    subject_id="2LANG_GYM",
                    section_id="GRP_A1_A2_DE",
                    hours_per_week=1,
                ),
            ],
            constraints=[],
        )

        issues = validate_school_input(data)
        self.assertTrue(any(issue.code == "parallel_group_hour_mismatch" for issue in issues))
        self.assertTrue(any(issue.severity == ValidationSeverity.WARNING for issue in issues if issue.code == "parallel_group_hour_mismatch"))

    def test_parallel_teaching_group_member_grade_mismatch_is_reported(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_FR", name="French"),
                Teacher(id="T_DE", name="German"),
            ],
            subjects=[Subject(id="2LANG_GYM", name="2nd Language")],
            sections=[
                Section(id="A1", name="A1", grade="1", count=24),
                Section(id="B1", name="B1", grade="2", count=24),
                Section(
                    id="GRP_A1_B1_FR",
                    name="A1+B1 Γαλλικά",
                    grade="1",
                    count=24,
                    is_teaching_group=True,
                    member_section_ids=["A1", "B1"],
                    parallel_group_id="LANG_A1_B1",
                    group_subject_ids=["2LANG_GYM"],
                ),
                Section(
                    id="GRP_A1_B1_DE",
                    name="A1+B1 Γερμανικά",
                    grade="1",
                    count=24,
                    is_teaching_group=True,
                    member_section_ids=["A1", "B1"],
                    parallel_group_id="LANG_A1_B1",
                    group_subject_ids=["2LANG_GYM"],
                ),
            ],
            assignments=[
                Assignment(
                    id="ASN_FR",
                    teacher_id="T_FR",
                    subject_id="2LANG_GYM",
                    section_id="GRP_A1_B1_FR",
                    hours_per_week=2,
                ),
                Assignment(
                    id="ASN_DE",
                    teacher_id="T_DE",
                    subject_id="2LANG_GYM",
                    section_id="GRP_A1_B1_DE",
                    hours_per_week=2,
                ),
            ],
            constraints=[],
        )

        issues = validate_school_input(data)
        self.assertTrue(any(issue.code == "teaching_group_mixed_member_grades" for issue in issues))
        self.assertTrue(any(issue.code == "parallel_group_member_grade_mismatch" for issue in issues))

    def test_parallel_teaching_group_student_count_mismatch_is_reported(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_FR", name="French"),
                Teacher(id="T_DE", name="German"),
            ],
            subjects=[Subject(id="2LANG_GYM", name="2nd Language")],
            sections=[
                Section(id="A1", name="A1", grade="1", count=24),
                Section(id="A2", name="A2", grade="1", count=24),
                Section(
                    id="GRP_A1_A2_FR",
                    name="A1+A2 Γαλλικά",
                    grade="1",
                    count=20,
                    is_teaching_group=True,
                    member_section_ids=["A1", "A2"],
                    parallel_group_id="LANG_A1_A2",
                    group_subject_ids=["2LANG_GYM"],
                ),
                Section(
                    id="GRP_A1_A2_DE",
                    name="A1+A2 Γερμανικά",
                    grade="1",
                    count=20,
                    is_teaching_group=True,
                    member_section_ids=["A1", "A2"],
                    parallel_group_id="LANG_A1_A2",
                    group_subject_ids=["2LANG_GYM"],
                ),
            ],
            assignments=[
                Assignment(
                    id="ASN_FR",
                    teacher_id="T_FR",
                    subject_id="2LANG_GYM",
                    section_id="GRP_A1_A2_FR",
                    hours_per_week=2,
                ),
                Assignment(
                    id="ASN_DE",
                    teacher_id="T_DE",
                    subject_id="2LANG_GYM",
                    section_id="GRP_A1_A2_DE",
                    hours_per_week=2,
                ),
            ],
            constraints=[],
        )

        issues = validate_school_input(data)
        self.assertTrue(any(issue.code == "parallel_group_student_count_mismatch" for issue in issues))
        self.assertTrue(any(issue.severity == ValidationSeverity.ERROR for issue in issues if issue.code == "parallel_group_student_count_mismatch"))

    def test_section_weekly_slot_overload_is_reported_with_parallel_teaching_groups(self):
        data = SchoolScheduleInput(
            teachers=[
                Teacher(id="T_BASE", name="Core Teacher"),
                Teacher(id="T_FR", name="French Teacher"),
                Teacher(id="T_DE", name="German Teacher"),
            ],
            subjects=[
                Subject(id="CORE_GYM", name="Core"),
                Subject(id="FR_GYM", name="French"),
                Subject(id="DE_GYM", name="German"),
            ],
            sections=[
                Section(id="Γ1", name="Γ1", grade="3", count=24),
                Section(
                    id="GRP_Γ1_FR",
                    name="Γ1 Γαλλικά",
                    grade="3",
                    count=12,
                    is_teaching_group=True,
                    member_section_ids=["Γ1"],
                    parallel_group_id="LANG_Γ1",
                    group_subject_ids=["FR_GYM"],
                ),
                Section(
                    id="GRP_Γ1_DE",
                    name="Γ1 Γερμανικά",
                    grade="3",
                    count=12,
                    is_teaching_group=True,
                    member_section_ids=["Γ1"],
                    parallel_group_id="LANG_Γ1",
                    group_subject_ids=["DE_GYM"],
                ),
            ],
            assignments=[
                Assignment(
                    id="ASN_CORE",
                    teacher_id="T_BASE",
                    subject_id="CORE_GYM",
                    section_id="Γ1",
                    hours_per_week=34,
                ),
                Assignment(
                    id="ASN_FR",
                    teacher_id="T_FR",
                    subject_id="FR_GYM",
                    section_id="GRP_Γ1_FR",
                    hours_per_week=2,
                ),
                Assignment(
                    id="ASN_DE",
                    teacher_id="T_DE",
                    subject_id="DE_GYM",
                    section_id="GRP_Γ1_DE",
                    hours_per_week=2,
                ),
            ],
            constraints=[],
        )

        issues = validate_school_input(data)

        overload_issue = next(issue for issue in issues if issue.code == "section_weekly_slot_overload")
        self.assertEqual(overload_issue.severity, ValidationSeverity.ERROR)
        self.assertIn("Γ1", overload_issue.message)
        self.assertIn("36 ώρες/εβδομάδα", overload_issue.message)
        self.assertIn("35 διαθέσιμες ώρες", overload_issue.message)
        self.assertIn("LANG_Γ1=2", overload_issue.message)


if __name__ == "__main__":
    unittest.main()
