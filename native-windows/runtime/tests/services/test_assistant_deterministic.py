import unittest

from src.data_models import (
    ActionType,
    Assignment,
    Room,
    RoomType,
    RoomUsageMode,
    SchoolScheduleInput,
    Section,
    Subject,
    Teacher,
)
from src.domain.enums import ConstraintType, Day, SchoolType
from src.services.assistant_deterministic import build_deterministic_intent


class TestAssistantDeterministic(unittest.TestCase):
    def setUp(self):
        self.data = SchoolScheduleInput(
            school_name="Demo School",
            teachers=[
                Teacher(id="PAPADOPOULOS_N", name="Παπαδόπουλος Νίκος", specialty="ΠΕ03", max_weekly_hours=21),
            ],
            subjects=[
                Subject(id="MATH_GYM", name="Μαθηματικά"),
                Subject(id="MUSIC_GYM", name="Μουσική"),
            ],
            sections=[
                Section(id="A1", name="A1 Γενικής", grade="1", count=24),
            ],
            rooms=[
                Room(
                    id="ROOM_A1",
                    name="Αίθουσα Α1",
                    room_type=RoomType.CLASSROOM,
                    usage_mode=RoomUsageMode.SECTION_HOME,
                    assigned_section_id="A1",
                )
            ],
            assignments=[
                Assignment(
                    id="ASN1",
                    teacher_id="PAPADOPOULOS_N",
                    subject_id="MATH_GYM",
                    section_id="A1",
                    hours_per_week=3,
                )
            ],
        )

    def test_teacher_create_intent(self):
        intent = build_deterministic_intent(
            "Πρόσθεσε καθηγητή Μαρία Ιωάννου ειδικότητα ΠΕ02 με 18 ώρες",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions[0].action_type, ActionType.CREATE_TEACHER)
        self.assertEqual(intent.actions[0].teacher.name, "Μαρία Ιωάννου")
        self.assertEqual(intent.actions[0].teacher.specialty, "ΠΕ02")
        self.assertEqual(intent.actions[0].teacher.max_weekly_hours, 18)

    def test_school_config_intent(self):
        intent = build_deterministic_intent(
            "Το σχολείο λέγεται 3ο Γυμνάσιο και λειτουργεί Δευτέρα έως Παρασκευή με 7 ώρες τη μέρα",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions[0].action_type, ActionType.UPDATE_SCHOOL_CONFIG)
        payload = intent.actions[0].school_config
        self.assertEqual(payload.school_name, "3ο Γυμνάσιο")
        self.assertEqual(payload.school_type, SchoolType.GYMNASIUM)
        self.assertEqual(payload.periods_per_day, 7)
        self.assertEqual(payload.schedule_days[0], Day.MONDAY)

    def test_section_count_update_intent(self):
        intent = build_deterministic_intent(
            "Στο Α1 βάλε 25 μαθητές",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions[0].action_type, ActionType.UPDATE_SECTION)
        self.assertEqual(intent.actions[0].section.id, "A1")
        self.assertEqual(intent.actions[0].section.count, 25)

    def test_section_intent_rejects_legacy_split_authoring(self):
        intent = build_deterministic_intent(
            "Δημιούργησε το τμήμα A1_FR με 12 μαθητές",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions, [])
        self.assertIn("teaching groups", intent.assistant_text)

    def test_room_create_intent(self):
        intent = build_deterministic_intent(
            "Πρόσθεσε αίθουσα Μουσικής για το μάθημα Μουσική με χωρητικότητα 20",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions[0].action_type, ActionType.CREATE_ROOM)
        payload = intent.actions[0].room
        self.assertEqual(payload.name, "Μουσικής")
        self.assertEqual(payload.capacity, 20)
        self.assertEqual(payload.subject_names, ["Μουσική"])

    def test_room_assignment_prompt_creates_room_with_clean_name_when_not_yet_saved(self):
        self.data.rooms = []
        intent = build_deterministic_intent(
            "Καταχώρησε στην αίθουσα 1 το τμήμα Α1 γενικής παιδείας",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions[0].action_type, ActionType.CREATE_ROOM)
        payload = intent.actions[0].room
        self.assertEqual(payload.name, "1")
        self.assertEqual(payload.section_id, "A1")
        self.assertEqual(payload.usage_mode.value, RoomUsageMode.SECTION_HOME.value)

    def test_room_assignment_statement_creates_room_with_clean_name_when_not_yet_saved(self):
        self.data.rooms = []
        intent = build_deterministic_intent(
            "Η αίθουσα 1 είναι σταθερή για το τμήμα Α1 γενικής παιδείας",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions[0].action_type, ActionType.CREATE_ROOM)
        payload = intent.actions[0].room
        self.assertEqual(payload.name, "1")
        self.assertEqual(payload.section_id, "A1")
        self.assertEqual(payload.usage_mode.value, RoomUsageMode.SECTION_HOME.value)

    def test_room_assignment_prompt_with_sto_keeps_clean_numeric_name(self):
        self.data.rooms = []
        intent = build_deterministic_intent(
            "Βάλε στην αίθουσα 1 στο τμήμα Α1 γενικής παιδείας",
            self.data,
        )
        self.assertIsNotNone(intent)
        payload = intent.actions[0].room
        self.assertEqual(payload.name, "1")
        self.assertEqual(payload.section_id, "A1")

    def test_room_assignment_prompt_with_apokleistika_keeps_clean_numeric_name(self):
        self.data.rooms = []
        intent = build_deterministic_intent(
            "Η αίθουσα 2 αποκλειστικά για το τμήμα Α1 γενικής παιδείας",
            self.data,
        )
        self.assertIsNotNone(intent)
        payload = intent.actions[0].room
        self.assertEqual(payload.name, "2")
        self.assertEqual(payload.section_id, "A1")

    def test_room_assignment_prompt_with_mono_keeps_clean_numeric_name(self):
        self.data.rooms = []
        intent = build_deterministic_intent(
            "Κάνε την αίθουσα 3 μόνο για το τμήμα Α1 γενικής παιδείας",
            self.data,
        )
        self.assertIsNotNone(intent)
        payload = intent.actions[0].room
        self.assertEqual(payload.name, "3")
        self.assertEqual(payload.section_id, "A1")

    def test_subject_specific_room_prompt_strips_trailing_exclusive_word(self):
        self.data.rooms = []
        intent = build_deterministic_intent(
            "Πρόσθεσε αίθουσα Μουσικής αποκλειστικά για το μάθημα Μουσική",
            self.data,
        )
        self.assertIsNotNone(intent)
        payload = intent.actions[0].room
        self.assertEqual(payload.name, "Μουσικής")
        self.assertEqual(payload.subject_names, ["Μουσική"])

    def test_bulk_room_assignment_creates_multiple_room_actions(self):
        self.data.rooms = []
        self.data.sections.extend(
            [
                Section(id="A3", name="A3 ΓΕΝΙΚΗΣ", grade="1", count=24),
                Section(id="B1", name="B1 ΓΕΝΙΚΗΣ", grade="2", count=26),
                Section(id="Γ1", name="Γ1 ΓΕΝΙΚΗΣ", grade="3", count=25),
            ]
        )
        intent = build_deterministic_intent(
            "Θέλω να βάλεις με τον ίδιο τρόπο το Α3 στην αίθουσα 3 το Β1 στην αίθουσα 4 και το γ1 στην αίθουσα 7",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertFalse(intent.needs_clarification)
        self.assertEqual(len(intent.actions), 3)
        self.assertEqual([action.action_type for action in intent.actions], [ActionType.CREATE_ROOM, ActionType.CREATE_ROOM, ActionType.CREATE_ROOM])
        self.assertEqual([action.room.name for action in intent.actions], ["3", "4", "7"])
        self.assertEqual([action.room.section_id for action in intent.actions], ["A3", "B1", "Γ1"])

    def test_bulk_room_assignment_updates_existing_room_when_name_exists(self):
        self.data.rooms = [
            Room(
                id="ROOM_3",
                name="3",
                room_type=RoomType.CLASSROOM,
                usage_mode=RoomUsageMode.GENERAL,
            )
        ]
        self.data.sections.extend(
            [
                Section(id="A3", name="A3 ΓΕΝΙΚΗΣ", grade="1", count=24),
                Section(id="B1", name="B1 ΓΕΝΙΚΗΣ", grade="2", count=26),
            ]
        )
        intent = build_deterministic_intent(
            "Το Α3 στην αίθουσα 3 και το Β1 στην αίθουσα 4",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(len(intent.actions), 2)
        self.assertEqual(intent.actions[0].action_type, ActionType.UPDATE_ROOM)
        self.assertEqual(intent.actions[0].room.id, "ROOM_3")
        self.assertEqual(intent.actions[0].room.section_id, "A3")
        self.assertEqual(intent.actions[1].action_type, ActionType.CREATE_ROOM)
        self.assertEqual(intent.actions[1].room.name, "4")
        self.assertEqual(intent.actions[1].room.section_id, "B1")

    def test_bulk_room_assignment_accepts_shorthand_list_format(self):
        self.data.rooms = []
        self.data.sections.extend(
            [
                Section(id="A2", name="A2 ΓΕΝΙΚΗΣ", grade="1", count=23),
                Section(id="B1", name="B1 ΓΕΝΙΚΗΣ", grade="2", count=26),
            ]
        )
        intent = build_deterministic_intent(
            "A1 -> 1\nA2 -> 2\nB1 -> 4",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertFalse(intent.needs_clarification)
        self.assertEqual(len(intent.actions), 3)
        self.assertEqual([action.action_type for action in intent.actions], [ActionType.CREATE_ROOM, ActionType.CREATE_ROOM, ActionType.CREATE_ROOM])
        self.assertEqual([action.room.section_id for action in intent.actions], ["A1", "A2", "B1"])
        self.assertEqual([action.room.name for action in intent.actions], ["1", "2", "4"])

    def test_single_shorthand_room_assignment_is_supported(self):
        self.data.rooms = []
        intent = build_deterministic_intent("A1 -> 1", self.data)
        self.assertIsNotNone(intent)
        self.assertEqual(len(intent.actions), 1)
        self.assertEqual(intent.actions[0].action_type, ActionType.CREATE_ROOM)
        self.assertEqual(intent.actions[0].room.section_id, "A1")
        self.assertEqual(intent.actions[0].room.name, "1")

    def test_compound_commands_are_combined_in_order(self):
        self.data.rooms = []
        intent = build_deterministic_intent(
            "Βάλε το Α1 στην αίθουσα 5 και μετά πρόσθεσε καθηγητή Μαρία Ιωάννου ειδικότητα ΠΕ02 με 18 ώρες",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertFalse(intent.needs_clarification)
        self.assertEqual([action.action_type for action in intent.actions], [ActionType.CREATE_ROOM, ActionType.CREATE_TEACHER])
        self.assertEqual(intent.actions[0].room.section_id, "A1")
        self.assertEqual(intent.actions[0].room.name, "5")
        self.assertEqual(intent.actions[1].teacher.name, "Μαρία Ιωάννου")
        self.assertIn("σειρά", intent.assistant_text)

    def test_compound_commands_can_use_state_from_previous_step(self):
        intent = build_deterministic_intent(
            "Πρόσθεσε μάθημα Φυσική και μετά ενημέρωσε το μάθημα Φυσική ώστε να είναι εργαστήριο",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertFalse(intent.needs_clarification)
        self.assertEqual([action.action_type for action in intent.actions], [ActionType.CREATE_SUBJECT, ActionType.UPDATE_SUBJECT])
        self.assertEqual(intent.actions[0].subject.name, "Φυσική")
        self.assertTrue(intent.actions[1].subject.id)
        self.assertTrue(intent.actions[1].subject.is_lab)

    def test_room_assignment_to_exact_general_section_is_not_ambiguous(self):
        self.data.sections.extend(
            [
                Section(id="A2", name="A2 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=25),
                Section(id="A3", name="A3 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="1", count=24),
                Section(id="B1", name="B1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ", grade="2", count=26),
            ]
        )
        intent = build_deterministic_intent(
            "Η αίθουσα Α1 είναι σταθερή για το τμήμα A1 ΓΕΝΙΚΗΣ ΠΑΙΔΕΙΑΣ αποθήκευσε την αίθουσα αυτή",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertFalse(intent.needs_clarification)
        self.assertEqual(intent.actions[0].action_type, ActionType.UPDATE_ROOM)
        self.assertEqual(intent.actions[0].room.id, "ROOM_A1")
        self.assertEqual(intent.actions[0].room.section_id, "A1")
        self.assertEqual(intent.actions[0].room.usage_mode.value, RoomUsageMode.SECTION_HOME.value)

    def test_assignment_create_intent(self):
        intent = build_deterministic_intent(
            "Ανάθεσε 4 ώρες Μαθηματικά στο Α1 στον Παπαδόπουλο Νίκο",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions[0].action_type, ActionType.CREATE_ASSIGNMENT)
        payload = intent.actions[0].assignment
        self.assertEqual(payload.teacher_name, "Παπαδόπουλος Νίκος")
        self.assertEqual(payload.subject_name, "Μαθηματικά")
        self.assertEqual(payload.section_name, "A1")
        self.assertEqual(payload.hours_per_week, 4)

    def test_constraint_teacher_unavailable_intent(self):
        intent = build_deterministic_intent(
            "Ο Παπαδόπουλος Νίκος δεν είναι διαθέσιμος τη Δευτέρα 1η και 2η ώρα",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions[0].action_type, ActionType.CREATE_CONSTRAINT)
        payload = intent.actions[0].constraint
        self.assertEqual(payload.teacher_name, "Παπαδόπουλος Νίκος")
        self.assertEqual(payload.constraint_type, ConstraintType.UNAVAILABLE)
        self.assertEqual(payload.day, Day.MONDAY)
        self.assertEqual(payload.periods, [1, 2])

    def test_solver_rules_intent(self):
        intent = build_deterministic_intent(
            "Ενεργοποίησε max συνεχόμενες ώρες 3 και βελτιστοποίησε τα κενά καθηγητών",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions[0].action_type, ActionType.UPDATE_SOLVER_RULES)
        payload = intent.actions[0].solver_rules
        self.assertTrue(payload.enforce_max_continuous)
        self.assertEqual(payload.max_continuous_hours, 3)
        self.assertTrue(payload.optimize_teacher_gaps)

    def test_unsupported_constraint_returns_explanation(self):
        intent = build_deterministic_intent(
            "Ο Παπαδόπουλος να αποφεύγει την πρώτη ώρα",
            self.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions, [])
        self.assertIn("δεν υποστηρίζεται", intent.assistant_text)

    def test_data_query_does_not_turn_into_write_intent(self):
        intent = build_deterministic_intent(
            "Πόσοι καθηγητές υπάρχουν;",
            self.data,
        )
        self.assertIsNone(intent)


if __name__ == "__main__":
    unittest.main()
