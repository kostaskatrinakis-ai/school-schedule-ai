import unittest
from types import SimpleNamespace
from unittest.mock import patch

from src.data_models import (
    ActionType,
    Assignment,
    AssistantAction,
    AssistantIntent,
    SchoolScheduleInput,
    Section,
    Subject,
    Teacher,
)
from src.services.assistant_workflows import build_split_language_sections_intent
from src.ui.chat_page import (
    _build_chat_preface_message,
    _build_natural_no_action_reply,
    _build_confirmation_response,
    _build_execution_overview,
    _effective_applied_actions,
    _handle_sections_wizard,
    _handle_small_talk,
    _handle_state_information_query,
    _is_robotic_assistant_text,
    _looks_like_same_sections_followup,
    _is_sections_creation_request,
    _looks_like_mutating_request,
    _looks_like_state_information_query,
    _parse_grade_from_text,
    _parse_grades_from_text,
    _parse_language_choices,
    _sections_recipe_summary,
    _summarize_proposed_actions,
    _yes_no,
)


class _DummyStateManager:
    def __init__(self, data: SchoolScheduleInput):
        self.data = data

    def get_validation_summary(
        self,
        input_data=None,
        *,
        title: str = "### Έλεγχος δεδομένων",
        max_items_per_severity: int = 6,
        include_success_message: bool = False,
    ):
        from src.services.input_validator import build_validation_summary

        return build_validation_summary(
            input_data or self.data,
            title=title,
            max_items_per_severity=max_items_per_severity,
            include_success_message=include_success_message,
        )


class _WizardStateManager(_DummyStateManager):
    def __init__(self, data: SchoolScheduleInput):
        super().__init__(data)
        self.saved_section_rows: list[list[dict]] = []

    def get_sections_df(self):
        return [section.model_dump() for section in self.data.sections]

    def update_sections_from_dicts(self, dicts):
        from src.services.section_identity import prepare_section_rows

        prepared_rows = prepare_section_rows(list(dicts or []))
        self.saved_section_rows.append(prepared_rows)
        self.data.sections = [Section(**row) for row in prepared_rows]


class TestChatSectionsParser(unittest.TestCase):
    def setUp(self):
        self.state_manager = _DummyStateManager(
            SchoolScheduleInput(
                teachers=[Teacher(id="T1", name="Καθηγητής 1", max_weekly_hours=20)],
                subjects=[Subject(id="SUB1", name="Μαθηματικά")],
                sections=[
                    Section(id="A1", name="A1 Γενικής", grade="1", count=24),
                    Section(id="A2", name="A2 Γενικής", grade="1", count=22),
                ],
                assignments=[
                    Assignment(
                        id="ASN1",
                        teacher_id="T1",
                        subject_id="SUB1",
                        section_id="A1",
                        hours_per_week=3,
                    )
                ],
                constraints=[],
            )
        )

    def test_sections_creation_request_with_accents(self):
        text = "Στην Α γυμνασίου έχουμε 74 μαθητές, δημιούργησε τα τμήματα."
        self.assertTrue(_is_sections_creation_request(text))

    def test_sections_request_with_grade_and_count_without_create_verb(self):
        text = "Β γυμνασίου, 52 μαθητές, θέλω τμήματα."
        self.assertTrue(_is_sections_creation_request(text))

    def test_room_assignment_prompt_is_not_treated_as_sections_creation(self):
        text = "καταχώρησε στην αίθουσα 1 το τμήμα Α1 γενικής παιδείας"
        self.assertFalse(_is_sections_creation_request(text))

    def test_parse_grade_with_accents(self):
        self.assertEqual(_parse_grade_from_text("γ' γυμνασίου"), ("3", "Γ"))

    def test_parse_multiple_grades_in_order(self):
        self.assertEqual(
            _parse_grades_from_text("δημιούργησε τα τμήματα α β και γ γυμνασίου"),
            [("1", "A"), ("2", "B"), ("3", "Γ")],
        )

    def test_parse_grade_returns_first_grade_in_multi_grade_request(self):
        self.assertEqual(
            _parse_grade_from_text("δημιούργησε τα τμήματα α β και γ γυμνασίου"),
            ("1", "A"),
        )

    def test_yes_no_with_tonos(self):
        self.assertTrue(_yes_no("Ναι, βεβαίως"))
        self.assertFalse(_yes_no("Όχι"))

    def test_parse_language_choices_with_accents(self):
        self.assertEqual(_parse_language_choices("και τα δύο"), ["DE", "FR"])

    def test_detect_same_sections_followup(self):
        self.assertTrue(_looks_like_same_sections_followup("κάνε το ίδιο και για τη β γυμνασίου"))
        self.assertFalse(_looks_like_same_sections_followup("κάνε το ίδιο αργότερα"))

    def test_sections_recipe_summary_with_foreign_languages(self):
        self.assertEqual(
            _sections_recipe_summary({"include_foreign": True, "languages": ["FR", "DE"]}),
            "γενικά τμήματα και ξενόγλωσσα (Γερμανικά, Γαλλικά)",
        )

    def test_small_talk_greeting(self):
        response = _handle_small_talk("γεια σου")
        self.assertIsNotNone(response)
        self.assertIn("Γεια σου", response)

    def test_small_talk_ignores_mutating_requests(self):
        self.assertIsNone(_handle_small_talk("δημιούργησε νέο τμήμα Α4"))

    def test_mutating_request_detector(self):
        self.assertTrue(_looks_like_mutating_request("άλλαξε το πρόγραμμα του Α1"))
        self.assertFalse(_looks_like_mutating_request("γεια σου"))

    def test_robotic_text_detector(self):
        self.assertTrue(_is_robotic_assistant_text("Ολοκληρώθηκε η επεξεργασία του αιτήματος."))
        self.assertFalse(_is_robotic_assistant_text("Γεια σου, πώς μπορώ να βοηθήσω;"))

    def test_no_action_reply_prefers_small_talk_over_robotic_default(self):
        response = _build_natural_no_action_reply(
            prompt="γεια σου",
            state_manager=self.state_manager,
            assistant_text="Ολοκληρώθηκε η επεξεργασία του αιτήματος.",
        )
        self.assertIn("Γεια σου", response)
        self.assertNotIn("Ολοκληρώθηκε η επεξεργασία", response)

    def test_effective_applied_actions_clears_non_persisted_on_error(self):
        applied = _effective_applied_actions(
            applied_actions=["Δημιουργήθηκε τμήμα A1."],
            errors=["Κάτι απέτυχε."],
            data_changed=False,
            schedule_generated=False,
        )
        self.assertEqual(applied, [])

    def test_effective_applied_actions_keeps_persisted_when_partial_error(self):
        applied = _effective_applied_actions(
            applied_actions=["Ενημερώθηκε ανάθεση ASN1."],
            errors=["Αποτυχία δημιουργίας προγράμματος."],
            data_changed=True,
            schedule_generated=False,
        )
        self.assertEqual(applied, ["Ενημερώθηκε ανάθεση ASN1."])

    def test_execution_overview_completed(self):
        overview = _build_execution_overview(
            requested_actions=2,
            applied_actions=["a1", "a2"],
            errors=[],
        )
        self.assertIn("Έγινε η δουλειά που ζήτησες; Ναι", overview)
        self.assertIn("Ενέργειες που εκτελέστηκαν: 2", overview)

    def test_execution_overview_not_completed(self):
        overview = _build_execution_overview(
            requested_actions=1,
            applied_actions=[],
            errors=["Σφάλμα"],
        )
        self.assertIn("Έγινε η δουλειά που ζήτησες; Όχι", overview)
        self.assertIn("Δεν ολοκληρώθηκε λόγω σφαλμάτων.", overview)

    def test_execution_overview_needs_clarification(self):
        overview = _build_execution_overview(
            requested_actions=1,
            applied_actions=[],
            errors=[],
            needs_clarification=True,
        )
        self.assertIn("Έγινε η δουλειά που ζήτησες; Όχι", overview)
        self.assertIn("Περιμένω διευκρίνιση", overview)

    def test_detect_information_query(self):
        self.assertTrue(_looks_like_state_information_query("μπορεις να μου πεις ποσα τμηματα υπαρχουν"))
        self.assertFalse(_looks_like_state_information_query("δημιουργησε 2 τμηματα Α γυμνασιου"))

    def test_state_information_query_count_sections(self):
        response = _handle_state_information_query("ποσα τμηματα υπαρχουν", self.state_manager)
        self.assertIsNotNone(response)
        self.assertIn("Υπάρχουν 2 τμήματα.", response)

    def test_state_information_query_list_sections(self):
        response = _handle_state_information_query("ποια τμηματα υπαρχουν", self.state_manager)
        self.assertIsNotNone(response)
        self.assertIn("A1", response)
        self.assertIn("A2", response)

    def test_state_information_query_separates_basic_teaching_and_legacy_sections(self):
        self.state_manager.data.sections.extend(
            [
                Section(
                    id="GRP_A1_A2_FR",
                    name="A1+A2 Γαλλικά",
                    grade="1",
                    count=23,
                    is_teaching_group=True,
                    member_section_ids=["A1", "A2"],
                    parallel_group_id="LANG_A1_A2",
                    group_subject_ids=["2LANG_GYM"],
                ),
                Section(id="A1_FR", name="A1 ΓΑΛΛΙΚΑ", grade="1", count=11),
            ]
        )

        response = _handle_state_information_query("ποια τμηματα υπαρχουν", self.state_manager)

        self.assertIsNotNone(response)
        self.assertIn("Βασικά τμήματα:", response)
        self.assertIn("Teaching groups:", response)
        self.assertIn("Legacy split sections:", response)

    def test_state_information_query_returns_related_teaching_groups_for_base_section(self):
        self.state_manager.data.sections.extend(
            [
                Section(
                    id="GRP_A1_A2_FR",
                    name="A1+A2 Γαλλικά",
                    grade="1",
                    count=23,
                    is_teaching_group=True,
                    member_section_ids=["A1", "A2"],
                    parallel_group_id="LANG_A1_A2",
                    group_subject_ids=["2LANG_GYM"],
                ),
                Section(
                    id="GRP_A1_A2_DE",
                    name="A1+A2 Γερμανικά",
                    grade="1",
                    count=23,
                    is_teaching_group=True,
                    member_section_ids=["A1", "A2"],
                    parallel_group_id="LANG_A1_A2",
                    group_subject_ids=["2LANG_GYM"],
                ),
            ]
        )

        response = _handle_state_information_query("τι groups έχει το Α1", self.state_manager)

        self.assertIsNotNone(response)
        self.assertIn("teaching groups", response)
        self.assertIn("GRP_A1_A2_FR", response)
        self.assertIn("GRP_A1_A2_DE", response)

    def test_state_information_query_teacher_remaining_hours_reports_both_views(self):
        response = _handle_state_information_query(
            "πόσες ώρες απομένουν για να συμπληρώσει το ωράριό του ο καθηγητής Καθηγητής 1",
            self.state_manager,
        )
        self.assertIsNotNone(response)
        self.assertIn("Ανατεθειμένες ώρες: 3", response)
        self.assertIn("Υπόλοιπο βάσει αναθέσεων: 17", response)
        self.assertIn("Δεν υπάρχει ακόμη αποθηκευμένο εβδομαδιαίο πρόγραμμα", response)

    def test_state_information_query_teacher_remaining_hours_with_name_only(self):
        response = _handle_state_information_query(
            "πόσες ώρες απομένουν για να συμπληρώσει το ωράριό του ο Καθηγητής 1",
            self.state_manager,
        )
        self.assertIsNotNone(response)
        self.assertIn("Καθηγητής 1", response)
        self.assertIn("Υπόλοιπο βάσει αναθέσεων: 17", response)

    def test_state_information_query_teacher_details(self):
        response = _handle_state_information_query(
            "τι στοιχεία έχει ο καθηγητής Καθηγητής 1",
            self.state_manager,
        )
        self.assertIsNotNone(response)
        self.assertIn("Καθηγητής 1", response)
        self.assertIn("μέγιστο εβδομαδιαίο ωράριο 20 ώρες", response)

    def test_state_information_query_section_details(self):
        response = _handle_state_information_query(
            "πόσοι μαθητές έχει το τμήμα Α1",
            self.state_manager,
        )
        self.assertIsNotNone(response)
        self.assertIn("A1", response)
        self.assertIn("24 μαθητές", response)

    def test_state_information_query_validation_summary(self):
        self.state_manager.data.school_name = ""
        self.state_manager.data.sections[0].count = 0

        response = _handle_state_information_query("τι λείπει από τα δεδομένα;", self.state_manager)

        self.assertIsNotNone(response)
        self.assertIn("Έλεγχος πληρότητας", response)
        self.assertIn("Λείπει το όνομα του σχολείου", response)
        self.assertIn("αριθμός μαθητών", response)

    def test_chat_preface_message_starts_with_validation(self):
        self.state_manager.data.school_name = ""
        content, signature = _build_chat_preface_message(self.state_manager)

        self.assertTrue(signature)
        self.assertIn("Πριν ξεκινήσουμε", content)
        self.assertIn("Αυτόματος έλεγχος πριν τη συζήτηση", content)
        self.assertIn("Λείπει το όνομα του σχολείου", content)

    def test_summarize_proposed_actions_fallback(self):
        intent = AssistantIntent(
            assistant_text="Θα αλλάξω τον solver.",
            actions=[AssistantAction(action_type=ActionType.UPDATE_SOLVER_RULES)],
        )
        summary = _summarize_proposed_actions(intent, [])
        self.assertEqual(summary, ["Αλλαγή κανόνων solver"])

    def test_build_confirmation_response_contains_yes_no(self):
        intent = AssistantIntent(
            assistant_text="Θα κάνω 1 αλλαγή.",
            actions=[AssistantAction(action_type=ActionType.UPDATE_SOLVER_RULES)],
        )
        response = _build_confirmation_response(intent, ["Ενημερώθηκαν οι κανόνες επίλυσης (solver rules)."])
        self.assertIn("### Πρόταση πριν την εκτέλεση", response)
        self.assertIn("Να προχωρήσω; Απάντησε με Ναι ή Όχι.", response)

    def test_split_language_workflow_updates_or_creates_split_sections(self):
        intent = build_split_language_sections_intent(
            "στο Α1 υπάρχουν 12 μαθητές στα γερμανικά και 11 στα γαλλικά",
            self.state_manager.data,
        )
        self.assertIsNotNone(intent)
        self.assertEqual(len(intent.actions), 2)
        action_types = {action.action_type for action in intent.actions}
        self.assertEqual(action_types, {ActionType.CREATE_SECTION})
        for action in intent.actions:
            self.assertIsNotNone(action.section)
            self.assertTrue(action.section.is_teaching_group)
            self.assertEqual(action.section.member_section_ids, ["A1"])
            self.assertEqual(action.section.group_subject_ids, ["2LANG_GYM"])
            self.assertIsNone(action.section.id)

    def test_split_language_workflow_refuses_new_legacy_authoring(self):
        self.state_manager.data.sections.extend(
            [
                Section(id="A1_FR", name="A1 ΓΑΛΛΙΚΑ", grade="1", count=11),
                Section(id="A1_DE", name="A1 ΓΕΡΜΑΝΙΚΑ", grade="1", count=12),
            ]
        )

        intent = build_split_language_sections_intent(
            "στο Α1 υπάρχουν 12 μαθητές στα γερμανικά και 11 στα γαλλικά",
            self.state_manager.data,
        )

        self.assertIsNotNone(intent)
        self.assertEqual(intent.actions, [])
        self.assertIn("legacy", intent.assistant_text.lower())

    def test_sections_wizard_keeps_changes_as_draft_until_final_confirmation(self):
        fake_st = SimpleNamespace(
            session_state={
                "sections_wizard_pending": None,
                "assistant_last_sections_recipe": None,
            }
        )
        wizard_manager = _WizardStateManager(
            SchoolScheduleInput(
                teachers=[],
                subjects=[],
                sections=[],
                assignments=[],
                constraints=[],
            )
        )

        with patch("src.ui.chat_page.st", fake_st):
            first_response = _handle_sections_wizard(
                "Α γυμνασίου 24 μαθητές δημιούργησε τμήματα",
                wizard_manager,
            )
            self.assertIsNotNone(first_response)
            self.assertIn("Προεπισκόπηση Section Setup", first_response)
            self.assertEqual(wizard_manager.saved_section_rows, [])

            second_response = _handle_sections_wizard("όχι", wizard_manager)
            self.assertIsNotNone(second_response)
            self.assertIn("Να αποθηκεύσω", second_response)
            self.assertEqual(wizard_manager.saved_section_rows, [])

            third_response = _handle_sections_wizard("ναι", wizard_manager)
            self.assertIsNotNone(third_response)
            self.assertIn("Αποθηκεύτηκε το canonical section setup", third_response)
            self.assertEqual(len(wizard_manager.saved_section_rows), 1)
            self.assertIsNone(fake_st.session_state["sections_wizard_pending"])

        self.assertEqual([section.id for section in wizard_manager.data.sections], ["A1"])
        self.assertEqual([section.count for section in wizard_manager.data.sections], [24])

    def test_sections_wizard_saves_language_teaching_groups_in_single_commit(self):
        fake_st = SimpleNamespace(
            session_state={
                "sections_wizard_pending": None,
                "assistant_last_sections_recipe": None,
            }
        )
        wizard_manager = _WizardStateManager(
            SchoolScheduleInput(
                teachers=[],
                subjects=[Subject(id="2LANG_GYM", name="2nd Language")],
                sections=[],
                assignments=[],
                constraints=[],
            )
        )

        with patch("src.ui.chat_page.st", fake_st):
            response = _handle_sections_wizard(
                "Α γυμνασίου 50 μαθητές δημιούργησε τμήματα",
                wizard_manager,
            )
            self.assertIsNotNone(response)
            self.assertIn("A1", response)
            self.assertIn("A2", response)
            self.assertEqual(wizard_manager.saved_section_rows, [])

            self.assertIn("Τι split θέλεις", _handle_sections_wizard("ναι", wizard_manager))
            self.assertIn("Ποια βασικά τμήματα", _handle_sections_wizard("2η ξένη γλώσσα", wizard_manager))
            self.assertIn("Γαλλικά", _handle_sections_wizard("A1 και A2", wizard_manager))

            preview_response = _handle_sections_wizard("26 Γαλλικά, 24 Γερμανικά", wizard_manager)
            self.assertIsNotNone(preview_response)
            self.assertIn("Teaching groups:", preview_response)
            self.assertEqual(wizard_manager.saved_section_rows, [])

            confirm_response = _handle_sections_wizard("όχι", wizard_manager)
            self.assertIsNotNone(confirm_response)
            self.assertIn("Να αποθηκεύσω", confirm_response)
            self.assertEqual(wizard_manager.saved_section_rows, [])

            saved_response = _handle_sections_wizard("ναι", wizard_manager)
            self.assertIsNotNone(saved_response)
            self.assertIn("Αποθηκεύτηκε το canonical section setup", saved_response)
            self.assertEqual(len(wizard_manager.saved_section_rows), 1)

        general_sections = [section for section in wizard_manager.data.sections if not getattr(section, "is_teaching_group", False)]
        teaching_groups = [section for section in wizard_manager.data.sections if getattr(section, "is_teaching_group", False)]
        self.assertEqual([section.id for section in general_sections], ["A1", "A2"])
        self.assertEqual(sum(int(section.count or 0) for section in general_sections), 50)
        self.assertEqual(len(teaching_groups), 2)
        self.assertTrue(all(section.member_section_ids == ["A1", "A2"] for section in teaching_groups))
        self.assertTrue(all(section.group_subject_ids == ["2LANG_GYM"] for section in teaching_groups))
        self.assertEqual({int(section.count or 0) for section in teaching_groups}, {24, 26})
        self.assertEqual(len({str(section.parallel_group_id) for section in teaching_groups}), 1)


if __name__ == "__main__":
    unittest.main()
