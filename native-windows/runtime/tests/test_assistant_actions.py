import unittest

from src.assistant_actions import apply_assistant_intent
from src.data_models import (
    ActionType,
    AssistantAction,
    AssistantIntent,
    Assignment,
    AssignmentActionPayload,
    ConstraintActionPayload,
    ConstraintType,
    Room,
    RoomActionPayload,
    RoomType,
    RoomUsageMode,
    SchoolConfigActionPayload,
    SchoolScheduleInput,
    Section,
    SectionActionPayload,
    SolverRulesActionPayload,
    Subject,
    SubjectActionPayload,
    Teacher,
    TeacherActionPayload,
)


class TestAssistantActions(unittest.TestCase):
    def setUp(self):
        self.base_data = SchoolScheduleInput(
            teachers=[
                Teacher(id="PAPADOPOULOS", name="Παπαδόπουλος Νίκος", max_weekly_hours=20),
                Teacher(id="PAPADAKIS", name="Παπαδάκης Νίκος", max_weekly_hours=20),
            ],
            subjects=[Subject(id="MATH_GYM", name="Μαθηματικά")],
            sections=[Section(id="A1", name="A1 Γενικής", grade="1")],
            assignments=[
                Assignment(
                    id="ASN1",
                    teacher_id="PAPADOPOULOS",
                    subject_id="MATH_GYM",
                    section_id="A1",
                    hours_per_week=2,
                )
            ],
            constraints=[],
        )

    def test_ambiguity_returns_clarification_without_write(self):
        intent = AssistantIntent(
            assistant_text="Χρειάζεται διευκρίνιση.",
            actions=[
                AssistantAction(
                    action_type=ActionType.CREATE_CONSTRAINT,
                    constraint=ConstraintActionPayload(
                        teacher_name="Νίκος",
                        constraint_type=ConstraintType.UNAVAILABLE,
                    ),
                )
            ],
        )

        updated_data, result = apply_assistant_intent(self.base_data, intent)
        self.assertTrue(result.needs_clarification)
        self.assertEqual(len(updated_data.constraints), 0)
        self.assertEqual(len(self.base_data.constraints), 0)

    def test_create_update_delete_assignment(self):
        create_intent = AssistantIntent(
            assistant_text="Δημιουργώ ανάθεση",
            actions=[
                AssistantAction(
                    action_type=ActionType.CREATE_ASSIGNMENT,
                    assignment=AssignmentActionPayload(
                        id="ASN2",
                        teacher_id="PAPADOPOULOS",
                        subject_name="Μαθηματικά",
                        section_id="A1",
                        hours_per_week=1,
                    ),
                )
            ],
        )

        data_after_create, create_result = apply_assistant_intent(self.base_data, create_intent)
        self.assertFalse(create_result.errors)
        self.assertEqual(len(data_after_create.assignments), 2)
        self.assertEqual(len(data_after_create.teaching_requirements), 2)

        update_intent = AssistantIntent(
            assistant_text="Ενημερώνω ανάθεση",
            actions=[
                AssistantAction(
                    action_type=ActionType.UPDATE_ASSIGNMENT,
                    assignment=AssignmentActionPayload(id="ASN2", hours_per_week=3),
                )
            ],
        )

        data_after_update, update_result = apply_assistant_intent(data_after_create, update_intent)
        self.assertFalse(update_result.errors)
        updated = next(a for a in data_after_update.assignments if a.id == "ASN2")
        updated_requirement = next(r for r in data_after_update.teaching_requirements if r.id == "ASN2")
        self.assertEqual(updated.hours_per_week, 3)
        self.assertEqual(updated_requirement.hours_per_week, 3)

        delete_intent = AssistantIntent(
            assistant_text="Διαγράφω ανάθεση",
            actions=[
                AssistantAction(
                    action_type=ActionType.DELETE_ASSIGNMENT,
                    assignment=AssignmentActionPayload(id="ASN2"),
                )
            ],
        )

        data_after_delete, delete_result = apply_assistant_intent(data_after_update, delete_intent)
        self.assertFalse(delete_result.errors)
        self.assertEqual(len(data_after_delete.assignments), 1)
        self.assertEqual(len(data_after_delete.teaching_requirements), 1)

    def test_update_assignment_preserves_existing_co_teacher_when_omitted(self):
        create_intent = AssistantIntent(
            assistant_text="Δημιουργώ συνδιδασκαλία",
            actions=[
                AssistantAction(
                    action_type=ActionType.CREATE_ASSIGNMENT,
                    assignment=AssignmentActionPayload(
                        id="ASN_CO",
                        teacher_id="PAPADOPOULOS",
                        subject_name="Μαθηματικά",
                        section_id="A1",
                        hours_per_week=2,
                        is_co_teaching=True,
                        co_teacher_id="PAPADAKIS",
                    ),
                )
            ],
        )

        data_after_create, create_result = apply_assistant_intent(self.base_data, create_intent)
        self.assertFalse(create_result.errors)

        update_intent = AssistantIntent(
            assistant_text="Αλλάζω μόνο ώρες",
            actions=[
                AssistantAction(
                    action_type=ActionType.UPDATE_ASSIGNMENT,
                    assignment=AssignmentActionPayload(id="ASN_CO", hours_per_week=3),
                )
            ],
        )

        data_after_update, update_result = apply_assistant_intent(data_after_create, update_intent)
        self.assertFalse(update_result.errors)
        updated = next(requirement for requirement in data_after_update.teaching_requirements if requirement.id == "ASN_CO")
        self.assertTrue(updated.is_co_teaching)
        self.assertEqual(updated.co_teacher_id, "PAPADAKIS")
        self.assertEqual(updated.hours_per_week, 3)

    def test_create_section_requires_fields(self):
        intent = AssistantIntent(
            assistant_text="Δημιουργώ τμήμα",
            actions=[
                AssistantAction(
                    action_type=ActionType.CREATE_SECTION,
                    section=SectionActionPayload(name="B1 Γενικής", grade="2"),
                )
            ],
        )

        updated_data, result = apply_assistant_intent(self.base_data, intent)
        self.assertFalse(result.errors)
        self.assertEqual(len(updated_data.sections), 2)
        self.assertTrue(any(section.id == "B1" for section in updated_data.sections))

    def test_create_legacy_split_section_is_blocked(self):
        intent = AssistantIntent(
            assistant_text="Δημιουργώ legacy split section",
            actions=[
                AssistantAction(
                    action_type=ActionType.CREATE_SECTION,
                    section=SectionActionPayload(name="A1 ΓΑΛΛΙΚΑ", grade="1"),
                )
            ],
        )

        updated_data, result = apply_assistant_intent(self.base_data, intent)
        self.assertTrue(result.errors)
        self.assertEqual(len(updated_data.sections), 1)
        self.assertIn("teaching group", result.errors[0].lower())

    def test_update_solver_rules(self):
        intent = AssistantIntent(
            assistant_text="Αλλάζω κανόνες solver",
            actions=[
                AssistantAction(
                    action_type=ActionType.UPDATE_SOLVER_RULES,
                    solver_rules=SolverRulesActionPayload(
                        enforce_max_continuous=True,
                        max_continuous_hours=4,
                    ),
                )
            ],
        )

        updated_data, result = apply_assistant_intent(self.base_data, intent)
        self.assertFalse(result.errors)
        self.assertEqual(updated_data.solver_rules.max_continuous_hours, 4)

    def test_create_room_for_section(self):
        intent = AssistantIntent(
            assistant_text="Δημιουργώ αίθουσα για το Α1",
            actions=[
                AssistantAction(
                    action_type=ActionType.CREATE_ROOM,
                    room=RoomActionPayload(
                        section_id="A1",
                        usage_mode=RoomUsageMode.SECTION_HOME,
                        room_type=RoomType.CLASSROOM,
                    ),
                )
            ],
        )

        updated_data, result = apply_assistant_intent(self.base_data, intent)
        self.assertFalse(result.errors)
        self.assertEqual(len(updated_data.rooms), 1)
        self.assertEqual(updated_data.rooms[0].assigned_section_id, "A1")
        self.assertEqual(updated_data.rooms[0].usage_mode, RoomUsageMode.SECTION_HOME)

    def test_update_existing_room_assigns_exact_section(self):
        self.base_data.sections.append(Section(id="A2", name="A2 Γενικής", grade="1", count=23))
        self.base_data.rooms = [
            Room(
                id="ROOM_A1",
                name="Α1",
                room_type=RoomType.CLASSROOM,
                usage_mode=RoomUsageMode.GENERAL,
            )
        ]

        intent = AssistantIntent(
            assistant_text="Ενημερώνω αίθουσα",
            actions=[
                AssistantAction(
                    action_type=ActionType.UPDATE_ROOM,
                    room=RoomActionPayload(
                        id="ROOM_A1",
                        section_id="A1",
                        usage_mode=RoomUsageMode.SECTION_HOME,
                    ),
                )
            ],
        )

        updated_data, result = apply_assistant_intent(self.base_data, intent)
        self.assertFalse(result.errors)
        room = updated_data.rooms[0]
        self.assertEqual(room.id, "ROOM_A1")
        self.assertEqual(room.assigned_section_id, "A1")
        self.assertEqual(room.usage_mode, RoomUsageMode.SECTION_HOME)

    def test_create_room_needs_clarification_when_section_missing(self):
        intent = AssistantIntent(
            assistant_text="Δημιουργώ αίθουσα",
            actions=[
                AssistantAction(
                    action_type=ActionType.CREATE_ROOM,
                    room=RoomActionPayload(
                        name="Νέα Αίθουσα",
                        usage_mode=RoomUsageMode.SECTION_HOME,
                    ),
                )
            ],
        )

        updated_data, result = apply_assistant_intent(self.base_data, intent)
        self.assertTrue(result.needs_clarification)
        self.assertEqual(len(updated_data.rooms), 0)

    def test_teacher_crud_actions(self):
        create_intent = AssistantIntent(
            assistant_text="Δημιουργώ καθηγητή",
            actions=[
                AssistantAction(
                    action_type=ActionType.CREATE_TEACHER,
                    teacher=TeacherActionPayload(name="Ιωάννου Μαρία", specialty="ΠΕ03", max_weekly_hours=18),
                )
            ],
        )

        created_data, create_result = apply_assistant_intent(self.base_data, create_intent)
        self.assertFalse(create_result.errors)
        self.assertEqual(len(created_data.teachers), 3)
        created_teacher = next(teacher for teacher in created_data.teachers if teacher.name == "Ιωάννου Μαρία")
        self.assertTrue(created_teacher.id)

        update_intent = AssistantIntent(
            assistant_text="Ενημερώνω καθηγητή",
            actions=[
                AssistantAction(
                    action_type=ActionType.UPDATE_TEACHER,
                    teacher=TeacherActionPayload(id=created_teacher.id, max_weekly_hours=20),
                )
            ],
        )
        updated_data, update_result = apply_assistant_intent(created_data, update_intent)
        self.assertFalse(update_result.errors)
        self.assertEqual(
            next(teacher for teacher in updated_data.teachers if teacher.id == created_teacher.id).max_weekly_hours,
            20,
        )

    def test_subject_and_school_config_actions(self):
        create_subject_intent = AssistantIntent(
            assistant_text="Δημιουργώ μάθημα",
            actions=[
                AssistantAction(
                    action_type=ActionType.CREATE_SUBJECT,
                    subject=SubjectActionPayload(name="Τεχνολογία", is_lab=True),
                )
            ],
        )
        with_subject_data, subject_result = apply_assistant_intent(self.base_data, create_subject_intent)
        self.assertFalse(subject_result.errors)
        new_subject = next(subject for subject in with_subject_data.subjects if subject.name == "Τεχνολογία")
        self.assertTrue(new_subject.id)
        self.assertTrue(new_subject.is_lab)

        config_intent = AssistantIntent(
            assistant_text="Ενημερώνω το σχολείο",
            actions=[
                AssistantAction(
                    action_type=ActionType.UPDATE_SCHOOL_CONFIG,
                    school_config=SchoolConfigActionPayload(school_name="7ο Γυμνάσιο Παραδείγματος", periods_per_day=7),
                )
            ],
        )
        updated_data, config_result = apply_assistant_intent(with_subject_data, config_intent)
        self.assertFalse(config_result.errors)
        self.assertEqual(updated_data.school_name, "7ο Γυμνάσιο Παραδείγματος")
        self.assertEqual(updated_data.schedule_frame.periods_per_day, 7)


if __name__ == "__main__":
    unittest.main()
